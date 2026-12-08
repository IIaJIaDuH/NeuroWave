"""Чистая модель лайков (UI-02c, часть A1): переходы статусов без Qt и потоков."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from neurowave.domain import Track
from neurowave.ui.data.likes import (
    LIKE_NOT_CONFIRMED,
    UNLIKE_NOT_CONFIRMED,
    LikeBook,
    LikeStatus,
)

ROOT = Path(__file__).resolve().parent.parent
LIKES_SRC = ROOT / "src" / "neurowave" / "ui" / "data" / "likes.py"
CLI_CATALOG_SRC = ROOT / "src" / "neurowave" / "cli_commands" / "catalog.py"


def _track(tid: str = "1", *, liked: bool = False, provider: str | None = "yandex") -> Track:
    return Track(id=tid, title=f"Трек {tid}", provider=provider, liked=liked)


def test_status_values_match_plan() -> None:
    assert {s.value for s in LikeStatus} == {"unknown", "liked", "not_liked", "pending", "failed"}


def test_unknown_track_has_no_confirmed_value() -> None:
    book = LikeBook()
    view = book.view(_track())
    assert view.status is LikeStatus.UNKNOWN
    assert view.liked is None
    assert view.pending is None
    assert view.message == ""
    assert view.retry is None


def test_seed_true_marks_liked() -> None:
    book = LikeBook()
    track = _track(liked=True)
    book.seed([track])
    view = book.view(track)
    assert view.status is LikeStatus.LIKED
    assert view.liked is True


def test_seed_false_keeps_unknown() -> None:
    """``Track.liked=False`` — значение по умолчанию, а не ответ сервиса."""
    book = LikeBook()
    track = _track(liked=False)
    book.seed([track])
    view = book.view(track)
    assert view.status is LikeStatus.UNKNOWN
    assert view.liked is None


def test_seed_false_does_not_overwrite_known_liked() -> None:
    book = LikeBook()
    liked = _track(liked=True)
    book.seed([liked])
    book.seed([_track(liked=False)])
    assert book.view(liked).status is LikeStatus.LIKED


def test_seed_liked_list_marks_listed_tracks_liked() -> None:
    book = LikeBook()
    a, b = _track("a"), _track("b")
    book.seed_liked_list([a])
    assert book.view(a).status is LikeStatus.LIKED
    assert book.view(b).status is LikeStatus.UNKNOWN


def test_seed_does_not_override_pending() -> None:
    book = LikeBook()
    track = _track(liked=False)
    assert book.begin(track, "like") is True
    book.seed([track])
    view = book.view(track)
    assert view.status is LikeStatus.PENDING
    assert view.pending == "like"

    book.seed([_track(liked=True)])
    assert book.view(track).status is LikeStatus.PENDING
    book.seed_liked_list([track])
    assert book.view(track).status is LikeStatus.PENDING


def test_seed_does_not_override_failed() -> None:
    book = LikeBook()
    track = _track(liked=False)
    book.begin(track, "like")
    book.confirm(track.key, "like", False)
    book.seed([_track(liked=True)])
    book.seed_liked_list([track])
    view = book.view(track)
    assert view.status is LikeStatus.FAILED
    assert view.message == LIKE_NOT_CONFIRMED


def test_begin_makes_pending_not_liked() -> None:
    book = LikeBook()
    track = _track()
    assert book.begin(track, "like") is True
    view = book.view(track)
    assert view.status is LikeStatus.PENDING
    assert view.status is not LikeStatus.LIKED
    assert view.pending == "like"
    assert view.liked is None


def test_begin_while_pending_returns_false_and_changes_nothing() -> None:
    book = LikeBook()
    track = _track()
    assert book.begin(track, "like") is True
    before = book.version
    assert book.begin(track, "like") is False
    assert book.begin(track, "unlike") is False
    assert book.view(track).pending == "like"
    assert book.version == before


def test_begin_rejects_unknown_op() -> None:
    book = LikeBook()
    with pytest.raises(ValueError):
        book.begin(_track(), "toggle")


def test_begin_allowed_again_after_failure() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.fail(track.key, "like", "Нет сети.")
    assert book.begin(track, "like") is True
    view = book.view(track)
    assert view.status is LikeStatus.PENDING
    assert view.message == ""
    assert view.retry is None


def test_confirm_true_like_gives_liked() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.confirm(track.key, "like", True)
    view = book.view(track)
    assert view.status is LikeStatus.LIKED
    assert view.liked is True
    assert view.pending is None


def test_confirm_true_unlike_gives_not_liked() -> None:
    book = LikeBook()
    track = _track()
    book.seed([_track(liked=True)])
    book.begin(track, "unlike")
    book.confirm(track.key, "unlike", True)
    view = book.view(track)
    assert view.status is LikeStatus.NOT_LIKED
    assert view.liked is False
    assert view.pending is None


def test_confirm_false_like_fails_with_cli_text() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.confirm(track.key, "like", False)
    view = book.view(track)
    assert view.status is LikeStatus.FAILED
    assert view.message == "Сервис не подтвердил лайк."
    assert view.liked is None
    assert view.retry == "like"


def test_confirm_false_unlike_keeps_previous_value() -> None:
    book = LikeBook()
    track = _track()
    book.seed([_track(liked=True)])
    book.begin(track, "unlike")
    book.confirm(track.key, "unlike", False)
    view = book.view(track)
    assert view.status is LikeStatus.FAILED
    assert view.liked is True
    assert view.message == "Сервис не подтвердил удаление лайка."
    assert view.retry == "unlike"


def test_fail_sets_failed_keeps_previous_value_and_retry_op() -> None:
    book = LikeBook()
    track = _track()
    book.seed([_track(liked=True)])
    book.begin(track, "unlike")
    book.confirm(track.key, "unlike", True)  # подтверждённое «не нравится»
    book.begin(track, "like")
    book.fail(track.key, "like", "Нет сети.")
    view = book.view(track)
    assert view.status is LikeStatus.FAILED
    assert view.message == "Нет сети."
    assert view.liked is False
    assert view.pending is None
    assert view.retry == "like"


def test_stale_confirm_without_pending_is_ignored() -> None:
    book = LikeBook()
    track = _track()
    before = book.version
    book.confirm(track.key, "like", True)
    assert book.view(track).status is LikeStatus.UNKNOWN
    assert book.version == before


def test_stale_confirm_with_other_op_is_ignored() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.confirm(track.key, "unlike", True)
    view = book.view(track)
    assert view.status is LikeStatus.PENDING
    assert view.pending == "like"


def test_late_second_confirm_is_ignored() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.confirm(track.key, "like", True)
    book.confirm(track.key, "like", False)
    assert book.view(track).status is LikeStatus.LIKED


def test_stale_fail_is_ignored() -> None:
    book = LikeBook()
    track = _track()
    book.fail(track.key, "like", "Нет сети.")
    assert book.view(track).status is LikeStatus.UNKNOWN
    book.begin(track, "like")
    book.fail(track.key, "unlike", "Нет сети.")
    assert book.view(track).status is LikeStatus.PENDING


def test_retry_after_failed_like_can_succeed() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    book.confirm(track.key, "like", False)
    assert book.begin(track, "like") is True
    book.confirm(track.key, "like", True)
    assert book.view(track).status is LikeStatus.LIKED


def test_keys_are_qualified_by_provider() -> None:
    book = LikeBook()
    yandex = _track("1", provider="yandex")
    local = _track("1", provider="local")
    book.begin(yandex, "like")
    book.confirm(yandex.key, "like", True)
    assert book.view(yandex).status is LikeStatus.LIKED
    assert book.view(local).status is LikeStatus.UNKNOWN


def test_version_grows_on_every_real_change() -> None:
    book = LikeBook()
    track = _track()
    v0 = book.version
    book.seed([_track(liked=True)])
    v1 = book.version
    assert v1 > v0
    book.begin(track, "like")
    v2 = book.version
    assert v2 > v1
    book.confirm(track.key, "like", True)
    v3 = book.version
    assert v3 > v2


def test_version_does_not_grow_on_noop_seed() -> None:
    book = LikeBook()
    book.seed([_track(liked=True)])
    before = book.version
    book.seed([_track(liked=True)])
    assert book.version == before


def test_version_grows_on_fail() -> None:
    book = LikeBook()
    track = _track()
    book.begin(track, "like")
    before = book.version
    book.fail(track.key, "like", "Нет сети.")
    assert book.version > before


def test_error_texts_appear_in_cli_source() -> None:
    source = CLI_CATALOG_SRC.read_text(encoding="utf-8")
    assert LIKE_NOT_CONFIRMED == "Сервис не подтвердил лайк."
    assert UNLIKE_NOT_CONFIRMED == "Сервис не подтвердил удаление лайка."
    assert LIKE_NOT_CONFIRMED in source
    assert UNLIKE_NOT_CONFIRMED in source


def test_module_imports_no_qt_threads_or_io() -> None:
    tree = ast.parse(LIKES_SRC.read_text(encoding="utf-8"))
    forbidden = {
        "PySide6", "PyQt5", "PyQt6", "threading", "socket", "subprocess",
        "os", "pathlib", "requests", "httpx", "urllib", "shutil", "asyncio",
    }
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imported.add(node.module.split(".")[0])
    assert not (imported & forbidden), imported & forbidden
