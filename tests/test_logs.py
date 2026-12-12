"""WO-08: журнал с ротацией и маскировкой секретов."""

from __future__ import annotations

import logging
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from neurowave.logs import (
    LOG_FILE_NAME,
    RedactingFormatter,
    close_logging,
    configure_logging,
    forget_secrets,
    redact,
    register_secret,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean_logging():
    yield
    close_logging()
    forget_secrets()


@pytest.mark.parametrize(
    "raw,leak",
    [
        ("Authorization: OAuth y0_AgAAAAAbcdefghijklmnopqrstuv", "y0_AgAAAAAbcdefghijklmnopqrstuv"),
        ("headers={'Authorization': 'Bearer BQDxyz123456789'}", "BQDxyz123456789"),
        ("GET https://cdn.test/get-mp3/abc/123?sign=deadbeef&ts=1700", "deadbeef"),
        ("https://api.soundcloud.com/tracks?client_id=APPKEY123&q=x", "APPKEY123"),
        ("ошибка: client_id=APPKEY123 отклонён", "APPKEY123"),
        ('{"access_token": "acc-123456", "refresh_token": "ref-654321"}', "ref-654321"),
        ("token AQAAAAAbcdefghijklmnopqrst в тексте", "AQAAAAAbcdefghijklmnopqrst"),
    ],
)
def test_redact_masks_known_secret_shapes(raw: str, leak: str) -> None:
    masked = redact(raw)
    assert leak not in masked
    assert "***" in masked


def test_redact_keeps_ordinary_text() -> None:
    text = "играет yandex:123 [MP3 320 кбит/с], очередь 5 треков, https://music.yandex.ru/album/1"
    assert redact(text) == text


def test_registered_secret_is_masked_anywhere() -> None:
    register_secret("plain-secret-value")
    assert redact("сырой ответ: plain-secret-value!") == "сырой ответ: ***!"


def test_formatter_masks_traceback_text() -> None:
    formatter = RedactingFormatter("%(message)s")
    try:
        raise RuntimeError("upstream failed: https://cdn.test/s?sign=SIGNED-VALUE")
    except RuntimeError:
        record = logging.LogRecord("neurowave.x", logging.ERROR, __file__, 1, "сбой", None, sys.exc_info())
    output = formatter.format(record)
    assert "SIGNED-VALUE" not in output
    assert "RuntimeError" in output


def test_configure_creates_private_rotating_log(tmp_path: Path) -> None:
    path = configure_logging(tmp_path / "state", env={})
    assert path == tmp_path / "state" / LOG_FILE_NAME
    logging.getLogger("neurowave.test").info("запись в журнал")
    close_logging()
    assert "запись в журнал" in path.read_text(encoding="utf-8")
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


def test_log_can_be_turned_off(tmp_path: Path) -> None:
    assert configure_logging(tmp_path / "state", env={"NEUROWAVE_LOG": "off"}) is None
    assert not (tmp_path / "state" / LOG_FILE_NAME).exists()


def test_level_from_env_filters_debug(tmp_path: Path) -> None:
    path = configure_logging(tmp_path, env={"NEUROWAVE_LOG": "warning"})
    logger = logging.getLogger("neurowave.test")
    logger.info("не нужно")
    logger.warning("нужно")
    close_logging()
    text = path.read_text(encoding="utf-8")
    assert "нужно" in text and "не нужно" not in text


def test_reconfigure_replaces_handlers(tmp_path: Path) -> None:
    first = configure_logging(tmp_path / "a", env={})
    second = configure_logging(tmp_path / "b", env={})
    logging.getLogger("neurowave.test").info("только во втором")
    close_logging()
    assert "только во втором" not in first.read_text(encoding="utf-8")
    assert "только во втором" in second.read_text(encoding="utf-8")


def test_unwritable_log_dir_does_not_crash(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("не каталог", encoding="utf-8")
    assert configure_logging(blocker / "state", env={}) is None


def test_library_is_silent_without_configuration() -> None:
    code = (
        "import logging, neurowave.player\n"
        "logging.getLogger('neurowave.player').warning('не должно быть в stderr')\n"
    )
    env = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT / "src"))
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert result.returncode == 0
    assert "не должно быть" not in result.stderr


