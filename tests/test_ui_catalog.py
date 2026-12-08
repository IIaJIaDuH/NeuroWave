"""UI-02 B3: шлюз каталога на фейковом адаптере (без Qt и без сети)."""

from __future__ import annotations

from typing import Any

import pytest

from neurowave.domain import NamedRef, SearchResults
from neurowave.errors import CapabilityMissing
from neurowave.providers.base import Capability
from neurowave.providers.router import ProviderRouter
from neurowave.storage.db import Database
from neurowave.ui.data import PageStatus, state_from_error
from neurowave.ui.data.catalog import CatalogGateway
from tests.conftest import make_track


class RichAdapter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []

    def search(self, text: str, limit: int = 20, kind: str = "all") -> SearchResults:
        self.calls.append(("search", (text, limit)))
        return SearchResults(tracks=(make_track(1),), artists=(NamedRef("a1", "Artist"),))

    def account(self) -> Any:
        return None

    def liked_tracks(self, limit: int = 100) -> list:
        self.calls.append(("liked", limit))
        return [make_track(2), make_track(3)]

    def like(self, track_id: str) -> bool:
        return True

    def unlike(self, track_id: str) -> bool:
        return True

    def playlists(self) -> list[NamedRef]:
        return [NamedRef("p1", "Мой плейлист", "2 трека")]

    def playlist_tracks(self, identifier: Any, limit: int = 200) -> list:
        self.calls.append(("playlist_tracks", (identifier, limit)))
        return [make_track(4)]


class BareAdapter:
    """Ничего не умеет."""


def test_every_method_goes_to_adapter() -> None:
    adapter = RichAdapter()
    gateway = CatalogGateway(adapter)
    assert gateway.search("abc", limit=5).tracks[0].id == "1"
    assert [t.id for t in gateway.liked(10)] == ["2", "3"]
    refs = gateway.playlists()
    assert refs == [NamedRef("p1", "Мой плейлист", "2 трека")]
    assert [t.id for t in gateway.playlist_tracks(refs[0], limit=7)] == ["4"]
    assert ("search", ("abc", 5)) in adapter.calls
    assert ("liked", 10) in adapter.calls
    assert ("playlist_tracks", ("p1", 7)) in adapter.calls


def test_supports_by_adapter_methods() -> None:
    gateway = CatalogGateway(RichAdapter())
    assert gateway.supports(Capability.CATALOG)
    assert gateway.supports(Capability.LIBRARY)
    assert gateway.supports(Capability.PLAYLISTS)
    assert not gateway.supports(Capability.PERSONAL_RADIO)
    assert not CatalogGateway(BareAdapter()).supports(Capability.CATALOG)


@pytest.mark.parametrize(
    ("call", "needle"),
    [
        (lambda g: g.search("x"), "поиск"),
        (lambda g: g.liked(), "медиатек"),
        (lambda g: g.playlists(), "плейлист"),
        (lambda g: g.playlist_tracks(NamedRef("p", "P")), "плейлист"),
    ],
)
def test_missing_capability_raises_russian_error(call: Any, needle: str) -> None:
    gateway = CatalogGateway(BareAdapter())
    with pytest.raises(CapabilityMissing) as info:
        call(gateway)
    assert needle in str(info.value).lower()
    state = state_from_error(info.value, "загрузить")
    assert state.status is PageStatus.UNSUPPORTED
    assert state.message == str(info.value)


def test_router_declaration_limits_capabilities() -> None:
    adapter = RichAdapter()  # методы есть, но SoundCloud не заявляет библиотеку
    router = ProviderRouter({"soundcloud": lambda: adapter}, default="soundcloud")
    gateway = CatalogGateway(adapter, router=router)
    assert gateway.provider_title() == "SoundCloud"
    assert gateway.supports(Capability.CATALOG)
    assert not gateway.supports(Capability.LIBRARY)
    with pytest.raises(CapabilityMissing):
        gateway.liked()


def test_router_with_declared_capability_and_methods() -> None:
    adapter = RichAdapter()
    router = ProviderRouter({"yandex": lambda: adapter}, default="yandex")
    gateway = CatalogGateway(adapter, router=router)
    assert gateway.provider_title() == "Яндекс Музыка"
    assert gateway.supports(Capability.PLAYLISTS)


def test_provider_title_without_router() -> None:
    assert CatalogGateway(RichAdapter()).provider_title() == "Сервис"


def test_recent_without_store_is_empty() -> None:
    assert CatalogGateway(RichAdapter()).recent() == []


def test_recent_reads_history(tmp_path: Any) -> None:
    db = Database(tmp_path / "db.sqlite")
    try:
        for number, when in ((1, 1.0), (2, 2.0), (3, 3.0)):
            db.record_play(make_track(number, provider="yandex"), played_at=when)
        gateway = CatalogGateway(RichAdapter(), store=db)
        assert [t.id for t in gateway.recent(2)] == ["3", "2"]
    finally:
        db.close()


def test_methods_work_without_store_and_router() -> None:
    gateway = CatalogGateway(RichAdapter(), router=None, store=None)
    assert gateway.search("q").tracks
