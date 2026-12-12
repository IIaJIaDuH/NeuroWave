"""Обложки у провайдеров: Яндекс (cover_uri), локальные файлы, белый список хостов."""

from __future__ import annotations

from types import SimpleNamespace

from neurowave.local import LocalMusicAdapter
from neurowave.providers.base import ProviderInfo
from neurowave.providers.local.spec import LOCAL_INFO
from neurowave.providers.yandex.spec import YANDEX_INFO
from neurowave.yandex import YandexMusicAdapter

_URI = "avatars.yandex.net/get-yandex-music-content/1/abc/%%"


def _ym_track(**extra: object) -> SimpleNamespace:
    base = {
        "id": 5,
        "title": "Song",
        "artists": [SimpleNamespace(name="Artist")],
        "albums": [SimpleNamespace(title="Album")],
        "duration_ms": 1000,
        "available": True,
    }
    base.update(extra)
    return SimpleNamespace(**base)


def test_yandex_cover_from_track() -> None:
    track = YandexMusicAdapter._to_track(_ym_track(cover_uri=_URI))
    assert track is not None
    assert track.cover_url == "https://" + _URI


def test_yandex_cover_from_first_album_when_track_has_none() -> None:
    albums = [SimpleNamespace(title="Album", cover_uri=None), SimpleNamespace(title="B", cover_uri=_URI)]
    track = YandexMusicAdapter._to_track(_ym_track(albums=albums))
    assert track is not None
    assert track.cover_url is None  # только первый альбом, как в плане
    albums = [SimpleNamespace(title="Album", cover_uri=_URI)]
    track = YandexMusicAdapter._to_track(_ym_track(albums=albums))
    assert track is not None
    assert track.cover_url == "https://" + _URI


def test_yandex_cover_absent_or_garbage_is_none() -> None:
    for value in (None, "", "   ", 42):
        track = YandexMusicAdapter._to_track(_ym_track(cover_uri=value))
        assert track is not None
        assert track.cover_url is None
    assert "cover_url" not in YandexMusicAdapter._to_track(_ym_track()).to_dict()  # type: ignore[union-attr]


def test_yandex_cover_scheme_not_doubled() -> None:
    track = YandexMusicAdapter._to_track(_ym_track(cover_uri="https://" + _URI))
    assert track is not None
    assert track.cover_url == "https://" + _URI
    track = YandexMusicAdapter._to_track(_ym_track(cover_uri="//" + _URI))
    assert track is not None
    assert track.cover_url == "https://" + _URI


def test_local_cover_found_case_insensitive_inside_root(tmp_path) -> None:
    root = tmp_path / "Music"
    (root / "Album").mkdir(parents=True)
    (root / "Album" / "a.mp3").write_bytes(b"x")
    (root / "Album" / "COVER.JPG").write_bytes(b"img")
    (root / "b.mp3").write_bytes(b"x")
    adapter = LocalMusicAdapter(root)
    by_id = {track.id: track for track in adapter.tracks()}
    cover = by_id["Album/a.mp3"].cover_url
    assert cover is not None
    assert cover.startswith("file://")
    assert cover.endswith("COVER.JPG")
    assert by_id["b.mp3"].cover_url is None


def test_local_cover_priority_and_names(tmp_path) -> None:
    root = tmp_path / "Music"
    root.mkdir()
    (root / "a.mp3").write_bytes(b"x")
    (root / "front.jpg").write_bytes(b"1")
    (root / "folder.jpg").write_bytes(b"2")
    (root / "random.jpg").write_bytes(b"3")
    adapter = LocalMusicAdapter(root)
    (track,) = adapter.tracks()
    assert track.cover_url is not None
    assert track.cover_url.endswith("folder.jpg")


def test_local_cover_ignores_symlink_outside_root(tmp_path) -> None:
    root = tmp_path / "Music"
    root.mkdir()
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"secret")
    (root / "a.mp3").write_bytes(b"x")
    (root / "cover.jpg").symlink_to(outside)
    (track,) = LocalMusicAdapter(root).tracks()
    assert track.cover_url is None


def test_local_cover_cached_per_directory(tmp_path, monkeypatch) -> None:
    root = tmp_path / "Music"
    root.mkdir()
    for name in ("a.mp3", "b.mp3", "c.mp3"):
        (root / name).write_bytes(b"x")
    (root / "cover.png").write_bytes(b"img")
    adapter = LocalMusicAdapter(root)
    calls: list[object] = []
    original = adapter._find_cover

    def counting(directory):  # type: ignore[no-untyped-def]
        calls.append(directory)
        return original(directory)

    monkeypatch.setattr(adapter, "_find_cover", counting)
    tracks = adapter.tracks()
    assert len({track.cover_url for track in tracks}) == 1
    assert tracks[0].cover_url is not None
    # Кеш по каталогу: _find_cover зовётся один раз на каталог, а не на файл.
    assert len(calls) == 1


def test_provider_cover_hosts() -> None:
    assert ProviderInfo(id="x", title="X").cover_hosts == frozenset()
    assert YANDEX_INFO.cover_hosts == frozenset({"avatars.yandex.net"})
    assert LOCAL_INFO.cover_hosts == frozenset()


def test_gateway_cover_hosts_and_local_root(tmp_path) -> None:
    from neurowave.providers.router import ProviderRouter
    from neurowave.ui.data.catalog import CatalogGateway

    fake_yandex = SimpleNamespace(provider="yandex")
    gateway = CatalogGateway(fake_yandex, router=ProviderRouter({"yandex": lambda: fake_yandex}, default="yandex"))
    assert gateway.cover_hosts() == frozenset({"avatars.yandex.net"})
    assert gateway.local_root() is None

    root = tmp_path / "Music"
    root.mkdir()
    local = LocalMusicAdapter(root)
    gateway = CatalogGateway(local, router=ProviderRouter({"local": lambda: local}, default="local"))
    assert gateway.cover_hosts() == frozenset()
    assert gateway.local_root() == root.resolve()


def test_gateway_without_router_has_no_cover_sources() -> None:
    from neurowave.ui.data.catalog import CatalogGateway

    gateway = CatalogGateway(SimpleNamespace())
    assert gateway.cover_hosts() == frozenset()
    assert gateway.local_root() is None
