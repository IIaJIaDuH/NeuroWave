"""UI-02d / A2–A3: загрузчик и дисковый кеш обложек (гейты 1–4).

Сеть в тестах не используется: вместо ``urlopen`` подставляется фейковый opener.
"""

from __future__ import annotations

import email.message
import hashlib
import io
import logging
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from neurowave import USER_AGENT
from neurowave.ui.data import covers
from neurowave.ui.data.covers import (
    DISK_LIMIT_BYTES,
    MAX_COVER_BYTES,
    CoverFetcher,
    CoverStore,
    cover_url_for,
    is_allowed,
)

HOSTS = frozenset({"avatars.yandex.net"})
GOOD = "https://avatars.yandex.net/get-yandex-music-content/1/abc/200x200"


class FakeResponse:
    """Минимальный ответ: ``read(n)`` отдаёт не больше ``n`` байт."""

    def __init__(self, body: bytes, status: int = 200) -> None:
        self._stream = io.BytesIO(body)
        self.status = status
        self.closed = False

    def read(self, amount: int = -1) -> bytes:
        return self._stream.read(amount)

    def close(self) -> None:
        self.closed = True


class FakeOpener:
    """Записывает запросы; отдаёт заготовленный ответ или бросает исключение."""

    def __init__(self, body: bytes = b"\x89PNG-data", status: int = 200, error: BaseException | None = None) -> None:
        self.body = body
        self.status = status
        self.error = error
        self.requests: list[urllib.request.Request] = []
        self.timeouts: list[float] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> Any:
        self.requests.append(request)
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return FakeResponse(self.body, self.status)


def make_fetcher(
    tmp_path: Path,
    opener: FakeOpener | None = None,
    *,
    local_root: Path | None = None,
    limit: int = DISK_LIMIT_BYTES,
) -> tuple[CoverFetcher, CoverStore, FakeOpener]:
    store = CoverStore(tmp_path / "covers", limit=limit)
    fake = opener if opener is not None else FakeOpener()
    fetcher = CoverFetcher(store, HOSTS, local_root, opener=fake)
    return fetcher, store, fake


# --- cover_url_for -----------------------------------------------------------


def test_cover_url_for_substitutes_size() -> None:
    template = "https://avatars.yandex.net/get-yandex-music-content/1/abc/%%"

    assert cover_url_for(template, 200) == "https://avatars.yandex.net/get-yandex-music-content/1/abc/200x200"
    assert cover_url_for(template, 400) == "https://avatars.yandex.net/get-yandex-music-content/1/abc/400x400"


def test_cover_url_for_none_and_empty_give_none() -> None:
    assert cover_url_for(None, 200) is None
    assert cover_url_for("", 200) is None


def test_cover_url_for_without_marker_returns_same_url() -> None:
    assert cover_url_for(GOOD, 200) == GOOD


def test_cover_url_for_rejects_non_positive_size() -> None:
    with pytest.raises(ValueError):
        cover_url_for("https://avatars.yandex.net/x/%%", 0)


# --- гейт 1: is_allowed -------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        GOOD,
        "https://avatars.yandex.net/",
        "https://AVATARS.yandex.net/x/200x200",
        "https://avatars.yandex.net:443/x",
    ],
)
def test_is_allowed_accepts_https_whitelisted_host(url: str) -> None:
    assert is_allowed(url, HOSTS, None) is True


@pytest.mark.parametrize(
    "url",
    [
        "http://avatars.yandex.net/x",  # не https
        "ftp://avatars.yandex.net/x",
        "https://evil.example/x",  # чужой хост
        "https://avatars.yandex.net.evil.com/x",  # поддомен-обманка
        "https://evil.com.avatars.yandex.net/x",
        "https://avatars.yandex.net@evil.com/x",  # user@host: реальный хост evil.com
        "https://user@avatars.yandex.net/x",  # user@host: учётные данные
        "https://@avatars.yandex.net/x",
        "https://avatars.yandex.net:8443/x",  # нестандартный порт
        "https://avatars.yandex.net./x",  # точка в конце
        "https:///x",
        "https://evil.example/avatars.yandex.net",
        "avatars.yandex.net/x",
        "",
        "https://[::1/x",  # битый адрес
    ],
)
def test_is_allowed_rejects_other_urls(url: str) -> None:
    assert is_allowed(url, HOSTS, None) is False


