"""Хранение OAuth-токена.

Приоритет — системный Secret Service через ``keyring``. Если keyring
недоступен или отключён (``NEUROWAVE_KEYRING=off``), токен сохраняется в файл
с правами 0600 и приложение явно сообщает об этом. Токен никогда не попадает
в логи или отчёты.

Изолированный профиль (``NEUROWAVE_HOME`` / ``--home``) получает
собственное имя записи в keyring: иначе песочницы, тесты и разные профили
делили бы один токен и могли его перезаписать.
"""

from __future__ import annotations

import logging
import hashlib
import os
from pathlib import Path
from typing import Any, Mapping

from ..config import Paths
from ..logs import register_secret

log = logging.getLogger(__name__)

KEYRING_SERVICE = "neurowave"
DEFAULT_PROVIDER = "yandex"
KEYRING_USER = f"{DEFAULT_PROVIDER}-oauth"  # обратная совместимость

# Значения, которыми можно принудительно увести токены в файл.
DISABLED_VALUES = frozenset({"0", "off", "false", "no", "file", "none"})


def keyring_disabled(env: Mapping[str, str] | None = None) -> bool:
    """Отключён ли keyring через окружение (CI, тесты, нет Secret Service)."""
    env = os.environ if env is None else env
    return str(env.get("NEUROWAVE_KEYRING", "")).strip().lower() in DISABLED_VALUES


def profile_digest(config_dir: Path) -> str | None:
    """Короткий отпечаток изолированного профиля или ``None`` для основного."""
    if not os.environ.get("NEUROWAVE_HOME"):
        return None
    raw = str(Path(config_dir).expanduser()).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


class TokenStore:
    """Токен одного провайдера. У каждого провайдера своё место хранения.

    Яндекс использует исторические имена (``yandex-oauth`` и файл ``token``),
    чтобы уже выполненные входы не терялись; остальные — ``<provider>-oauth``
    и ``token.<provider>``.
    """

    def __init__(self, paths: Paths, provider: str = DEFAULT_PROVIDER):
        self._provider = provider
        self._user = self._keyring_user(paths, provider)
        if provider == DEFAULT_PROVIDER:
            self._file: Path = paths.token_file
        else:
            self._file = paths.data_dir / f"token.{provider}"
        self._keyring = self._import_keyring()

    @staticmethod
    def _keyring_user(paths: Paths, provider: str) -> str:
        """Имя записи в keyring: основное — историческое, профили — с отпечатком."""
        base = f"{provider}-oauth"
        digest = profile_digest(paths.config_dir)
        return f"{base}@{digest}" if digest else base

    @property
    def provider(self) -> str:
        return self._provider

    @staticmethod
    def _import_keyring() -> Any:
        if keyring_disabled():
            return None
        try:
            import keyring

            keyring.get_keyring()
            return keyring
        except Exception:  # keyring отсутствует или нет backend
            log.debug("keyring недоступен, токены — в файле 0600", exc_info=True)
            return None

    @property
    def backend(self) -> str:
        return "keyring" if self._keyring is not None else "file"

    @property
    def file_path(self) -> Path:
        return self._file

    def save(self, token: str) -> None:
        token = (token or "").strip()
        if not token:
            raise ValueError("empty token")
        register_secret(token)
        if self._keyring is not None:
            try:
                self._keyring.set_password(KEYRING_SERVICE, self._user, token)
                self._remove_file()
                return
            except Exception as exc:
                log.warning(
                    "keyring не принял токен %s (%s): сохраняю в файл 0600",
                    self._provider,
                    type(exc).__name__,
                )
                # Старая запись не должна пережить новый токен: иначе следующий
                # запуск прочитает её из keyring раньше файла.
                self._forget_keyring_entry()
                self._keyring = None
        self._write_file(token)

    def load(self) -> str | None:
        # Файл рядом с keyring появляется только после сбоя записи в keyring
        # (при удачной записи файл удаляется), значит он свежее записи keyring.
        from_file = self._read_file()
        if from_file:
            register_secret(from_file)
            return from_file
        if self._keyring is not None:
            try:
                token: str | None = self._keyring.get_password(KEYRING_SERVICE, self._user)
                if token:
                    register_secret(token.strip())
                    return token.strip()
            except Exception as exc:
                log.debug("keyring не отдал токен %s: %s", self._provider, type(exc).__name__)
        return None

    def delete(self) -> None:
        if self._keyring is not None:
            try:
                self._keyring.delete_password(KEYRING_SERVICE, self._user)
            except Exception as exc:
                log.debug("keyring не удалил токен %s: %s", self._provider, type(exc).__name__)
        self._remove_file()

    def _forget_keyring_entry(self) -> None:
        try:
            self._keyring.delete_password(KEYRING_SERVICE, self._user)
        except Exception as exc:
            log.debug("старая запись keyring не удалена: %s", type(exc).__name__)

    def present(self) -> bool:
        return bool(self.load())

    # --- файловый fallback -------------------------------------------
    def _write_file(self, token: str) -> None:
        self._file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(token)
        finally:
            try:
                os.chmod(self._file, 0o600)
            except OSError:
                pass

    def _read_file(self) -> str | None:
        try:
            token = self._file.read_text(encoding="utf-8").strip()
        except OSError:
            return None
        return token or None

    def _remove_file(self) -> None:
        try:
            self._file.unlink()
        except OSError:
            pass
