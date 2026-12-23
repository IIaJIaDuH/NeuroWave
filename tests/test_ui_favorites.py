"""UI-02c часть B: лайки с подтверждением, «Избранное», плеер-бар (Qt offscreen).

Шлюз и загрузчик — двойники из ``test_ui_music_pages``: ответы приходят тогда,
когда решает тест. Гейты плана: нет ♥ до ответа ``True``; один клик — один
вызов; ``unlike`` только после диалога; секрет исключения нигде не виден;
обращения к ``catalog.like/unlike`` — только в лямбдах загрузчика.
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6.QtWidgets", reason="нет PySide6")

from neurowave.domain import Track  # noqa: E402
from neurowave.errors import (  # noqa: E402
    ApiError,
    AuthError,
    CapabilityMissing,
    NetworkError,
    SubscriptionRequired,
)
from neurowave.ui.data.catalog import CatalogGateway, LikeAbility  # noqa: E402
from neurowave.ui.data.like_controller import (  # noqa: E402
    CHECKING_TEXT,
    PENDING_TEXT,
    LikeController,
)
from neurowave.ui.data.likes import (  # noqa: E402
    LIKE_NOT_CONFIRMED,
    UNLIKE_NOT_CONFIRMED,
    LikeBook,
    LikeStatus,
)
from neurowave.ui.data.page_state import PageStatus  # noqa: E402
from neurowave.ui.viewmodel import UiState  # noqa: E402
from tests.conftest import FakeAdapter, make_track  # noqa: E402
from tests.test_ui_music_pages import (  # noqa: E402,F401
    SECRET,
    UI,
    FakeCatalog,
    ManualLoader,
    _catalog_access_outside_loader,
    core,
    guarded_direct,
    qapp,
    texts_of,
)

ROOT = Path(__file__).resolve().parent.parent


# --- двойники -------------------------------------------------------------
class LikeCatalog(FakeCatalog):
    """Шлюз с лайками: результат или исключение задаёт тест, потоки запоминаются."""

    def __init__(self) -> None:
        super().__init__()
        self.ability = LikeAbility(library=True, provider="yandex", reason="")
        self.like_result = True
        self.like_calls: list[tuple[str, str, str]] = []

    def like_ability(self) -> LikeAbility:
        self._hit("caps")
        return self.ability

    def like(self, track: Track) -> bool:
        self.like_calls.append(("like", track.key, threading.current_thread().name))
        self._hit("like")
        return self.like_result

    def unlike(self, track: Track) -> bool:
        self.like_calls.append(("unlike", track.key, threading.current_thread().name))
        self._hit("unlike")
        return self.like_result

    @property
    def ops(self) -> list[tuple[str, str]]:
        return [(op, key) for op, key, _ in self.like_calls]


class Confirm:
    """Диалог подтверждения: отвечает заданным значением и помнит вопросы."""

    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.asked: list[Track] = []

    def __call__(self, track: Track) -> bool:
        self.asked.append(track)
        return self.answer


def yt(number: int, **overrides: Any) -> Track:
    overrides.setdefault("provider", "yandex")
    return make_track(number, **overrides)


class Rig:
    """Контроллер, ручной загрузчик и шлюз-двойник; закрывается фикстурой."""

    def __init__(self, catalog: LikeCatalog | None = None, confirm: Confirm | None = None) -> None:
        self.catalog = catalog or LikeCatalog()
        self.confirm = confirm or Confirm()
        self.loader = ManualLoader()
        self.book = LikeBook()
        self.likes = LikeController(self.book, self.catalog, self.loader, self.confirm)
        self.pages: list[Any] = []

    def settle(self) -> None:
        """Выполнить все ожидающие запросы и раздать результаты как ``drain_pages``."""
        self.loader.flush()
        for result in self.loader.drain():
            if self.likes.handles(result.key):
                self.likes.apply(result)
            for page in self.pages:
                if page.handles(result.key):
                    page.apply(result)

    def ready(self) -> Rig:
        self.likes.start()
        self.settle()
        return self


@pytest.fixture
def rig_factory(core):  # noqa: F811
    rigs: list[Rig] = []
    widgets: list[Any] = []

    def build(**kwargs: Any) -> Rig:
        rig = Rig(**kwargs)
        rigs.append(rig)
        return rig

    build.widgets = widgets  # type: ignore[attr-defined]
    yield build
    from PySide6.QtWidgets import QApplication

    for widget in widgets:
        widget.close()
        widget.deleteLater()
    for rig in rigs:
        rig.loader.close()
    QApplication.processEvents()


@pytest.fixture
def rig(rig_factory) -> Rig:
    return rig_factory().ready()


def make_table(core, rig_factory, rig: Rig, tracks: list[Track], **kwargs: Any) -> Any:  # noqa: F811
    from neurowave.ui.components.track_table import TrackTable

    _, model = core
    table = TrackTable(model, guarded_direct, likes=rig.likes, **kwargs)
    table.set_tracks(tracks)
    rig_factory.widgets.append(table)
    return table


def make_bar(core, rig_factory, rig: Rig) -> Any:  # noqa: F811
    from neurowave.ui.components.player_bar import PlayerBar

    _, model = core
    bar = PlayerBar(model, guarded_direct, likes=rig.likes)
    rig_factory.widgets.append(bar)
    return bar


def make_favorites(core, rig_factory, rig: Rig) -> Any:  # noqa: F811
    from neurowave.ui.pages.favorites import FavoritesPage

    _, model = core
    page = FavoritesPage(model, guarded_direct, rig.catalog, rig.loader, likes=rig.likes)
    rig.pages.append(page)
    rig_factory.widgets.append(page.widget)
    return page


def menu_item(table: Any, row: int, *needles: str) -> Any:
    """Пункт меню строки, в тексте которого есть все ``needles``."""
    menu = table.build_menu(row)
    table._menus = [*getattr(table, "_menus", []), menu]
    for action in menu.actions():
        if action.text() and all(needle in action.text() for needle in needles):
            return action
    raise AssertionError(f"нет пункта {needles}: {[a.text() for a in menu.actions()]}")


def like_item(table: Any, row: int = 0) -> Any:
    menu = table.build_menu(row)
    table._menus = [*getattr(table, "_menus", []), menu]
    for action in menu.actions():
        if "избранн" in action.text().lower():
            return action
    raise AssertionError([a.text() for a in menu.actions()])


def titles(table: Any) -> list[str]:
    from neurowave.ui.components.track_table import COL_TITLE

    model = table.model()
    return [str(model.index(row, COL_TITLE).data()) for row in range(model.rowCount())]


def visible_strings(widget: Any) -> list[str]:
    """Все тексты, которые видит пользователь: подписи, кнопки, подсказки, ячейки, пункты меню."""
    from PySide6.QtWidgets import QAbstractButton, QLabel, QTableView

    found: list[str] = []
    for node in [widget, *widget.findChildren(QLabel), *widget.findChildren(QAbstractButton)]:
        if isinstance(node, QLabel | QAbstractButton):
            found.append(node.text())
        found.append(node.toolTip())
        found.append(node.accessibleName())
    for view in [widget, *widget.findChildren(QTableView)]:
        if isinstance(view, QTableView):
            model = view.model()
            for row in range(model.rowCount()):
                for column in range(model.columnCount()):
                    index = model.index(row, column)
                    found.append(str(index.data() or ""))
                    found.append(str(index.data(3) or ""))
    return [text for text in found if text]


def has_like_marker(texts: list[str]) -> bool:
    return any("♥" in text or "в избранном" in text.lower() for text in texts)


# --- шлюз -----------------------------------------------------------------
def test_gateway_like_unlike_use_track_id_and_require_library() -> None:
    adapter = FakeAdapter()
    calls: list[tuple[str, str]] = []
    adapter.like = lambda track_id: calls.append(("like", track_id)) or True  # type: ignore[method-assign]
    adapter.unlike = lambda track_id: calls.append(("unlike", track_id)) or False  # type: ignore[method-assign]
    gateway = CatalogGateway(adapter)
    track = make_track(7)
    assert gateway.like(track) is True
    assert gateway.unlike(track) is False
    assert calls == [("like", "7"), ("unlike", "7")]


def test_gateway_like_without_library_raises_capability_missing() -> None:
    class NoLibrary:
        pass

    gateway = CatalogGateway(NoLibrary())
    for call in (gateway.like, gateway.unlike):
        with pytest.raises(CapabilityMissing):
            call(make_track(1))


def test_gateway_like_other_provider_is_refused_without_adapter_call() -> None:
    from neurowave.providers.router import ProviderRouter

    adapter = FakeAdapter()
    calls: list[str] = []
    adapter.like = lambda track_id: calls.append(track_id) or True  # type: ignore[method-assign]
    router = ProviderRouter({"yandex": lambda: adapter}, default="yandex")
    gateway = CatalogGateway(adapter, router)
    with pytest.raises(CapabilityMissing):
        gateway.like(make_track(1, provider="local"))
    assert calls == []
    assert gateway.like(make_track(2, provider="yandex")) is True
    assert calls == ["2"]


def test_gateway_like_ability_has_no_io_and_reports_reason() -> None:
    from neurowave.providers.router import ProviderRouter

    adapter = FakeAdapter()
    router = ProviderRouter({"yandex": lambda: adapter}, default="yandex")
    ability = CatalogGateway(adapter, router).like_ability()
    assert ability.library is True and ability.provider == "yandex" and ability.reason == ""

    class NoLibrary:
        pass

    missing = CatalogGateway(NoLibrary()).like_ability()
    assert missing.library is False and missing.reason
    assert missing.provider is None


# --- контроллер: правила 2, 5 ---------------------------------------------
def test_not_ready_until_caps_loaded(rig_factory) -> None:
    rig = rig_factory()
    track = yt(1)
    ok, reason = rig.likes.can_like(track)
    assert (ok, reason) == (False, CHECKING_TEXT)
    rig.likes.toggle(track)
    assert rig.loader.requests == []  # toggle ничего не отправил
    rig.likes.start()
    assert rig.loader.requests == [("caps", 1)]
    rig.settle()
    assert rig.likes.can_like(track) == (True, "")


def test_caps_runs_in_loader_thread_only(rig_factory) -> None:
    from neurowave.ui.data.loader import Loader

    catalog = LikeCatalog()
    loader = Loader(max_workers=1)
    try:
        likes = LikeController(LikeBook(), catalog, loader, Confirm())
        likes.start()
        import time

        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not catalog.calls:
            time.sleep(0.005)
        assert catalog.calls and all(name.startswith("neurowave-ui-load") for _, name in catalog.calls)
    finally:
        loader.close()


def test_caps_failure_blocks_like_with_safe_message(rig_factory) -> None:
    catalog = LikeCatalog()
    catalog.errors["caps"] = ApiError(SECRET)
    rig = rig_factory(catalog=catalog).ready()
    ok, reason = rig.likes.can_like(yt(1))
    assert ok is False and reason and "SECRET" not in reason


def test_provider_without_library_is_disabled_with_reason(rig_factory) -> None:
    catalog = LikeCatalog()
    catalog.ability = LikeAbility(library=False, provider="local", reason="«Локальные файлы» не поддерживает избранное")
    rig = rig_factory(catalog=catalog).ready()
    ok, reason = rig.likes.can_like(yt(1, provider="local"))
    assert ok is False and reason == catalog.ability.reason


def test_track_of_other_provider_is_disabled_with_reason(rig, core, rig_factory) -> None:  # noqa: F811
    other = yt(1, provider="local")
    table = make_table(core, rig_factory, rig, [other])
    action = like_item(table)
    assert action.isEnabled() is False
    assert action.toolTip()
    action.trigger()
    rig.settle()
    assert rig.catalog.like_calls == []


def test_one_click_one_call_in_loader_thread_name(rig_factory) -> None:
    from neurowave.ui.data.loader import Loader

    catalog = LikeCatalog()
    loader = Loader(max_workers=1)
    try:
        book = LikeBook()
        likes = LikeController(book, catalog, loader, Confirm())
        track = yt(1)
        likes.start()
        import time

        for _ in range(200):
            for result in loader.drain():
                if likes.handles(result.key):
                    likes.apply(result)
            if likes.can_like(track)[0]:
                break
            time.sleep(0.005)
        likes.toggle(track)
        for _ in range(200):
            for result in loader.drain():
                if likes.handles(result.key):
                    likes.apply(result)
            if book.view(track).status is LikeStatus.LIKED:
                break
            time.sleep(0.005)
        assert catalog.ops == [("like", "yandex:1")]
        assert catalog.like_calls[0][2].startswith("neurowave-ui-load")
    finally:
        loader.close()


# --- гейты 1-2: меню таблицы ----------------------------------------------
def test_menu_like_heart_only_after_true(core, rig, rig_factory) -> None:  # noqa: F811
    table = make_table(core, rig_factory, rig, [yt(1)])
    assert titles(table) == ["Song 1"]
    action = like_item(table)
    assert action.text() == "В избранное" and action.isEnabled()
    action.trigger()
    assert rig.catalog.like_calls == []  # вызов — только в рабочем потоке загрузчика
    assert rig.loader.requests[-1][0] == "like:yandex:1"
    # Запрос отправлен, ответа нет: ♥ нет, пункт выключен, подсказка «Отправляем…».
    assert titles(table) == ["Song 1"]
    assert not has_like_marker(visible_strings(table))
    pending = like_item(table)
    assert pending.isEnabled() is False and pending.toolTip() == PENDING_TEXT
    rig.settle()
    assert rig.catalog.ops == [("like", "yandex:1")]
    assert titles(table) == ["♥ Song 1"]
    assert like_item(table).text() == "Убрать из избранного"


def test_double_click_during_pending_makes_one_call(core, rig, rig_factory) -> None:  # noqa: F811
    table = make_table(core, rig_factory, rig, [yt(1)])
    first = like_item(table)
    second = like_item(table)
    first.trigger()
    second.trigger()
    rig.likes.toggle(yt(1))
    rig.settle()
    assert rig.catalog.ops == [("like", "yandex:1")]
    assert [req for req in rig.loader.requests if req[0].startswith("like:")] == [("like:yandex:1", 1)]


def test_false_from_service_is_error_without_heart_and_retry_works(core, rig, rig_factory) -> None:  # noqa: F811
    rig.catalog.like_result = False
    table = make_table(core, rig_factory, rig, [yt(1)])
    like_item(table).trigger()
    rig.settle()
    assert titles(table) == ["Song 1"]
    assert not has_like_marker(visible_strings(table))
    view = rig.book.view(yt(1))
    assert view.status is LikeStatus.FAILED and view.message == LIKE_NOT_CONFIRMED
    retry = like_item(table)
    assert retry.text().startswith("Повторить") and retry.isEnabled()
    assert retry.toolTip() == LIKE_NOT_CONFIRMED
    rig.catalog.like_result = True
    retry.trigger()
    rig.settle()
    assert rig.catalog.ops == [("like", "yandex:1"), ("like", "yandex:1")]  # ровно по одному на клик
    assert titles(table) == ["♥ Song 1"]


def test_unlike_asks_dialog_refusal_makes_no_call(core, rig_factory) -> None:  # noqa: F811
    rig = rig_factory(confirm=Confirm(answer=False)).ready()
    liked = yt(1, liked=True)
    table = make_table(core, rig_factory, rig, [liked])
    assert titles(table) == ["♥ Song 1"]  # подтверждено сервисом (Track.liked=True)
    action = like_item(table)
    assert action.text() == "Убрать из избранного"
    action.trigger()
    assert [t.key for t in rig.confirm.asked] == ["yandex:1"]
    rig.settle()
    assert rig.catalog.like_calls == []
    assert [r for r in rig.loader.requests if r[0].startswith("like:")] == []
    assert rig.book.view(liked).status is LikeStatus.LIKED
    assert titles(table) == ["♥ Song 1"]


def test_unlike_after_confirmation_calls_once_and_clears_heart(core, rig, rig_factory) -> None:  # noqa: F811
    liked = yt(1, liked=True)
    table = make_table(core, rig_factory, rig, [liked])
    like_item(table).trigger()
    assert len(rig.confirm.asked) == 1
    assert titles(table) == ["♥ Song 1"]  # до ответа вид прежний
    assert like_item(table).isEnabled() is False
    rig.settle()
    assert rig.catalog.ops == [("unlike", "yandex:1")]
    assert titles(table) == ["Song 1"]
    assert like_item(table).text() == "В избранное"


def test_like_has_no_dialog(core, rig, rig_factory) -> None:  # noqa: F811
    table = make_table(core, rig_factory, rig, [yt(1)])
    like_item(table).trigger()
    rig.settle()
    assert rig.confirm.asked == []


def test_unlike_false_uses_cli_text_and_keeps_heart(core, rig, rig_factory) -> None:  # noqa: F811
    rig.catalog.like_result = False
    liked = yt(1, liked=True)
    table = make_table(core, rig_factory, rig, [liked])
    like_item(table).trigger()
    rig.settle()
    view = rig.book.view(liked)
    assert view.status is LikeStatus.FAILED and view.message == UNLIKE_NOT_CONFIRMED
    assert titles(table) == ["♥ Song 1"]  # подтверждённое значение не потеряно


def test_stale_answer_after_widget_closed_is_applied_to_book_only(core, rig, rig_factory) -> None:  # noqa: F811
    table = make_table(core, rig_factory, rig, [yt(1)])
    like_item(table).trigger()
    table.close()
    table.deleteLater()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    rig.settle()  # ответ приходит, когда виджета уже нет: без исключений
    assert rig.book.view(yt(1)).status is LikeStatus.LIKED


def test_stale_loader_generation_is_dropped(rig) -> None:
    track = yt(1)
    rig.likes.toggle(track)
    rig.likes.toggle(yt(1))  # игнор: уже pending
    rig.loader.cancel("like:yandex:1")  # страница/окно отказались от ответа
    rig.settle()
    assert rig.book.view(track).status is LikeStatus.PENDING  # устаревший ответ не применён


# --- ошибки (правило 4, гейт 4) -------------------------------------------
ERRORS = [
    (NetworkError(SECRET), "Нет сети"),
    (AuthError(SECRET), "Нужно войти"),
    (SubscriptionRequired(SECRET), "Нужна подписка"),
    (CapabilityMissing("Сервис не поддерживает лайки"), "Сервис не поддерживает лайки"),
    (ApiError("500 " + SECRET), "Не удалось поставить лайк"),
    (RuntimeError(SECRET), "Не удалось поставить лайк"),
]


@pytest.mark.parametrize(("error", "expected"), ERRORS)
def test_errors_map_to_safe_messages_and_secret_is_invisible(
    core, rig_factory, caplog: pytest.LogCaptureFixture, error: BaseException, expected: str  # noqa: F811
) -> None:
    caplog.set_level(logging.DEBUG)
    catalog = LikeCatalog()
    rig = rig_factory(catalog=catalog).ready()
    catalog.errors["like"] = error
    table = make_table(core, rig_factory, rig, [yt(1)])
    bar = make_bar(core, rig_factory, rig)
    bar.update_state(UiState(track=yt(1)))
    like_item(table).trigger()
    rig.settle()
    view = rig.book.view(yt(1))
    assert view.status is LikeStatus.FAILED
    assert expected in view.message
    assert titles(table) == ["Song 1"]
    assert bar.like_button.text() == "♡"
    strings = [*visible_strings(table), *visible_strings(bar), view.message, rig.likes.last_error]
    assert not any("SECRET" in text for text in strings)
    assert "SECRET" not in caplog.text
    assert "SECRET" not in "".join(a.toolTip() for a in table.build_menu(0).actions())


# --- плеер-бар ------------------------------------------------------------
def test_player_bar_heart_changes_only_after_confirmation(core, rig, rig_factory) -> None:  # noqa: F811
    bar = make_bar(core, rig_factory, rig)
    assert bar.like_button.objectName() == "IconButton"
    bar.update_state(UiState())  # трека нет
    assert bar.like_button.isEnabled() is False
    track = yt(1)
    bar.update_state(UiState(track=track))
    assert bar.like_button.text() == "♡" and bar.like_button.isEnabled()
    assert bar.like_button.accessibleName() == "В избранное"
    bar.like_button.click()
    assert bar.like_button.text() == "♡"  # ответа нет
    assert bar.like_button.isEnabled() is False
    assert bar.like_button.toolTip() == PENDING_TEXT
    bar.like_button.click()  # двойной клик во время pending
    assert not has_like_marker(visible_strings(bar))
    rig.settle()
    assert rig.catalog.ops == [("like", "yandex:1")]
    assert bar.like_button.text() == "♥"
    assert bar.like_button.accessibleName() == "Убрать из избранного"
    assert bar.like_button.isEnabled()


def test_player_bar_failed_shows_error_tooltip_and_no_heart(core, rig, rig_factory) -> None:  # noqa: F811
    rig.catalog.like_result = False
    bar = make_bar(core, rig_factory, rig)
    bar.update_state(UiState(track=yt(1)))
    bar.like_button.click()
    rig.settle()
    assert bar.like_button.text() == "♡"
    assert LIKE_NOT_CONFIRMED in bar.like_button.toolTip()
    assert bar.like_button.isEnabled()  # можно повторить
    rig.catalog.like_result = True
    bar.like_button.click()
    rig.settle()
    assert bar.like_button.text() == "♥"
    assert rig.catalog.ops == [("like", "yandex:1")] * 2


def test_player_bar_unlike_needs_dialog(core, rig_factory) -> None:  # noqa: F811
    rig = rig_factory(confirm=Confirm(answer=False)).ready()
    bar = make_bar(core, rig_factory, rig)
    bar.update_state(UiState(track=yt(1, liked=True)))
    assert bar.like_button.text() == "♥"
    bar.like_button.click()
    rig.settle()
    assert rig.catalog.like_calls == []
    assert len(rig.confirm.asked) == 1
    rig.confirm.answer = True
    bar.like_button.click()
    rig.settle()
    assert rig.catalog.ops == [("unlike", "yandex:1")]
    assert bar.like_button.text() == "♡"


def test_player_bar_disabled_before_caps_and_for_other_provider(core, rig_factory) -> None:  # noqa: F811
    rig = rig_factory()  # caps ещё не загружены
    bar = make_bar(core, rig_factory, rig)
    bar.update_state(UiState(track=yt(1)))
    assert bar.like_button.isEnabled() is False
    assert bar.like_button.toolTip() == CHECKING_TEXT
    rig.ready()
    assert bar.like_button.isEnabled() is True  # подписка на изменения перерисовала кнопку
    bar.update_state(UiState(track=yt(2, provider="local")))
    assert bar.like_button.isEnabled() is False
    assert bar.like_button.toolTip()


def test_player_bar_follows_track_change(core, rig, rig_factory) -> None:  # noqa: F811
    bar = make_bar(core, rig_factory, rig)
    bar.update_state(UiState(track=yt(1, liked=True)))
    assert bar.like_button.text() == "♥"
    bar.update_state(UiState(track=yt(2)))
    assert bar.like_button.text() == "♡"


# --- «Избранное» ----------------------------------------------------------
def favorites_rig(rig_factory, core, tracks: list[Track]) -> tuple[Rig, Any]:  # noqa: F811
    rig = rig_factory().ready()
    rig.catalog.values["liked"] = tracks
    page = make_favorites(core, rig_factory, rig)
    return rig, page


def test_favorites_is_ready_section() -> None:
    from neurowave.ui.navigation import section

    assert section("favorites").ready is True


def test_favorites_loads_in_loader_and_marks_confirmed(core, rig_factory) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [yt(1), yt(2)])
    assert page.area.status is PageStatus.LOADING
    page.on_show()
    assert page.area.status is PageStatus.LOADING
    assert rig.catalog.calls == [("caps", rig.catalog.calls[0][1])]  # шлюз ещё не вызывался со страницы
    rig.settle()
    assert page.area.status is PageStatus.READY
    assert titles(page.table) == ["♥ Song 1", "♥ Song 2"]
    status = [page.table.model().index(r, 6).data() for r in range(2)]
    assert status == ["подтверждено", "подтверждено"]


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ApiError(SECRET), PageStatus.ERROR),
        (NetworkError(SECRET), PageStatus.OFFLINE),
        (AuthError(SECRET), PageStatus.AUTH_REQUIRED),
        (SubscriptionRequired(SECRET), PageStatus.UNSUPPORTED),
        (CapabilityMissing("Нет медиатеки"), PageStatus.UNSUPPORTED),
    ],
)
def test_favorites_error_states_hide_secret(core, rig_factory, error: BaseException, status: PageStatus) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [])
    rig.catalog.errors["liked"] = error
    page.on_show()
    rig.settle()
    assert page.area.status is status
    assert not any("SECRET" in text for text in visible_strings(page.widget))


def test_favorites_loading_empty_ready_states(core, rig_factory) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [])
    page.on_show()
    assert page.area.status is PageStatus.LOADING
    rig.settle()
    assert page.area.status is PageStatus.EMPTY
    rig.catalog.values["liked"] = [yt(1)]
    page.reload()
    rig.settle()
    assert page.area.status is PageStatus.READY


def test_favorites_without_catalog_is_unsupported(core, qapp) -> None:  # noqa: F811
    from neurowave.ui.pages.favorites import FavoritesPage

    _, model = core
    page = FavoritesPage(model, guarded_direct)
    try:
        assert page.area.status is PageStatus.UNSUPPORTED
        assert page.remove_button.isEnabled() is False
    finally:
        page.widget.close()
        page.widget.deleteLater()


def test_favorites_remove_row_stays_gray_with_removed_status(core, rig_factory) -> None:  # noqa: F811
    from PySide6.QtCore import Qt

    rig, page = favorites_rig(rig_factory, core, [yt(1), yt(2)])
    page.on_show()
    rig.settle()
    assert page.remove_button.isEnabled() is False  # строка не выбрана
    page.table.selectRow(0)
    assert page.remove_button.isEnabled() is True
    page.remove_button.click()
    assert len(rig.confirm.asked) == 1
    status = page.table.model().index(0, 6)
    assert status.data() == "отправляем…"
    assert titles(page.table)[0] == "♥ Song 1"  # прежний вид до ответа
    assert page.remove_button.isEnabled() is False
    rig.settle()
    assert rig.catalog.ops == [("unlike", "yandex:1")]
    assert page.table.model().index(0, 6).data() == "убран"
    assert titles(page.table) == ["Song 1", "♥ Song 2"]  # строки не прыгают
    brush = page.table.model().index(0, 0).data(Qt.ItemDataRole.ForegroundRole)
    assert brush is not None
    assert page.table.source_count() == 2
    # Список не перезагружается из-под курсора, но помечен устаревшим.
    assert [r for r in rig.loader.requests if r[0] == "favorites"] == [("favorites", 1)]
    assert rig.likes.is_stale("favorites") and rig.likes.is_stale("library")


def test_favorites_refused_dialog_does_nothing(core, rig_factory) -> None:  # noqa: F811
    rig = rig_factory(confirm=Confirm(answer=False)).ready()
    rig.catalog.values["liked"] = [yt(1)]
    page = make_favorites(core, rig_factory, rig)
    page.on_show()
    rig.settle()
    page.table.selectRow(0)
    page.remove_button.click()
    rig.settle()
    assert rig.catalog.like_calls == []
    assert page.table.model().index(0, 6).data() == "подтверждено"


def test_favorites_failure_shows_status_message_and_retry(core, rig_factory) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [yt(1)])
    page.on_show()
    rig.settle()
    page.table.selectRow(0)
    rig.catalog.errors["unlike"] = NetworkError(SECRET)
    assert page.retry_button.isEnabled() is False
    page.remove_button.click()
    rig.settle()
    assert page.table.model().index(0, 6).data() == "ошибка"
    assert titles(page.table) == ["♥ Song 1"]
    assert "Нет сети" in page.note.text()
    assert page.retry_button.isEnabled() is True
    assert not any("SECRET" in text for text in visible_strings(page.widget))
    del rig.catalog.errors["unlike"]
    page.retry_button.click()
    rig.settle()
    assert rig.catalog.ops == [("unlike", "yandex:1")] * 2
    assert page.table.model().index(0, 6).data() == "убран"
    assert page.retry_button.isEnabled() is False
    assert page.note.text() == ""


def test_favorites_stale_reload_on_next_show(core, rig_factory) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [yt(1)])
    page.on_show()
    rig.settle()
    page.on_show()  # ничего не менялось: повторной загрузки нет
    assert [r for r in rig.loader.requests if r[0] == "favorites"] == [("favorites", 1)]
    page.table.selectRow(0)
    page.remove_button.click()
    rig.settle()
    rig.catalog.values["liked"] = []
    page.on_show()
    assert [r for r in rig.loader.requests if r[0] == "favorites"] == [("favorites", 1), ("favorites", 2)]
    rig.settle()
    assert page.area.status is PageStatus.EMPTY
    assert not rig.likes.is_stale("favorites")


def test_library_reloads_on_show_after_confirmed_like(core, rig_factory) -> None:  # noqa: F811
    from neurowave.ui.pages.library import LibraryPage

    rig = rig_factory().ready()
    rig.catalog.values["liked"] = [yt(1)]
    _, model = core
    page = LibraryPage(model, guarded_direct, rig.catalog, rig.loader, likes=rig.likes)
    rig.pages.append(page)
    rig_factory.widgets.append(page.widget)
    page.on_show()
    rig.settle()
    page.on_show()
    assert [r for r in rig.loader.requests if r[0] == "liked"] == [("liked", 1)]
    like_item(page.table).trigger()  # убрать (с диалогом)
    rig.settle()
    page.on_show()
    assert [r for r in rig.loader.requests if r[0] == "liked"] == [("liked", 1), ("liked", 2)]
    # Неподтверждённая операция страницу устаревшей не делает.
    rig.settle()
    rig.catalog.like_result = False
    like_item(page.table).trigger()
    rig.settle()
    page.on_show()
    assert [r for r in rig.loader.requests if r[0] == "liked"] == [("liked", 1), ("liked", 2)]


def test_favorites_refresh_button_reloads(core, rig_factory) -> None:  # noqa: F811
    rig, page = favorites_rig(rig_factory, core, [yt(1)])
    page.on_show()
    rig.settle()
    page.refresh_button.click()
    assert page.area.status is PageStatus.LOADING
    rig.settle()
    assert page.area.status is PageStatus.READY


# --- окно целиком ---------------------------------------------------------
@pytest.fixture
def make_win(core):  # noqa: F811
    from neurowave.ui.app import _build_window

    _, model = core
    windows: list[Any] = []
    loaders: list[ManualLoader] = []

    def build(catalog: Any, confirm: Confirm | None = None) -> Any:
        loader = ManualLoader()
        loaders.append(loader)
        window = _build_window(model, catalog=catalog, loader=loader, confirm_unlike=confirm or Confirm())
        windows.append(window)
        return window

    yield build
    for window in windows:
        window.close()
    for loader in loaders:
        loader.close()


def test_window_wires_controller_and_drains_like_results(make_win) -> None:
    catalog = LikeCatalog()
    catalog.values["liked"] = [yt(1)]
    window = make_win(catalog)
    likes = window._likes
    assert isinstance(likes, LikeController)
    loader = window._loader
    loader.flush()
    window._drain_pages()
    assert likes.can_like(yt(5)) == (True, "")
    window._nav_buttons["favorites"].click()
    page = window._music_pages["favorites"]
    loader.flush()
    window._drain_pages()
    assert page.area.status is PageStatus.READY
    page.table.selectRow(0)
    page.remove_button.click()
    loader.flush()
    window._drain_pages()
    assert catalog.ops == [("unlike", "yandex:1")]
    assert page.table.model().index(0, 6).data() == "убран"
    assert has_like_marker([window._player_bar.like_button.text()]) is False


def test_window_default_confirm_is_injectable_and_refusal_blocks(make_win) -> None:
    catalog = LikeCatalog()
    catalog.values["liked"] = [yt(1)]
    confirm = Confirm(answer=False)
    window = make_win(catalog, confirm)
    window._loader.flush()
    window._drain_pages()
    window._nav_buttons["favorites"].click()
    window._loader.flush()
    window._drain_pages()
    page = window._music_pages["favorites"]
    page.table.selectRow(0)
    page.remove_button.click()
    window._loader.flush()
    window._drain_pages()
    assert catalog.like_calls == []
    assert confirm.asked


def test_window_error_text_is_status_line_and_secret_free(make_win) -> None:
    catalog = LikeCatalog()
    catalog.errors["like"] = ApiError(SECRET)
    window = make_win(catalog)
    window._loader.flush()
    window._drain_pages()
    window._nav_buttons["library"].click()
    catalog.values["liked"] = []
    window._loader.flush()
    window._drain_pages()
    window._likes.toggle(yt(1))
    window._loader.flush()
    window._drain_pages()
    assert window._likes.last_error
    assert not any("SECRET" in text for text in texts_of(window))
    assert not any("SECRET" in text for text in visible_strings(window))


def test_window_without_catalog_disables_likes(make_win) -> None:
    window = make_win(None)
    ok, reason = window._likes.can_like(yt(1))
    assert ok is False and reason
    window._player_bar.update_state(UiState(track=yt(1)))
    assert window._player_bar.like_button.isEnabled() is False


# --- архитектура (гейт 5) -------------------------------------------------
def test_like_files_do_not_call_catalog_or_player_in_gui_thread() -> None:
    files = [
        *sorted((UI / "pages").glob("*.py")),
        *sorted((UI / "components").glob("*.py")),
        UI / "data" / "like_controller.py",
        UI / "data" / "likes.py",
    ]
    assert (UI / "pages" / "favorites.py") in files
    for path in files:
        assert _catalog_access_outside_loader(path) == [], f"{path.name}: обращение вне loader.request"


def test_like_calls_are_only_inside_loader_lambdas() -> None:
    source = (UI / "data" / "like_controller.py").read_text(encoding="utf-8")
    assert "catalog.like(" in source and "catalog.unlike(" in source
    import ast

    tree = ast.parse(source)
    inside: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "request":
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                if isinstance(arg, ast.Lambda):
                    inside.update(id(n) for n in ast.walk(arg))
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("like", "unlike", "like_ability"):
            value = node.value
            if isinstance(value, ast.Attribute | ast.Name) and "catalog" in ast.unparse(value):
                assert id(node) in inside, f"строка {node.lineno}: вызов шлюза вне лямбды"


def test_data_layer_has_no_qt_imports() -> None:
    for name in ("like_controller.py", "likes.py", "catalog.py"):
        text = (UI / "data" / name).read_text(encoding="utf-8")
        assert "PySide6" not in text, name


def test_cli_snapshot_untouched_and_ci_runs_new_tests() -> None:
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    # Qt-джоба гоняет полный набор, а не ручной список файлов: список отставал
    # от новых оконных тестов, и часть из них в CI просто не запускалась.
    assert "Qt window (offscreen, full suite)" in workflow
    assert 'python -m pytest -q -m "not stress"' in workflow