def test_is_allowed_file_inside_root(tmp_path: Path) -> None:
    root = tmp_path / "music"
    (root / "album").mkdir(parents=True)
    cover = root / "album" / "cover.jpg"
    cover.write_bytes(b"x")

    assert is_allowed(cover.as_uri(), frozenset(), root) is True


def test_is_allowed_file_outside_root_rejected(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"x")

    assert is_allowed(outside.as_uri(), frozenset(), root) is False


def test_is_allowed_file_dotdot_escape_rejected(tmp_path: Path) -> None:
    root = tmp_path / "music"
    (root / "album").mkdir(parents=True)
    (tmp_path / "secret.jpg").write_bytes(b"x")

    url = f"file://{root}/album/../../secret.jpg"

    assert is_allowed(url, frozenset(), root) is False


def test_is_allowed_file_symlink_escape_rejected(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()
    target = tmp_path / "secret.jpg"
    target.write_bytes(b"x")
    link = root / "cover.jpg"
    os.symlink(target, link)

    assert is_allowed(link.as_uri(), frozenset(), root) is False


def test_is_allowed_file_without_root_rejected(tmp_path: Path) -> None:
    cover = tmp_path / "cover.jpg"

    assert is_allowed(cover.as_uri(), frozenset(), None) is False


def test_is_allowed_file_with_remote_host_rejected(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()

    assert is_allowed(f"file://evil.example{root}/cover.jpg", frozenset(), root) is False


def test_fetch_disallowed_url_never_calls_opener(tmp_path: Path) -> None:
    fetcher, _store, opener = make_fetcher(tmp_path)

    for url in ("http://avatars.yandex.net/x", "https://evil.example/x", "https://avatars.yandex.net.evil.com/x"):
        assert fetcher.fetch(url) is None

    assert opener.requests == []


def test_fetch_file_outside_root_is_not_read(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()
    outside = tmp_path / "cover.jpg"
    outside.write_bytes(b"secret")
    fetcher, _store, _opener = make_fetcher(tmp_path, local_root=root)

    assert fetcher.fetch(outside.as_uri()) is None


def test_fetch_local_file_inside_root(tmp_path: Path) -> None:
    root = tmp_path / "music"
    album = root / "album"
    album.mkdir(parents=True)
    (album / "cover.jpg").write_bytes(b"local-image")
    fetcher, _store, opener = make_fetcher(tmp_path, local_root=root)

    assert fetcher.fetch((album / "cover.jpg").as_uri()) == b"local-image"
    assert opener.requests == []  # файл читается с диска, без сети


def test_fetch_local_file_over_limit_is_none(tmp_path: Path) -> None:
    root = tmp_path / "music"
    root.mkdir()
    (root / "big.jpg").write_bytes(b"x" * (MAX_COVER_BYTES + 1))
    fetcher, _store, _opener = make_fetcher(tmp_path, local_root=root)

    assert fetcher.fetch((root / "big.jpg").as_uri()) is None


# --- гейт 2: заголовки запроса ------------------------------------------------


def test_request_carries_only_user_agent(tmp_path: Path) -> None:
    fetcher, _store, opener = make_fetcher(tmp_path)

    assert fetcher.fetch(GOOD) == b"\x89PNG-data"

    assert len(opener.requests) == 1
    request = opener.requests[0]
    names = {name.lower() for name in request.headers} | {name.lower() for name in request.unredirected_hdrs}
    assert names == {"user-agent"}
    assert request.get_header("User-agent") == USER_AGENT
    assert request.get_method() == "GET"
    assert request.full_url == GOOD


def test_request_has_no_authorization_or_cookie(tmp_path: Path) -> None:
    fetcher, _store, opener = make_fetcher(tmp_path)

    fetcher.fetch(GOOD)

    request = opener.requests[0]
    forbidden = {"authorization", "cookie", "x-yandex-music-token"}
    seen = {name.lower() for name in (*request.headers, *request.unredirected_hdrs)}
    assert not (forbidden & seen)
    assert request.get_header("Authorization") is None
    assert request.get_header("Cookie") is None


def test_request_timeout_is_five_seconds(tmp_path: Path) -> None:
    fetcher, _store, opener = make_fetcher(tmp_path)

    fetcher.fetch(GOOD)

    assert opener.timeouts == [5.0]


# --- гейт 3: размер, таймаут, ошибки, не-200 ----------------------------------


def test_response_exactly_at_limit_is_returned(tmp_path: Path) -> None:
    body = b"a" * MAX_COVER_BYTES
    fetcher, _store, _opener = make_fetcher(tmp_path, FakeOpener(body=body))

    assert fetcher.fetch(GOOD) == body


def test_response_over_limit_is_none(tmp_path: Path) -> None:
    body = b"a" * (MAX_COVER_BYTES + 1)
    fetcher, store, _opener = make_fetcher(tmp_path, FakeOpener(body=body))

    assert fetcher.fetch(GOOD) is None
    assert store.get(GOOD) is None  # слишком большое в кеш не попадает


def test_read_never_asks_for_more_than_limit_plus_one(tmp_path: Path) -> None:
    class CountingResponse:
        """Бесконечный поток: проверяем, что клиент сам остановится на лимите."""

        status = 200

        def __init__(self) -> None:
            self.requested = 0
            self.asked: list[int] = []

        def read(self, amount: int = -1) -> bytes:
            assert amount >= 0, "чтение без ограничения недопустимо"
            self.asked.append(amount)
            self.requested += amount
            return b"b" * amount

        def close(self) -> None:
            pass

    response = CountingResponse()

    def opener(request: urllib.request.Request, timeout: float) -> Any:
        return response

    store = CoverStore(tmp_path / "covers")
    fetcher = CoverFetcher(store, HOSTS, None, opener=opener)

    assert fetcher.fetch(GOOD) is None
    assert max(response.asked) <= MAX_COVER_BYTES + 1
    assert response.requested <= MAX_COVER_BYTES + 1


def test_timeout_is_none_and_logs_only_type(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    secret_url = GOOD + "?token=SECRET123"
    fetcher, _store, _opener = make_fetcher(
        tmp_path, FakeOpener(error=TimeoutError("SECRET123 timed out"))
    )

    with caplog.at_level(logging.DEBUG, logger="neurowave"):
        assert fetcher.fetch(secret_url) is None

    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "TimeoutError" in text
    assert "SECRET123" not in text
    assert "avatars.yandex.net" not in text


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("unreachable"),
        ConnectionResetError("reset"),
        OSError("boom"),
    ],
)
def test_network_errors_give_none(tmp_path: Path, error: BaseException) -> None:
    fetcher, _store, _opener = make_fetcher(tmp_path, FakeOpener(error=error))

    assert fetcher.fetch(GOOD) is None


def test_non_200_status_is_none(tmp_path: Path) -> None:
    fetcher, store, _opener = make_fetcher(tmp_path, FakeOpener(status=302))

    assert fetcher.fetch(GOOD) is None
    assert store.get(GOOD) is None


def test_empty_body_is_none(tmp_path: Path) -> None:
    fetcher, store, _opener = make_fetcher(tmp_path, FakeOpener(body=b""))

    assert fetcher.fetch(GOOD) is None
    assert store.get(GOOD) is None


# --- редиректы: только разрешённые хосты -------------------------------------


def _redirect(target: str) -> urllib.request.Request | None:
    handler = covers._AllowedRedirectHandler(HOSTS)
    original = urllib.request.Request(GOOD)
    return handler.redirect_request(
        original, io.BytesIO(), 302, "Found", email.message.Message(), target
    )


def test_redirect_to_whitelisted_https_host_is_followed() -> None:
    new = _redirect("https://avatars.yandex.net/other/200x200")

    assert new is not None
    assert new.full_url == "https://avatars.yandex.net/other/200x200"


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/x",
        "http://avatars.yandex.net/x",
        "https://avatars.yandex.net.evil.com/x",
        "https://avatars.yandex.net@evil.com/x",
        f"file://{os.sep}etc{os.sep}passwd",
    ],
)
def test_redirect_to_other_target_is_refused(target: str) -> None:
    assert _redirect(target) is None


