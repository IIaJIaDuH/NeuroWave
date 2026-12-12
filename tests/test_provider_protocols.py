"""Протоколы по возможностям: соответствие ``Capability`` ↔ методы адаптера (WO-12a)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from neurowave.config import Paths, Settings
from neurowave.domain import Quality, StreamInfo, Track
from neurowave.providers import Capability, ProviderContext
from neurowave.providers.local import LOCAL_SPEC
from neurowave.providers.registry import ProviderNotImplemented
from neurowave.providers.router import ProviderRouter
from neurowave.providers.soundcloud import SOUNDCLOUD_SPEC
from neurowave.providers.spotify import SPOTIFY_SPEC
from neurowave.providers.yandex import YANDEX_SPEC

SPECS = [YANDEX_SPEC, SOUNDCLOUD_SPEC, SPOTIFY_SPEC, LOCAL_SPEC]
SRC = Path(__file__).resolve().parents[1] / "src" / "neurowave"


@pytest.mark.parametrize("spec", SPECS, ids=lambda s: s.id)
def test_builtin_adapters_implement_declared_capabilities(spec, tmp_path) -> None:
    from neurowave.providers.protocols import missing_protocols

    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)})
    adapter = spec.factory(ProviderContext(token=None, paths=paths, settings=Settings()))
    assert missing_protocols(adapter, spec.info.capabilities) == []


def test_missing_protocols_reports_gaps() -> None:
    from neurowave.providers.protocols import missing_protocols

    class OnlyCatalog:
        def search(self, text, limit=20, kind="all"):
            raise NotImplementedError

        def account(self):
            raise NotImplementedError

    result = missing_protocols(OnlyCatalog(), {Capability.CATALOG, Capability.DIRECT_STREAM})
    assert result == ["StreamProvider"]


def test_every_capability_has_protocol_or_is_listed() -> None:
    from neurowave.providers.protocols import CAPABILITY_PROTOCOLS

    allowed_without_protocol = {Capability.LYRICS}
    for capability in Capability:
        assert capability in CAPABILITY_PROTOCOLS or capability in allowed_without_protocol, capability


def test_router_stream_url_uses_protocol() -> None:
    class NoStream:
        pass

    class WithStream:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def stream_url(self, track_id: str) -> StreamInfo:
            self.calls.append(track_id)
            return StreamInfo(f"x://{track_id}", Quality("mp3", 320))

    with_stream = WithStream()
    router = ProviderRouter({"plain": NoStream, "full": lambda: with_stream}, default="plain")
    with pytest.raises(ProviderNotImplemented) as excinfo:
        router.stream_url(Track(id="1", title="t", provider="plain"))
    assert str(excinfo.value) == "«plain» не отдаёт поток: воспроизведение возможно только в плеере сервиса."
    info = router.stream_url(Track(id="7", title="t", provider="full"))
    assert info.url == "x://7"
    assert with_stream.calls == ["7"]


def test_router_none_valued_attributes_behave_as_missing() -> None:
    class Nulls:
        stream_url = None
        wave_tracks = None
        wave_feedback = None

    router = ProviderRouter({"n": Nulls}, default="n")
    with pytest.raises(ProviderNotImplemented):
        router.stream_url(Track(id="1", title="t", provider="n"))
    with pytest.raises(ProviderNotImplemented):
        router.wave_tracks()
    assert router.wave_feedback("like", "n:1") is False


def test_no_getattr_duck_typing_left() -> None:
    pattern = re.compile(r"getattr\(.*adapter")
    files = [SRC / "providers" / "router.py", *sorted((SRC / "cli_commands").glob("*.py"))]
    offenders = [
        f"{path.name}:{number}: {line.strip()}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []


def test_implements_sees_methods_served_by_getattr_proxy():
    """Прокси стороннего плагина отдаёт методы через __getattr__ — как раньше,
    это считается реализацией (isinstance на Python 3.12+ его бы не увидел)."""
    from neurowave.providers.protocols import StreamProvider, implements

    class Inner:
        def stream_url(self, track_id):
            return track_id

    class Proxy:
        def __init__(self):
            self._inner = Inner()

        def __getattr__(self, name):
            return getattr(self._inner, name)

    assert implements(Proxy(), StreamProvider)


def test_implements_treats_none_attribute_as_missing_and_reads_properties():
    from neurowave.providers.protocols import StreamProvider, TokenHolder, implements

    class NoneStream:
        stream_url = None

    class WithToken:
        token = None  # свойство есть, значение пустое — протокол реализован

    assert not implements(NoneStream(), StreamProvider)
    assert implements(WithToken(), TokenHolder)
    assert not implements(object(), TokenHolder)


def test_protocol_members_lists_public_names():
    from neurowave.providers.protocols import StreamProvider, WaveFeedback, protocol_members

    assert protocol_members(StreamProvider) == ("stream_url",)
    assert protocol_members(WaveFeedback) == ("wave_feedback",)
