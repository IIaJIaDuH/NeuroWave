"""HTTP-клиент SoundCloud API на стандартной библиотеке.

Никакая другая часть приложения не знает про URL, заголовки и редиректы.
Ключ приходит из хранилища токенов и никогда не попадает в сообщения об
ошибках: наружу отдаются только статусы и понятные причины.

SoundCloud принимает два вида ключа:

* access token пользователя (начинается с ``2-``) — уходит в заголовке
  ``Authorization: OAuth …``;
* client_id приложения (Artist Pro) — уходит параметром ``client_id``.
"""

from __future__ import annotations

import random
import time
import urllib.parse
from typing import Any, Callable, ClassVar, Mapping

from ... import USER_AGENT as _PACKAGE_USER_AGENT
from ...errors import ApiError, AuthError, NetworkError, TrackUnavailable
from ...net.http import REDIRECT_STATUSES
from ...net.http import HttpResponse as _BaseResponse
from ...net.http import UrllibTransport as _SharedTransport
from ...net.retry import RetryPolicy, is_transient_status, parse_retry_after
from ...streams import valid_stream_url

API_ROOT = "https://api.soundcloud.com"
USER_AGENT = _PACKAGE_USER_AGENT
PLAYABLE_ACCESS = "playable"
USER_TOKEN_PREFIX = "2-"


class HttpResponse(_BaseResponse):
    """Ответ транспорта: статус, заголовки и тело (может быть пустым)."""

    service: ClassVar[str] = "SoundCloud"


def _header(headers: Mapping[str, str], name: str) -> str | None:
    """Заголовок без учёта регистра (оставлено для совместимости)."""
    return HttpResponse(status=0, headers=headers).header(name)


class UrllibTransport(_SharedTransport):
    """Настоящая сеть. Тесты подменяют её фейком с тем же контрактом."""

    def json(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        return self.request(  # type: ignore[return-value]
            "GET", url, headers, None, timeout, response_class=HttpResponse
        )

    def resolve(self, url: str, headers: Mapping[str, str], timeout: float) -> HttpResponse:
        return self.request(  # type: ignore[return-value]
            "GET", url, headers, None, timeout,
            follow_redirects=False, response_class=HttpResponse,
        )


class SoundCloudClient:
    """Минимальный клиент: поиск треков, метаданные и адрес потока."""

    def __init__(
        self,
        token: str | None = None,
        transport: Any | None = None,
        timeout: float = 10.0,
        retries: int = 3,
        backoff: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        api_root: str = API_ROOT,
    ):
        self._token = (token or "").strip() or None
        self._transport = transport or UrllibTransport()
        self._timeout = max(1.0, float(timeout))
        self._retries = max(1, int(retries))
        self._backoff = max(0.0, float(backoff))
        self._policy = RetryPolicy(retries=self._retries, backoff=self._backoff)
        self._sleep = sleep
        self._rng = rng or random.Random()
        self._api_root = api_root.rstrip("/")

    @property
    def token(self) -> str | None:
        return self._token

    def set_token(self, token: str | None) -> None:
        self._token = (token or "").strip() or None

    # --- API ----------------------------------------------------------
    def search_tracks(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Только полные треки: ``access=playable`` вместо 30-секундных превью."""
        payload = self._get_json(
            "/tracks",
            {
                "q": query,
                "limit": max(1, int(limit)),
                "access": PLAYABLE_ACCESS,
                "linked_partitioning": 1,
            },
        )
        if isinstance(payload, dict):
            items = payload.get("collection") or []
        else:
            items = payload or []
        return [item for item in items if isinstance(item, dict)]

    def verify(self) -> None:
        """Проверить ключ дешёвым запросом — сразу, а не на первом поиске."""
        self._get_json("/tracks", {"limit": 1, "access": PLAYABLE_ACCESS})

    def track(self, track_id: str) -> dict[str, Any]:
        payload = self._get_json(f"/tracks/{self._quote(track_id)}")
        if not isinstance(payload, dict) or not payload.get("id"):
            raise TrackUnavailable("SoundCloud не вернул данные трека")
        return payload

    def stream_location(self, track_id: str) -> str:
        """Разрешить редирект ``/stream`` в подписанный адрес CDN для mpv."""
        headers, params = self._auth()
        url = self._url(f"/tracks/{self._quote(track_id)}/stream", params)
        budget = self._policy.budget(self._sleep, self._rng)
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self._transport.resolve(url, headers, self._timeout)
            except NetworkError:
                if not budget.wait(attempt):
                    raise
                continue
            if is_transient_status(response.status) and budget.wait(
                attempt, parse_retry_after(response.headers)
            ):
                continue
            return self._stream_result(response)

    @staticmethod
    def _stream_result(response: HttpResponse) -> str:
        location = response.header("Location")
        if response.status in REDIRECT_STATUSES:
            if not location:
                raise ApiError("SoundCloud не вернул адрес потока")
            # В mpv уходит только абсолютный http(s): file:, относительные
            # адреса и прочие схемы из ответа отвергаются, как у Яндекса.
            checked = valid_stream_url(location)
            if checked is None:
                raise ApiError("SoundCloud вернул непригодный адрес потока")
            return checked
        if response.status == 401:
            raise AuthError("SoundCloud отклонил ключ: проверьте client_id/access token")
        if response.status in (403, 404):
            raise TrackUnavailable(
                "SoundCloud не отдаёт поток: трек заблокирован или доступен только превью"
            )
        if response.status == 429:
            raise ApiError("SoundCloud ограничил частоту запросов: подождите и повторите")
        if response.status >= 500:
            raise NetworkError(f"CDN SoundCloud ответил {response.status}")
        raise ApiError(f"SoundCloud вернул {response.status} вместо адреса потока")

    # --- внутреннее ---------------------------------------------------
    @staticmethod
    def _quote(track_id: str) -> str:
        return urllib.parse.quote(str(track_id), safe="")

    def _auth(self) -> tuple[dict[str, str], dict[str, str]]:
        if not self._token:
            raise AuthError(
                "Нет ключа SoundCloud. Выполните: neurowave login --token <client_id>"
            )
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        params: dict[str, str] = {}
        if self._token.startswith(USER_TOKEN_PREFIX):
            headers["Authorization"] = f"OAuth {self._token}"
        else:
            params["client_id"] = self._token
        return headers, params

    def _url(self, path: str, params: Mapping[str, str]) -> str:
        query = urllib.parse.urlencode(
            {key: value for key, value in params.items() if value not in (None, "")}
        )
        return f"{self._api_root}{path}" + (f"?{query}" if query else "")

    def _get_json(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        headers, auth_params = self._auth()
        merged: dict[str, Any] = {**auth_params, **(params or {})}
        url = self._url(path, merged)
        budget = self._policy.budget(self._sleep, self._rng)
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self._transport.json(url, headers, self._timeout)
            except NetworkError:
                # Обрыв сети на чтении повторяем так же, как 5xx.
                if not budget.wait(attempt):
                    raise
                continue
            if 200 <= response.status < 300:
                return response.json()
            if response.status == 401:
                raise AuthError("SoundCloud отклонил ключ: проверьте client_id/access token")
            if response.status in (403, 404):
                raise TrackUnavailable(f"SoundCloud: нет доступа ({response.status})")
            if is_transient_status(response.status) and budget.wait(
                attempt, parse_retry_after(response.headers)
            ):
                continue
            if response.status == 429:
                raise ApiError("SoundCloud ограничил частоту запросов: подождите и повторите")
            raise ApiError(f"SoundCloud вернул {response.status}")
