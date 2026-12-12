"""WO-08b: `--verbose` и отчёт для баг-репорта (`doctor --report`).

Отчёт — архив со снимком состояния и копией журнала. Его прикладывают к
баг-репорту, поэтому всё личное из него убирается: токены и подписанные ссылки,
логин, домашние пути, адреса устройств и пути локальных файлов.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import stat
import zipfile
from pathlib import Path

import pytest

from neurowave import __version__, cli
from neurowave.cli import main
from neurowave.cli_commands import doctor
from neurowave.config import ConfigStore, Paths
from neurowave.logs import LOG_FILE_NAME
from neurowave.storage import Database, TokenStore

TOKEN = "soundcloud-app-key-0123456789"
OAUTH = "y0_AgAAAAAbcdefghijklmnopqrstuvwxyz"
SIGNED = "deadbeefcafebabe123456"
MAC = "00_11_22_33_44_55"
CHECKS = ["Python ≥ 3.10", "mpv", "keyring", "Каталоги XDG", "Конфигурация",
          "yandex-music", "Провайдер", "Токен", "Сеть до API"]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    monkeypatch.setenv("NEUROWAVE_HOME", str(root))
    monkeypatch.delenv("NEUROWAVE_LOG", raising=False)
    monkeypatch.delenv("NEUROWAVE_LOG_STDERR", raising=False)
    # Сеть в отчёте не нужна: проверка «Сеть до API» подменяется, как в test_cli_reports.
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "доступен"))
    return root


def _archive_in(directory: Path) -> Path:
    found = sorted(directory.glob("neurowave-report-*.zip"))
    assert len(found) == 1, found
    return found[0]


def _entries(archive: Path) -> dict[str, str]:
    with zipfile.ZipFile(archive) as zf:
        return {name: zf.read(name).decode("utf-8") for name in zf.namelist()}


def _debugging_command(args: argparse.Namespace) -> int:
    logging.getLogger("neurowave.test").debug("отладочная запись")
    return 0


# --- --verbose ---------------------------------------------------------
def test_verbose_and_report_flags_are_declared() -> None:
    loud = cli.build_parser().parse_args(["--verbose", "doctor", "--report"])
    assert loud.verbose is True
    assert loud.report is True
    quiet = cli.build_parser().parse_args(["doctor"])
    assert quiet.verbose is False
    assert quiet.report is False


@pytest.mark.parametrize("verbose", [True, False], ids=["с флагом", "без флага"])
def test_verbose_flag_logs_debug(home: Path, monkeypatch: pytest.MonkeyPatch, verbose: bool) -> None:
    """`--verbose` — то же, что NEUROWAVE_LOG=debug."""
    monkeypatch.setitem(cli.STANDALONE_COMMANDS, "providers", _debugging_command)
    flags = ["--verbose"] if verbose else []
    assert main(["--home", str(home), *flags, "providers"]) == 0
    text = (home / "state" / LOG_FILE_NAME).read_text(encoding="utf-8")
    assert ("отладочная запись" in text) is verbose


@pytest.mark.parametrize("level", ["off", "warning"])
def test_verbose_flag_wins_over_environment(home: Path, monkeypatch: pytest.MonkeyPatch, level: str) -> None:
    """Флаг задан в этом запуске — он важнее переменной окружения."""
    monkeypatch.setenv("NEUROWAVE_LOG", level)
    monkeypatch.setitem(cli.STANDALONE_COMMANDS, "providers", _debugging_command)
    assert main(["--home", str(home), "--verbose", "providers"]) == 0
    assert "отладочная запись" in (home / "state" / LOG_FILE_NAME).read_text(encoding="utf-8")


# --- doctor --report ---------------------------------------------------
def test_report_keeps_doctor_output_and_writes_private_archive(
    home: Path, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    plain_code = main(["--home", str(home), "doctor"])
    plain = capsys.readouterr()

    code = main(["--home", str(home), "doctor", "--report"])
    captured = capsys.readouterr()

    assert code == plain_code
    assert captured.out == plain.out  # stdout тот же, что без --report
    archive = _archive_in(tmp_path)
    assert str(archive) in captured.err
    assert stat.S_IMODE(archive.stat().st_mode) == 0o600
    assert list(_entries(archive)) == ["state.json", LOG_FILE_NAME]
    assert set(json.loads(_entries(archive)["state.json"])) == {
        "format", "created", "version", "python", "platform",
        "provider", "providers", "sound", "output", "queue", "doctor",
    }


def test_report_with_json_keeps_stdout_machine_readable(
    home: Path, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    plain_code = main(["--home", str(home), "--json", "doctor"])
    plain = capsys.readouterr().out

    code = main(["--home", str(home), "--json", "doctor", "--report"])
    captured = capsys.readouterr()

    assert code == plain_code
    assert captured.out == plain
    assert json.loads(captured.out)[0]["check"] == CHECKS[0]
    assert str(_archive_in(tmp_path)) in captured.err


def test_report_includes_rotated_logs(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    log_dir = home / "state"
    log_dir.mkdir(parents=True)
    (log_dir / f"{LOG_FILE_NAME}.1").write_text("предыдущий журнал\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    main(["--home", str(home), "doctor", "--report"])

    entries = _entries(_archive_in(tmp_path))
    assert list(entries) == ["state.json", LOG_FILE_NAME, f"{LOG_FILE_NAME}.1"]
    assert "предыдущий журнал" in entries[f"{LOG_FILE_NAME}.1"]


def test_report_snapshot_describes_state(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = Paths.resolve().ensure()
    TokenStore(paths, provider="soundcloud").save(TOKEN)
    database = Database(paths.database_file)
    try:
        database.save_queue(
            {
                "items": [
                    {"id": "101", "title": "Трек", "artists": ["Артист"], "album": "", "duration_ms": 1000,
                     "available": True, "liked": False, "provider": "yandex", "url": ""},
                ],
                "position": 0, "repeat": "all", "shuffle": False, "history": [],
            }
        )
    finally:
        database.close()
    settings = ConfigStore(paths).load()
    settings.dsp_profile = "bluetooth"
    ConfigStore(paths).save(settings)
    monkeypatch.chdir(tmp_path)

    main(["--home", str(home), "doctor", "--report"])

    state = json.loads(_entries(_archive_in(tmp_path))["state.json"])
    assert state["version"] == __version__
    assert state["provider"] == "yandex"
    assert state["providers"] == [
        {"id": "local", "auth": "none", "token_present": False, "current": False},
        {"id": "soundcloud", "auth": "api_token", "token_present": True, "current": False},
        {"id": "spotify", "auth": "api_token", "token_present": False, "current": False},
        {"id": "yandex", "auth": "oauth_device", "token_present": False, "current": True},
    ]
    assert state["sound"]["id"] == "bluetooth"
    assert state["sound"]["mode"] == "enhanced"
    assert state["sound"]["custom"] is False
    assert state["output"]["backend"] == "mpv"
    assert state["output"]["audio_output"] == "auto"
    assert state["queue"]["position"] == 0
    assert state["queue"]["repeat"] == "all"
    assert [item["title"] for item in state["queue"]["items"]] == ["Трек"]
    assert [check["check"] for check in state["doctor"]] == CHECKS


def test_report_leaks_nothing_private(home: Path, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch) -> None:
    """Отчёт прикладывают к баг-репорту: в нём нет ни токенов, ни логина, ни личных путей.

    Журнал маскируется ещё при записи, но в старых строках мог остаться сырой
    секрет — копия в архиве маскируется ещё раз, и то же правило для домашнего
    каталога, адреса устройства и путей локальных файлов.
    """
    paths = Paths.resolve().ensure()
    TokenStore(paths, provider="soundcloud").save(TOKEN)
    local_file = tmp_path / "Music" / "Rock" / "песня.mp3"
    database = Database(paths.database_file)
    try:
        database.save_queue(
            {
                "items": [
                    {"id": "Rock/песня.mp3", "title": "песня", "artists": [], "album": "", "duration_ms": 1000,
                     "available": True, "liked": False, "provider": "local", "url": str(local_file)},
                    {"id": "101", "title": "Трек", "artists": [], "album": "", "duration_ms": 1000,
                     "available": True, "liked": False, "provider": "yandex",
                     "url": f"https://cdn.test/get-mp3/abc/123?sign={SIGNED}&ts=1700"},
                ],
                "position": 0, "repeat": "off", "shuffle": False, "history": [],
            }
        )
    finally:
        database.close()
    settings = ConfigStore(paths).load()
    settings.local_music_dir = str(tmp_path / "Music")
    settings.audio_output = f"pulse/bluez_output.{MAC}.a2dp-sink"
    ConfigStore(paths).save(settings)
    log_dir = paths.log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / LOG_FILE_NAME).write_text(
        f"старая строка с ключом: {TOKEN}\n"
        f"Authorization: OAuth {OAUTH}\n"
        f"GET https://cdn.test/get-mp3/abc/123?sign={SIGNED}&ts=1700\n"
        "аккаунт: someone@example.com\n"
        f"играет local:Rock/песня.mp3\n"
        f"Permission denied: '{local_file}'\n"
        f"документ: {Path.home()}/Documents/заметки.txt\n"
        f"выход: pulse/bluez_output.{MAC}.a2dp-sink\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    capsys.readouterr()

    main(["--home", str(home), "doctor", "--report"])

    entries = _entries(_archive_in(tmp_path))
    state = json.loads(entries["state.json"])
    everything = "\n".join(entries.values())  # содержимое архива; путь к нему — не отчёт
    for private in (
        TOKEN, OAUTH, SIGNED, "someone@example.com", MAC,
        str(tmp_path), str(home), str(Path.home()),
        "Rock/песня.mp3", str(tmp_path / "Music"), local_file.name,
    ):
        assert private not in everything, private
    # Очередь: адреса потока и пути локальных файлов не уходят, id каталога остаётся.
    assert [item["id"] for item in state["queue"]["items"]] == ["<файл>", "101"]
    assert all("url" not in item for item in state["queue"]["items"])
    log_copy = entries[LOG_FILE_NAME]
    assert "<email>" in log_copy
    assert "local:<файл>" in log_copy
    assert "Permission denied: '<музыка>'" in log_copy
    assert "~/Documents/заметки.txt" in log_copy  # вне папок состояния домашний каталог — это `~`


def test_report_survives_broken_config_and_database(
    home: Path, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Отчёт нужнее всего, когда сломано: он собирается и при неверном config.json,
    и при повреждённой базе — с диагнозом внутри."""
    paths = Paths.resolve().ensure()
    paths.settings_file.write_text("{ не json", encoding="utf-8")
    paths.database_file.parent.mkdir(parents=True, exist_ok=True)
    paths.database_file.write_bytes(b"this is not a sqlite database" * 50)
    monkeypatch.chdir(tmp_path)

    assert main(["--home", str(home), "doctor", "--report"]) == 1

    state = json.loads(_entries(_archive_in(tmp_path))["state.json"])
    failed = {check["check"]: check["ok"] for check in state["doctor"]}
    assert failed["Конфигурация"] is False
    assert state["sound"]["id"] == "flat"  # настройки по умолчанию
    assert "error" in state["queue"]
    assert str(tmp_path) not in state["queue"]["error"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root пишет и в каталог без прав")
def test_report_in_unwritable_directory_is_an_error(
    home: Path, tmp_path: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    monkeypatch.chdir(locked)
    try:
        code = main(["--home", str(home), "doctor", "--report"])
    finally:
        locked.chmod(0o700)
    captured = capsys.readouterr()
    assert code == 2
    assert "✓ Python" in captured.out  # диагностика напечатана, отчёт не создан
    assert "Отчёт" in captured.err or "отчёт" in captured.err
    assert list(locked.iterdir()) == []
