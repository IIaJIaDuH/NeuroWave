"""Хранение токенов: отключение keyring и изоляция профилей."""

from __future__ import annotations

from neurowave.config import Paths
from neurowave.storage.secrets import TokenStore, keyring_disabled


def test_keyring_can_be_disabled_from_environment(monkeypatch) -> None:
    """CI и машины без Secret Service не должны зависеть от keyring."""
    monkeypatch.setenv("NEUROWAVE_KEYRING", "off")
    monkeypatch.setitem(__import__("sys").modules, "keyring", None)

    assert keyring_disabled() is True
    assert TokenStore._import_keyring() is None


def test_disabled_keyring_falls_back_to_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEUROWAVE_KEYRING", "file")
    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)}).ensure()
    store = TokenStore(paths)

    store.save("token-value")

    assert store.backend == "file"
    assert store.load() == "token-value"
    assert store.file_path.stat().st_mode & 0o777 == 0o600


def test_default_profile_keeps_legacy_keyring_name(monkeypatch) -> None:
    """У основного профиля имя записи прежнее: выполненные входы не теряются."""
    monkeypatch.delenv("NEUROWAVE_HOME", raising=False)

    assert TokenStore._keyring_user(Paths.resolve({}), "yandex") == "yandex-oauth"
    assert TokenStore._keyring_user(Paths.resolve({}), "spotify") == "spotify-oauth"


def test_isolated_profile_gets_own_keyring_entry(tmp_path, monkeypatch) -> None:
    """Песочница не должна читать и перезаписывать токен основного профиля."""
    first = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path / "one")})
    second = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path / "two")})
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path / "one"))
    user_one = TokenStore._keyring_user(first, "yandex")
    user_one_again = TokenStore._keyring_user(first, "yandex")

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path / "two"))
    user_two = TokenStore._keyring_user(second, "yandex")

    assert user_one != user_two
    assert user_one == user_one_again  # стабильно между запусками
    assert user_one not in {"yandex-oauth", user_two}
    assert user_one.startswith("yandex-oauth@")


def test_sandbox_logout_keeps_main_profile_token(tmp_path, monkeypatch) -> None:
    """Logout в песочнице не должен удалять токен основного профиля.

    Раньше имя записи в keyring не зависело от --home, поэтому прогон тестов
    разлогинивал настоящий аккаунт.
    """
    calls: list[tuple[str, str]] = []

    class FakeKeyring:
        def get_keyring(self):
            return object()

        def get_password(self, service, user):
            return None

        def set_password(self, service, user, value):
            calls.append(("set", user))

        def delete_password(self, service, user):
            calls.append(("delete", user))

    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path / "sandbox"))
    monkeypatch.setattr(TokenStore, "_import_keyring", staticmethod(FakeKeyring))
    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path / "sandbox")}).ensure()

    TokenStore(paths).delete()

    assert calls, "keyring не вызывался вовсе"
    assert all(user != "yandex-oauth" for _, user in calls), calls
    assert calls[0][1].startswith("yandex-oauth@")


class _FlakyKeyring:
    """Keyring со старым токеном, который отказывается записывать новый."""

    def __init__(self, stored: str | None = "old-token", fail_set: bool = True):
        self.stored = stored
        self.fail_set = fail_set

    def get_keyring(self):
        return self

    def get_password(self, service, user):
        return self.stored

    def set_password(self, service, user, value):
        if self.fail_set:
            raise RuntimeError("Secret Service заблокирован")
        self.stored = value

    def delete_password(self, service, user):
        self.stored = None


def _store_with(keyring, tmp_path, monkeypatch) -> TokenStore:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    monkeypatch.delenv("NEUROWAVE_KEYRING", raising=False)
    monkeypatch.setattr(TokenStore, "_import_keyring", staticmethod(lambda: keyring))
    from neurowave.config import Paths

    return TokenStore(Paths.resolve().ensure())


def test_new_token_wins_after_keyring_write_failure(tmp_path, monkeypatch) -> None:
    """R-08: после сбоя keyring следующий запуск не должен видеть старый токен."""
    keyring = _FlakyKeyring()
    _store_with(keyring, tmp_path, monkeypatch).save("new-token")

    fresh = _store_with(keyring, tmp_path, monkeypatch)
    assert fresh.load() == "new-token"


def test_new_token_wins_even_if_old_entry_cannot_be_deleted(tmp_path, monkeypatch) -> None:
    class Stubborn(_FlakyKeyring):
        def delete_password(self, service, user):
            raise RuntimeError("нельзя удалить")

    keyring = Stubborn()
    _store_with(keyring, tmp_path, monkeypatch).save("new-token")
    assert _store_with(keyring, tmp_path, monkeypatch).load() == "new-token"


def test_successful_keyring_write_removes_fallback_file(tmp_path, monkeypatch) -> None:
    keyring = _FlakyKeyring()
    _store_with(keyring, tmp_path, monkeypatch).save("from-file")
    keyring.fail_set = False

    store = _store_with(keyring, tmp_path, monkeypatch)
    store.save("from-keyring")
    assert not store.file_path.exists()
    assert _store_with(keyring, tmp_path, monkeypatch).load() == "from-keyring"