def test_cli_writes_log_without_token(tmp_path: Path, monkeypatch) -> None:
    from neurowave.cli import main
    from neurowave.config import Paths
    from neurowave.storage import TokenStore

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    monkeypatch.delenv("NEUROWAVE_LOG", raising=False)
    token = "soundcloud-app-key-0123456789"
    TokenStore(Paths.resolve().ensure(), provider="soundcloud").save(token)

    assert main(["--home", str(tmp_path), "--provider", "soundcloud", "status"]) == 0
    logging.getLogger("neurowave.test").warning("сырой ответ сервиса содержал %s", token)
    log_file = tmp_path / "state" / LOG_FILE_NAME
    text = log_file.read_text(encoding="utf-8")
    assert "команда status" in text
    assert token not in text


def test_player_listener_failure_is_logged(caplog) -> None:
    from neurowave.audio import NullBackend
    from neurowave.player import PlayerService
    from tests.conftest import FakeAdapter

    def broken(event, payload):
        raise RuntimeError("слушатель сломан")

    player = PlayerService(adapter=FakeAdapter(), backend=NullBackend(), listener=broken, prefetch=False)
    with caplog.at_level(logging.ERROR, logger="neurowave"):
        player.start_wave()
    player.close()
    assert any("слушатель упал" in record.getMessage() for record in caplog.records)


def test_mpv_handler_failure_is_logged(fake_mpv, tmp_path, caplog) -> None:
    import threading

    from neurowave.audio.mpv import MpvBackend

    called = threading.Event()

    def on_end(reason: str) -> None:
        called.set()
        raise RuntimeError("автопереход сломан")

    backend = MpvBackend(
        binary=str(fake_mpv),
        socket_path=tmp_path / "log.sock",
        extra_args=["--fake-plan=eof"],
        on_end=on_end,
    )
    try:
        with caplog.at_level(logging.ERROR, logger="neurowave"):
            backend.load("https://audio.test/1.mp3")
            assert called.wait(3.0)
            backend.shutdown()  # дождаться потока событий
        assert any("обработчик события mpv упал" in r.getMessage() for r in caplog.records)
    finally:
        backend.shutdown()


def test_verbose_forces_debug_level(tmp_path: Path) -> None:
    from neurowave.logs import effective_level

    path = configure_logging(tmp_path, env={"NEUROWAVE_LOG": "warning"}, verbose=True)
    logging.getLogger("neurowave.test").debug("подробная строка")
    close_logging()
    assert effective_level({"NEUROWAVE_LOG": "warning"}, True) == logging.DEBUG
    assert "подробная строка" in path.read_text(encoding="utf-8")


def test_verbose_overrides_log_off(tmp_path: Path) -> None:
    from neurowave.logs import effective_level

    path = configure_logging(tmp_path / "state", env={"NEUROWAVE_LOG": "off"}, verbose=True)
    logging.getLogger("neurowave.test").debug("при off и verbose")
    close_logging()
    assert effective_level({"NEUROWAVE_LOG": "off"}, True) == logging.DEBUG
    assert path == tmp_path / "state" / LOG_FILE_NAME
    assert "при off и verbose" in path.read_text(encoding="utf-8")


def test_without_verbose_behaviour_is_unchanged(tmp_path: Path) -> None:
    from neurowave.logs import effective_level

    assert effective_level({}, False) == logging.INFO
    assert effective_level({"NEUROWAVE_LOG": "off"}, False) is None
    path = configure_logging(tmp_path, env={})
    logging.getLogger("neurowave.test").debug("без verbose отладки нет")
    close_logging()
    assert "без verbose отладки нет" not in path.read_text(encoding="utf-8")