def test_redirect_limit_is_small() -> None:
    assert 0 < covers._AllowedRedirectHandler.max_redirections <= 3


def test_redirect_refused_yields_none_end_to_end(tmp_path: Path) -> None:
    class RedirectingOpener(FakeOpener):
        def __call__(self, request: urllib.request.Request, timeout: float) -> Any:
            self.requests.append(request)
            return FakeResponse(b"", status=302)

    fetcher, _store, _opener = make_fetcher(tmp_path, RedirectingOpener())

    assert fetcher.fetch(GOOD) is None


# --- гейт 4: дисковый кеш -----------------------------------------------------


def test_cache_file_name_is_sha256_of_url(tmp_path: Path) -> None:
    store = CoverStore(tmp_path / "covers")
    store.put(GOOD, b"data")

    expected = tmp_path / "covers" / (hashlib.sha256(GOOD.encode("utf-8")).hexdigest() + ".img")
    assert expected.is_file()


def test_cache_hit_and_miss(tmp_path: Path) -> None:
    store = CoverStore(tmp_path / "covers")

    assert store.get(GOOD) is None  # промах: каталога ещё нет
    store.put(GOOD, b"payload")

    assert store.get(GOOD) == b"payload"
    assert store.get(GOOD + "&other=1") is None


def test_fetch_uses_cache_on_second_call(tmp_path: Path) -> None:
    fetcher, _store, opener = make_fetcher(tmp_path)

    assert fetcher.fetch(GOOD) == b"\x89PNG-data"
    assert fetcher.fetch(GOOD) == b"\x89PNG-data"

    assert len(opener.requests) == 1


