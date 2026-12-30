"""UI-02 B5: подключение шлюза каталога и загрузчика к окну и к CLI."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.audio import NullBackend  # noqa: E402
from neurowave.config import Settings  # noqa: E402
from neurowave.dispatcher import CommandDispatcher  # noqa: E402
from neurowave.player import PlayerService  # noqa: E402
from neurowave.ui.data.catalog import CatalogGateway  # noqa: E402
from neurowave.ui.data.loader import Loader  # noqa: E402
from neurowave.ui.viewmodel import PlayerViewModel  # noqa: E402
from tests.conftest import FakeAdapter  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.fixture
def parts(qapp, tmp_path, monkeypatch):
    from neurowave.ui.app import _build_window

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    backend = NullBackend()
    backend.is_running = True
    player = PlayerService(adapter=FakeAdapter(), backend=backend, settings=Settings(), prefetch=False)
    model = PlayerViewModel(player, dispatcher=CommandDispatcher())
    windows = []
    loaders: list[Loader] = []

    def build(**kwargs):
        window = _build_window(model, **kwargs)
        windows.append(window)
        return window

    def make_loader() -> Loader:
        loader = Loader()
        loaders.append(loader)
        return loader

    yield build, make_loader
    for window in windows:
        window.close()
    for loader in loaders:
        loader.close()
    model.close()


def test_window_without_catalog_has_own_loader(parts) -> None:
    build, _ = parts
    window = build()
    assert window._catalog is None
    assert isinstance(window._loader, Loader)


def test_window_accepts_catalog_and_loader(parts) -> None:
    build, make_loader = parts
    catalog = CatalogGateway(FakeAdapter())
    loader = make_loader()
    window = build(catalog=catalog, loader=loader)
    assert window._catalog is catalog
    assert window._loader is loader


def test_closing_window_closes_own_loader(parts) -> None:
    build, _ = parts
    window = build()
    loader = window._loader
    window.close()
    assert loader._closed is True
    assert loader.request("k", lambda: [1], "x") == 1  # после закрытия не падает
    assert loader.drain() == []


def test_closing_window_keeps_injected_loader(parts) -> None:
    build, make_loader = parts
    loader = make_loader()
    window = build(loader=loader)
    window.close()
    assert loader._closed is False


def test_cmd_app_passes_catalog_gateway(monkeypatch) -> None:
    import neurowave.ui.app as app_module
    from neurowave.cli_commands import playback

    captured: dict[str, object] = {}
    player = SimpleNamespace(stop=lambda: None, close=lambda: None)
    monkeypatch.setattr(playback, "_build_player", lambda args, ctx: player)
    monkeypatch.setattr(app_module, "is_available", lambda: (True, ""))

    def fake_run(p, catalog=None, save_settings=None, mpris=False):
        captured["player"] = p
        captured["catalog"] = catalog
        captured["save_settings"] = save_settings
        return 0

    monkeypatch.setattr(app_module, "run_window", fake_run)
    ctx = SimpleNamespace(adapter=FakeAdapter(), router=None, db=None, save_settings=lambda: None)
    assert playback._cmd_app(SimpleNamespace(), ctx) == 0
    assert captured["player"] is player
    catalog = captured["catalog"]
    assert isinstance(catalog, CatalogGateway)
    assert catalog._adapter is ctx.adapter
    assert catalog._store is None
