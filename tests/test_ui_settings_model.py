"""Модель страницы настроек: проверка изменений, обезличивание диагностики. Без Qt."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from neurowave.cli_commands.doctor import DoctorCheck
from neurowave.config import Settings
from neurowave.ui.data.settings_model import (
    label,
    EDITABLE,
    DiagRow,
    diagnostic_report,
    doctor_rows,
    sanitize,
    validate_change,
)

HOME = "/home/ivan"
MODULE_PATH = Path(__file__).resolve().parents[1] / "src/neurowave/ui/data/settings_model.py"


# --- validate_change -------------------------------------------------------


def _settings() -> Settings:
    return Settings()


def test_editable_set_is_exact() -> None:
    assert EDITABLE == {
        "reduced_motion",
        "autoplay_wave_feedback",
        "local_music_dir",
        "cache_quota_gb",
        "cache_ttl_days",
        "pause_on_output_loss",
    }


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("reduced_motion", True),
        ("reduced_motion", False),
        ("reduced_motion", "false"),
        ("reduced_motion", 1),
        ("autoplay_wave_feedback", False),
        ("local_music_dir", ""),
        ("local_music_dir", "  /music  "),
        ("cache_quota_gb", 0),
        ("cache_quota_gb", 2.5),
        ("cache_ttl_days", 0),
        ("cache_ttl_days", 30),
        ("cache_ttl_days", "7"),
    ],
)
def test_valid_changes_accepted(key: str, value: object) -> None:
    ok, message = validate_change(_settings(), key, value)
    assert ok is True
    assert message == ""


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("reduced_motion", "maybe"),
        ("reduced_motion", 5),
        ("autoplay_wave_feedback", "нет-такого"),
        ("local_music_dir", 42),
        ("cache_quota_gb", "много"),
        ("cache_quota_gb", "3"),
        ("cache_quota_gb", True),
        ("cache_quota_gb", float("inf")),
        ("cache_quota_gb", float("nan")),
        ("cache_quota_gb", None),
        ("cache_ttl_days", "неделя"),
        ("cache_ttl_days", True),
        ("cache_ttl_days", float("nan")),
        ("cache_ttl_days", [1]),
    ],
)
def test_invalid_values_rejected_with_russian_message(key: str, value: object) -> None:
    ok, message = validate_change(_settings(), key, value)
    assert ok is False
    assert message
    assert label(key) in message
    assert key not in message  # внутренний ключ пользователю не показываем
    # Без трассировки: сообщение — одна строка текста, не traceback.
    assert "Traceback" not in message
    assert "\n" not in message


@pytest.mark.parametrize("key", ["cache_quota_gb", "cache_ttl_days"])
def test_negative_range_rejected(key: str) -> None:
    value: object = -1 if key == "cache_ttl_days" else -0.5
    ok, message = validate_change(_settings(), key, value)
    assert ok is False
    assert key not in message


def test_unknown_key_rejected() -> None:
    ok, message = validate_change(_settings(), "no_such_setting", 1)
    assert ok is False
    assert "no_such_setting" not in message


@pytest.mark.parametrize("key", ["volume", "provider", "audio_backend", "boost_verified", "ai_enabled"])
def test_known_but_not_editable_key_rejected(key: str) -> None:
    ok, message = validate_change(_settings(), key, 1)
    assert ok is False
    assert key not in message


def test_validate_does_not_mutate_settings() -> None:
    settings = _settings()
    before = settings.to_dict()
    validate_change(settings, "cache_quota_gb", 10)
    validate_change(settings, "cache_quota_gb", "плохо")
    assert settings.to_dict() == before


# --- sanitize --------------------------------------------------------------


def test_home_replaced_in_place() -> None:
    assert sanitize(f"{HOME}/.config/neurowave", HOME) == "~/.config/neurowave"


def test_home_replaced_every_occurrence() -> None:
    text = f"{HOME}/a и {HOME}/b, кеш: {HOME}"
    assert sanitize(text, HOME) == "~/a и ~/b, кеш: ~"


def test_home_not_replaced_inside_longer_name() -> None:
    # /home/ivanov — другой пользователь, его путь не должен превратиться в «~ov».
    assert sanitize("/home/ivanov/x", HOME) == "/home/ivanov/x"


def test_home_none_uses_current_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", HOME)
    assert sanitize(f"{HOME}/cfg") == "~/cfg"


def test_long_token_like_string_masked() -> None:
    token = "AQAAAAAB3k9xQp2RtLmN8vWzYc4HdEfG"
    assert sanitize(f"ключ {token} в файле", HOME) == "ключ ••• в файле"


def test_key_value_secrets_masked() -> None:
    assert "abc" not in sanitize("token=abc", HOME)
    assert sanitize("token=abc", HOME) == "token=•••"
    assert sanitize("access_token=xyz987", HOME) == "access_token=•••"
    assert sanitize("password: hunter2", HOME) == "password: •••"


def test_authorization_header_masked() -> None:
    result = sanitize("Authorization: Bearer x", HOME)
    assert "x" not in result.split()
    assert result == "Authorization: •••"


def test_oauth_masked() -> None:
    result = sanitize("OAuth y", HOME)
    assert result == "OAuth •••"


def test_plain_russian_text_untouched() -> None:
    text = "Проверка завершена: всё в порядке, ошибок нет."
    assert sanitize(text, HOME) == text


@pytest.mark.parametrize(
    "text",
    ["mpv", "Python 3.12.1", "~/.config/neurowave", "Сворачивать в трей", "ok"],
)
def test_short_words_and_paths_untouched(text: str) -> None:
    assert sanitize(text, HOME) == text


def test_path_segment_inside_path_not_masked() -> None:
    path = "~/.local/share/neurowave/very_long_directory_name_for_cache_data/index.db"
    assert sanitize(path, HOME) == path


def test_sanitize_is_idempotent() -> None:
    once = sanitize(f"{HOME}/x token=abc OAuth y AQAAAAAB3k9xQp2RtLmN8vWzYc4HdEfG", HOME)
    assert sanitize(once, HOME) == once


# --- doctor_rows -----------------------------------------------------------


def test_doctor_rows_from_checks_and_home_masked() -> None:
    checks = [
        DoctorCheck("Python ≥ 3.10", True, "3.12.1"),
        DoctorCheck("mpv", False, f"{HOME}/bin/mpv"),
        DoctorCheck("конфиг", True, f"{HOME}/.config/neurowave/config.json"),
    ]
    rows = doctor_rows(checks, home=HOME)
    assert rows == [
        DiagRow("Python ≥ 3.10", True, "3.12.1"),
        DiagRow("mpv", False, "~/bin/mpv"),
        DiagRow("конфиг", True, "~/.config/neurowave/config.json"),
    ]


def test_doctor_rows_masks_token_in_detail() -> None:
    rows = doctor_rows([DoctorCheck("токен", False, "token=supersecret")], home=HOME)
    assert rows[0].detail == "token=•••"
    assert "supersecret" not in rows[0].detail


def test_doctor_rows_accepts_any_objects_with_attributes() -> None:
    class Fake:
        name = "keyring"
        ok = True
        detail = "отключён"

    rows = doctor_rows([Fake()], home=HOME)
    assert rows == [DiagRow("keyring", True, "отключён")]


def test_doctor_rows_empty() -> None:
    assert doctor_rows([], home=HOME) == []


def test_diag_row_is_frozen() -> None:
    row = DiagRow("a", True, "b")
    with pytest.raises(AttributeError):
        row.ok = False  # type: ignore[misc]


# --- diagnostic_report -----------------------------------------------------


def test_report_format() -> None:
    rows = [
        DiagRow("Python ≥ 3.10", True, "3.12.1"),
        DiagRow("mpv", False, "sudo apt install mpv"),
    ]
    report = diagnostic_report(rows, "0.9.0")
    assert report.splitlines() == [
        "NeuroWave 0.9.0",
        "[OK] Python ≥ 3.10 — 3.12.1",
        "[!!] mpv — sudo apt install mpv",
    ]


def test_report_without_rows_has_only_header() -> None:
    assert diagnostic_report([], "1.0") == "NeuroWave 1.0"


def test_report_does_not_leak_home_secret_or_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", HOME)
    rows = [
        DiagRow("файлы", True, f"{HOME}/.local/share/neurowave"),
        DiagRow("токен", False, "Authorization: Bearer topsecretvalue"),
        DiagRow("длинный", True, "AQAAAAAB3k9xQp2RtLmN8vWzYc4HdEfG"),
    ]
    report = diagnostic_report(rows, "1.0")
    assert HOME not in report
    assert "ivan" not in report
    assert "topsecretvalue" not in report
    assert "AQAAAAAB3k9xQp2RtLmN8vWzYc4HdEfG" not in report
    assert "~/.local/share/neurowave" in report


def test_report_masks_even_unsanitized_row_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", HOME)
    report = diagnostic_report([DiagRow("путь", True, f"{HOME}/cfg")], "1.0")
    assert f"{HOME}" not in report
    assert "~/cfg" in report


# --- модуль без Qt и IO ----------------------------------------------------

FORBIDDEN_IMPORT_ROOTS = {
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "shutil",
    "socket",
    "subprocess",
    "urllib",
    "http",
    "requests",
    "keyring",
    "neurowave.cli_commands",
    "neurowave.cli",
}
FORBIDDEN_CALLS = {"open"}


def _module_tree() -> ast.Module:
    return ast.parse(MODULE_PATH.read_text(encoding="utf-8"), filename=str(MODULE_PATH))


def test_module_imports_no_qt_or_io() -> None:
    tree = _module_tree()
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # Относительный импорт: neurowave.ui.data.* разрешён, cli_commands — нет.
                imported.add("neurowave." + (node.module or "") if node.level >= 2 else node.module or "")
            else:
                imported.add(node.module or "")
    for name in imported:
        root = name
        for forbidden in FORBIDDEN_IMPORT_ROOTS:
            assert not (root == forbidden or root.startswith(forbidden + ".")), name


def test_module_makes_no_io_calls() -> None:
    tree = _module_tree()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in FORBIDDEN_CALLS, node.func.id


def test_module_has_russian_docstring() -> None:
    doc = ast.get_docstring(_module_tree())
    assert doc
    assert any("а" <= ch.lower() <= "я" for ch in doc)


@pytest.mark.parametrize(
    ("key", "value", "word"),
    [("cache_quota_gb", 1025, "гигабайт"), ("cache_quota_gb", 1e300, "гигабайт"), ("cache_ttl_days", 3651, "дней")],
)
def test_above_upper_bound_rejected_not_clamped(key: str, value: object, word: str) -> None:
    ok, message = validate_change(_settings(), key, value)
    assert ok is False
    assert word in message
    assert label(key) in message
    assert key not in message