def test_get_does_not_rewrite_content(tmp_path: Path) -> None:
    store = CoverStore(tmp_path / "covers")
    store.put(GOOD, b"stable")
    path = next((tmp_path / "covers").glob("*.img"))
    before = path.read_bytes()

    assert store.get(GOOD) == b"stable"

    assert path.read_bytes() == before


def test_put_over_max_is_not_stored(tmp_path: Path) -> None:
    store = CoverStore(tmp_path / "covers")

    store.put(GOOD, b"a" * (MAX_COVER_BYTES + 1))

    assert store.get(GOOD) is None


def test_put_is_atomic_when_replace_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = CoverStore(tmp_path / "covers")
    store.put(GOOD, b"old")

    def broken_replace(src: str, dst: str) -> None:
        raise OSError("disk gone")

    monkeypatch.setattr(covers.os, "replace", broken_replace)
    store.put(GOOD, b"new-and-longer")

    monkeypatch.undo()
    assert store.get(GOOD) == b"old"
    leftovers = [p.name for p in (tmp_path / "covers").iterdir() if not p.name.endswith(".img")]
    assert leftovers == []


def test_put_failure_does_not_raise_and_cleans_temp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = CoverStore(tmp_path / "covers")

    def broken_fsync(fd: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(covers.os, "fsync", broken_fsync)

    store.put(GOOD, b"data")  # не должно бросать

    monkeypatch.undo()
    assert store.get(GOOD) is None
    assert list((tmp_path / "covers").iterdir()) == []  # временный файл удалён


def test_prune_removes_least_recently_accessed(tmp_path: Path) -> None:
    directory = tmp_path / "covers"
    payload = 100
    frame = payload + 32  # 32 байта — заголовок-контрольная сумма
    store = CoverStore(directory, limit=3 * frame + 10)
    urls = [f"https://avatars.yandex.net/{name}/200x200" for name in ("a", "b", "c")]
    for url in urls:
        store.put(url, b"x" * payload)

    # Давность: a — самый старый, потом b, потом c.
    for offset, url in zip((1000, 2000, 3000), urls, strict=True):
        os.utime(directory / (hashlib.sha256(url.encode()).hexdigest() + ".img"), (offset, offset))

    # Обращение к a обновляет его время доступа: теперь старейший — b.
    assert store.get(urls[0]) == b"x" * payload

    store.put("https://avatars.yandex.net/d/200x200", b"x" * payload)

    assert store.get(urls[1]) is None
    assert store.get(urls[0]) == b"x" * payload
    assert store.get(urls[2]) == b"x" * payload
    total = sum(p.stat().st_size for p in directory.glob("*.img"))
    assert total <= 3 * frame + 10


def test_prune_is_noop_under_limit(tmp_path: Path) -> None:
    store = CoverStore(tmp_path / "covers", limit=10_000)
    store.put(GOOD, b"x" * 50)

    store.prune()

    assert store.get(GOOD) == b"x" * 50


def test_default_limit_is_64_mib() -> None:
    assert DISK_LIMIT_BYTES == 64 * 1024 * 1024
    assert MAX_COVER_BYTES == 2 * 1024 * 1024


def test_corrupt_cache_file_is_removed_and_counts_as_miss(tmp_path: Path) -> None:
    directory = tmp_path / "covers"
    store = CoverStore(directory)
    store.put(GOOD, b"valid-image-bytes")
    path = next(directory.glob("*.img"))
    raw = bytearray(path.read_bytes())
    raw[-1] ^= 0xFF  # портим данные, контрольная сумма не сходится
    path.write_bytes(bytes(raw))

    assert store.get(GOOD) is None
    assert not path.exists()


def test_truncated_cache_file_is_removed(tmp_path: Path) -> None:
    directory = tmp_path / "covers"
    store = CoverStore(directory)
    store.put(GOOD, b"abc")
    path = next(directory.glob("*.img"))
    path.write_bytes(b"short")

    assert store.get(GOOD) is None
    assert not path.exists()


def test_corrupt_cache_entry_refetched_by_fetcher(tmp_path: Path) -> None:
    fetcher, store, opener = make_fetcher(tmp_path)
    fetcher.fetch(GOOD)
    path = next((tmp_path / "covers").glob("*.img"))
    path.write_bytes(b"garbage")

    assert fetcher.fetch(GOOD) == b"\x89PNG-data"
    assert len(opener.requests) == 2
    assert store.get(GOOD) == b"\x89PNG-data"


def test_local_cover_is_not_copied_to_disk_cache_and_change_is_seen(tmp_path: Path) -> None:
    """Локальная обложка уже на диске: копия в кеше не нужна и устаревала бы."""
    root = tmp_path / "music"
    album = root / "album"
    album.mkdir(parents=True)
    cover = album / "cover.jpg"
    cover.write_bytes(b"old-image")
    fetcher, store, _opener = make_fetcher(tmp_path, local_root=root)

    assert fetcher.fetch(cover.as_uri()) == b"old-image"
    assert store.get(cover.as_uri()) is None
    cover.write_bytes(b"new-image")
    assert fetcher.fetch(cover.as_uri()) == b"new-image"
