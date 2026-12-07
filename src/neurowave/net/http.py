"""Общий HTTP-транспорт на urllib и тип ответа для клиентов провайдеров."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, ClassVar, Mapping

from ..errors import ApiError, NetworkError

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


@dataclass(frozen=True)
class HttpResponse:
    """Ответ транспорта: статус, заголовки и тело (может быть пустым)."""

    status: int
    headers: Mapping[str, str] = field(default_factory=dict)
    body: bytes = b""
    service: ClassVar[str] = "Сервис"

    def json(self) -> Any:
        if not self.body:
            return None
        try:
            return json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(f"{self.service} вернул некорректный JSON") from exc

    def header(self, name: str) -> str | None:
        """Заголовок без учёта регистра (urllib и тесты пишут по-разному)."""
        wanted = name.lower()
        for key, value in self.headers.items():
            if key.lower() == wanted:
                return value
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Не идти по редиректу: от CDN нужен только ``Location``."""

    def redirect_request(  # noqa: D401
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


class UrllibTransport:
    """Настоящая сеть. Тесты подменяют её фейком с тем же контрактом."""

    def request(
        self,
        method: str,
        url: str,
        headers: Mapping[str, str],
        body: bytes | None,
        timeout: float,
        *,
        follow_redirects: bool = True,
        response_class: type[HttpResponse] = HttpResponse,
    ) -> HttpResponse:
        request = urllib.request.Request(
            url, data=body, headers=dict(headers), method=method
        )
        try:
            if follow_redirects:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return response_class(
                        status=int(response.status),
                        headers=dict(response.headers.items()),
                        body=response.read(),
                    )
            opener = urllib.request.build_opener(_NoRedirect())
            with opener.open(request, timeout=timeout) as response:
                return response_class(
                    status=int(response.status),
                    headers=dict(response.headers.items()),
                    # Тело ответа без редиректа не читаем: нужен только Location.
                    body=b"",
                )
        except urllib.error.HTTPError as exc:
            try:
                known = dict((exc.headers or {}).items())
                if not follow_redirects and exc.code in REDIRECT_STATUSES:
                    return response_class(status=int(exc.code), headers=known)
                return response_class(status=int(exc.code), headers=known, body=exc.read() or b"")
            finally:
                # HTTPError держит сокет ответа: закрываем явно, не ждём сборщика.
                exc.close()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise NetworkError(f"Сеть недоступна: {exc}") from exc
