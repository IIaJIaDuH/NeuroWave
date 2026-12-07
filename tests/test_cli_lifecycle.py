"""Жизненный цикл Context: база закрывается при любом исходе команды."""

from __future__ import annotations

import pytest

from neurowave import cli
from neurowave.cli import main
from neurowave.cli_commands import context as context_module
from neurowave.errors import NeuroWaveError
from neurowave.storage import Database


@pytest.fixture
def closes(monkeypatch: pytest.MonkeyPatch, tmp_path) -> list[str]:
    """Журнал закрытий базы; `NEUROWAVE_HOME` указывает на временный каталог."""
    monkeypatch.setenv("NEUROWAVE_KEYRING", "off")
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    events: list[str] = []

    class CountingDatabase(Database):
        def close(self) -> None:
            events.append("close")
            super().close()

    monkeypatch.setattr(context_module, "Database", CountingDatabase)
    return events


def test_database_closed_when_provider_is_unknown(closes, tmp_path) -> None:
    code = main(["--home", str(tmp_path), "--provider", "no-such-provider", "status"])
    assert code == 2
    assert closes == ["close"]


def test_database_closed_when_adapter_build_fails(closes, tmp_path, monkeypatch) -> None:
    def boom(self, provider_id):
        raise NeuroWaveError("не удалось собрать адаптер")

    monkeypatch.setattr(context_module.ProviderRouter, "adapter", boom)
    code = main(["--home", str(tmp_path), "status"])
    assert code == 2
    assert closes == ["close"]


def test_database_closed_once_after_command(closes, tmp_path) -> None:
    assert main(["--home", str(tmp_path), "status"]) == 0
    assert closes == ["close"]


def test_token_persisted_before_database_closed(closes, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_persist_refreshed_token", lambda ctx: closes.append("persist"))
    assert main(["--home", str(tmp_path), "status"]) == 0
    assert closes == ["persist", "close"]


def test_context_close_is_idempotent(closes, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    args = cli.build_parser().parse_args(["status"])
    ctx = cli._context(args)
    ctx.close()
    ctx.close()
    assert closes == ["close"]
