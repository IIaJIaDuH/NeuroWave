"""Журнал приложения: ротация, права 0600 и маскировка секретов.

Правило проекта «токен никогда не попадает в логи» здесь превращается в
механизм: всё, что пишется в журнал (сообщение, аргументы, traceback),
проходит через :func:`redact`. Маскируются заголовки авторизации, параметры
``client_id``/``token``/``sign`` и вся строка запроса у http(s)-ссылок
(подписанные ссылки на поток), а также значения, явно зарегистрированные
через :func:`register_secret` (токены из хранилища).

Журнал настраивает только точка входа (CLI). Библиотечный код пишет в
``logging.getLogger(__name__)`` и ничего не выводит, пока журнал не настроен.

Уровень задаёт ``NEUROWAVE_LOG``: ``debug``, ``info`` (по умолчанию),
``warning``, ``error`` или ``off``. ``NEUROWAVE_LOG_STDERR=1`` дублирует
журнал в stderr — для отладки в терминале. Глобальный флаг CLI ``--verbose``
(``configure_logging(..., verbose=True)``) включает уровень ``debug`` сильнее
переменной, в том числе ``NEUROWAVE_LOG=off``.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
import threading
from pathlib import Path
from typing import Mapping

LOGGER_NAME = "neurowave"
LOG_FILE_NAME = "neurowave.log"
MAX_BYTES = 1024 * 1024
BACKUP_COUNT = 3
FORMAT = "%(asctime)s %(levelname)-7s %(threadName)s %(name)s: %(message)s"
MASK = "***"

_LEVELS = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "warn": logging.WARNING,
    "error": logging.ERROR,
}
_OFF = frozenset({"off", "0", "none", "false", "no"})

_SECRET_PARAMS = (
    "client_id|client_secret|access_token|refresh_token|id_token|token|oauth_token"
    "|sign|signature|ts|key|apikey|api_key|password"
)
_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization: OAuth y0_… / Bearer … / Basic …
    (re.compile(r"\b(OAuth|Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{4,}", re.IGNORECASE), rf"\1 {MASK}"),
    # Вся строка запроса у ссылок: подписанные URL потока и ключи в query.
    (re.compile(r"(https?://[^\s?#\"'<>]+)\?[^\s#\"'<>]*", re.IGNORECASE), rf"\1?{MASK}"),
    # client_id=…, token=… вне ссылок (тексты ошибок, словари).
    (re.compile(rf"\b({_SECRET_PARAMS})=[^&\s\"',;)]+", re.IGNORECASE), rf"\1={MASK}"),
    # "access_token": "…" и 'refresh_token': '…' в JSON и repr словарей.
    (
        re.compile(
            r"""(["'](?:access_token|refresh_token|id_token|token|client_secret|password)["']\s*:\s*["'])[^"']+""",
            re.IGNORECASE,
        ),
        rf"\1{MASK}",
    ),
    # Форматы OAuth-токенов Яндекса.
    (re.compile(r"\b(?:y0_|AQAAAA)[A-Za-z0-9_-]{16,}"), MASK),
)

_secrets: set[str] = set()
_secrets_lock = threading.Lock()
_configured: list[logging.Handler] = []
_configure_lock = threading.Lock()

# Пока журнал не настроен, библиотека молчит: без этого предупреждения
# уходили бы в stderr через logging.lastResort.
logging.getLogger(LOGGER_NAME).addHandler(logging.NullHandler())


def register_secret(value: str | None) -> None:
    """Запомнить значение, которое нельзя писать в журнал ни в каком виде."""
    if not value:
        return
    text = str(value).strip()
    if len(text) < 6:
        return  # короткие строки маскировали бы обычные слова
    with _secrets_lock:
        _secrets.add(text)


def forget_secrets() -> None:
    """Очистить зарегистрированные секреты (тесты, выход из профиля)."""
    with _secrets_lock:
        _secrets.clear()


def redact(text: str) -> str:
    """Замаскировать токены, ключи и подписанные ссылки в строке."""
    if not text:
        return text
    with _secrets_lock:
        secrets = sorted(_secrets, key=len, reverse=True)
    for secret in secrets:
        if secret in text:
            text = text.replace(secret, MASK)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFormatter(logging.Formatter):
    """Форматтер, который маскирует итоговую строку целиком.

    Маскировка после форматирования покрывает и аргументы сообщения, и
    traceback: текст чужого исключения может содержать URL с ключом.
    """

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def level_from_env(env: Mapping[str, str] | None = None) -> int | None:
    """Уровень журнала из ``NEUROWAVE_LOG``; ``None`` — журнал выключен."""
    env = os.environ if env is None else env
    raw = str(env.get("NEUROWAVE_LOG", "")).strip().lower()
    if not raw:
        return logging.INFO
    if raw in _OFF:
        return None
    return _LEVELS.get(raw, logging.INFO)


def effective_level(env: Mapping[str, str] | None = None, verbose: bool = False) -> int | None:
    """Итоговый уровень: ``--verbose`` даёт ``DEBUG`` сильнее ``NEUROWAVE_LOG``."""
    if verbose:
        return logging.DEBUG
    return level_from_env(env)


def configure_logging(
    log_dir: Path,
    env: Mapping[str, str] | None = None,
    *,
    verbose: bool = False,
) -> Path | None:
    """Включить журнал в ``log_dir``. Возвращает путь файла или ``None``.

    Повторный вызов заменяет прежние обработчики (разные ``--home`` в одном
    процессе, тесты). Если каталог недоступен, приложение работает без
    файла журнала — это не причина падать.
    """
    env = os.environ if env is None else env
    level = effective_level(env, verbose)
    with _configure_lock:
        _remove_handlers()
        if level is None:
            return None
        logger = logging.getLogger(LOGGER_NAME)
        logger.setLevel(level)
        formatter = RedactingFormatter(FORMAT)
        log_path = Path(log_dir) / LOG_FILE_NAME
        path: Path | None = log_path
        try:
            Path(log_dir).mkdir(parents=True, exist_ok=True, mode=0o700)
            fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            os.close(fd)
            os.chmod(log_path, 0o600)
            file_handler = logging.handlers.RotatingFileHandler(
                log_path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
            )
        except OSError:
            path = None
        else:
            file_handler.setFormatter(formatter)
            file_handler.setLevel(level)
            _attach(logger, file_handler)
        if str(env.get("NEUROWAVE_LOG_STDERR", "")).strip().lower() in {"1", "true", "yes", "on"}:
            stream = logging.StreamHandler()
            stream.setFormatter(formatter)
            stream.setLevel(level)
            _attach(logger, stream)
        return path


def close_logging() -> None:
    """Закрыть обработчики журнала (конец команды CLI)."""
    with _configure_lock:
        _remove_handlers()


def _attach(logger: logging.Logger, handler: logging.Handler) -> None:
    logger.addHandler(handler)
    _configured.append(handler)


def _remove_handlers() -> None:
    logger = logging.getLogger(LOGGER_NAME)
    while _configured:
        handler = _configured.pop()
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:  # noqa: BLE001 - закрытие журнала не должно ронять выход
            pass
