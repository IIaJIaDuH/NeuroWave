"""Снимки настоящего окна. Данные вымышлены, без сети и авторизации."""

from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from neurowave.audio import NullBackend
from neurowave.player import PlayerService
from neurowave.domain import NamedRef, SearchResults
from neurowave.providers.yandex.adapter import YandexMusicAdapter
from neurowave.ui.app import _build_window
from neurowave.ui.components.transition import PageTransition
from neurowave.ui.viewmodel import PlayerViewModel
from tests.conftest import FakeAdapter, make_track
from tests.test_ui_music_pages import FakeCatalog, ManualLoader


def show_measurement(card):
    """Измеряем два канала детерминированного тестового шума прямо в памяти."""
    from time import monotonic
    import numpy as np
    from neurowave.franky.analyzer import HOP
    from neurowave.franky.meter import Meter

    now = monotonic()
    rng = np.random.default_rng(1931)
    noise = rng.normal(size=(HOP * 20, 2))
    signal = np.cumsum(noise, axis=0)
    signal -= signal.mean(axis=0)
    signal = signal / np.max(np.abs(signal), axis=0) * [0.59, 0.32]
    data = np.asarray(signal * 32767, dtype="<i2")
    meter = Meter(1)
    frames = []
    for i, chunk in enumerate(np.split(data, 20)):
        frame = meter.push(chunk.tobytes(), now - (19 - i) * 0.02)
        if frame:
            frames.append(frame)
    card._show_frames(frames, now)
    for needle in card.needles:
        needle._sweep.setCurrentTime(needle._sweep.duration())
    card.status.setText("Тестовый шум  ·  48 кГц")


def run(out: Path, width: int = 1366, height: int = 768):
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    tracks = [
        replace(make_track(i + 1), title=name, artists=(artist,), album=album, duration_ms=173000 + i * 9000)
        for i, (name, artist, album) in enumerate(
            [
                ("Северный свет", "Полюс", "После полуночи"),
                ("Орбита", "Luma", "Signal"),
                ("Зелёный шум", "Маяк", "Радио"),
                ("Гравитация", "Кварц", "Перигей"),
                ("Обратный ток", "Impulse", "In Phase"),
                ("Пятый этаж", "Смена", "Новые окна"),
                ("Тёплый дождь", "Туман", "Капли"),
                ("Контуры", "Призма", "Форма"),
                ("На глубине", "Море", "Прилив"),
                ("Звёздный город", "Янтарь", "Космос"),
                ("Винил", "Фоно", "На повторе"),
                ("Пора в путь", "Бюро", "Куда угодно"),
            ]
        )
    ]
    refs = [NamedRef(str(i), s) for i, s in enumerate(["Ночной маршрут", "Для работы", "За городом", "Утро у моря"])]

    class DemoCatalog(FakeCatalog):
        def can_dislike_wave(self):
            return True

        def can_tune_wave(self):
            return True

        def describe_wave(self, values):
            return YandexMusicAdapter.describe_wave(*values)

    catalog = DemoCatalog()
    catalog.values.update(recent=tracks, liked=tracks, playlists=refs, wave_source="Персональное радио")
    catalog.playlist_tracks_by_id["0"] = tracks
    catalog.search_results["Свет"] = SearchResults(tracks=(tracks[0],))
    loader = ManualLoader(auto=True)
    b = NullBackend()
    b.is_running = True
    p = PlayerService(adapter=FakeAdapter(tracks), backend=b, prefetch=False)
    v = PlayerViewModel(p)
    w = _build_window(v, catalog=catalog, loader=loader, tray_factory=lambda: None)
    try:
        w.resize(width, height)
        w.show()
        p.start_wave()
        for name in [
            "home",
            "wave",
            "library",
            "nowplaying",
            "album",
            "spectrum",
            "franky",
            "soundlab",
            "search",
            "favorites",
            "playlists",
            "queue",
            "settings",
            "mini",
        ]:
            if name == "mini":
                w._open_mini()
            elif name in ("album", "spectrum"):
                w._nowplaying.mode_buttons[name].click()
            else:
                w._sidebar.select(name)
            if name == "soundlab":
                w._soundlab.rack.preset("Тёплый")
                w._soundlab.analyzer.toggle.setChecked(True)
            if name == "spectrum":
                w._nowplaying.scope.toggle.setChecked(True)
                w._nowplaying.scope.band_buttons[64].click()
            if name == "wave":
                for knob, value in zip(w._music_pages["wave"].knobs, [65, 81, 73, 38], strict=True):
                    knob.setValue(value)
                for _ in range(3):
                    p.next_track()
                    w._refresh()
            if name == "search":
                w._music_pages[name].set_query("Свет")
                QTest.qWait(390)
            if name == "playlists":
                w._music_pages[name].open_ref(refs[0])
            w._drain_pages()
            w._refresh()
            QTest.qWait(150)
            transition = w.findChild(PageTransition)
            for _ in range(60):
                if not transition.isVisible():
                    break
                QTest.qWait(20)
            assert not transition.isVisible(), name
            app.processEvents()
            target = w._mini_player() if name == "mini" else w
            print(name, target.size(), target.minimumSizeHint(), flush=True)
            if name == "home" and height >= 768:
                assert w._music_pages["home"].widget.verticalScrollBar().maximum() == 0
            assert (target.width(), target.height()) == ((420, 160) if name == "mini" else (width, height))
            if name in ("soundlab", "spectrum"):
                show_measurement(w._soundlab.analyzer if name == "soundlab" else w._nowplaying.scope)
            assert target.grab().save(str(out / (name + ".png")))
    finally:
        w.close()
        v.close()
        loader.close()
        app.processEvents()


if __name__ == "__main__":
    with TemporaryDirectory() as base:
        os.environ["NEUROWAVE_HOME"] = base
        run(Path(sys.argv[1]), *map(int, sys.argv[2:]))
