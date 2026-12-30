"""BE-01 B3/B4: запись при выходе строгая, `cache` предупреждает о месте."""

from __future__ import annotations

import functools
from types import SimpleNamespace


from neurowave.cli import main
from neurowave.cli_commands import playback, system
from neurowave.cli_commands.context import Context
from neurowave.config import Paths, Settings
from neurowave.storage.cache import DiskShortage


def _ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)}).ensure()
    settings = Settings()
    ctx = SimpleNamespace(
        paths=paths,
        settings=settings,
        settings_baseline=settings.to_dict(),
        adapter=None,
        router=None,
        db=None,
    )
    ctx.save_settings = functools.partial(Context.save_settings, ctx)
    return ctx, paths


def _fake_player(ctx, monkeypatch):
    def stop() -> None:
        # Сессия меняет настройку, а пользователь портит файл руками.
        ctx.settings.volume = 33
        ctx.paths.settings_file.write_text("{ сломано", encoding="utf-8")

    # Окно закрывает плеер без stop(), терминальная сессия зовёт оба.
    player = SimpleNamespace(stop=stop, close=stop, open_session=lambda: None)
    monkeypatch.setattr(playback, "_build_player", lambda args, c: player)
    return player


def _assert_kept(ctx, capsys) -> None:
    assert ctx.paths.settings_file.read_text(encoding="utf-8") == "{ сломано"
    err = capsys.readouterr().err
    assert "Настройки не записаны" in err
    assert "Traceback" not in err
    assert str(ctx.paths.settings_file) not in err
    assert "config.json" in err


def test_cmd_app_keeps_broken_file(tmp_path, monkeypatch, capsys) -> None:
    import neurowave.ui.app as app_module

    ctx, _ = _ctx(tmp_path, monkeypatch)
    _fake_player(ctx, monkeypatch)
    monkeypatch.setattr(app_module, "is_available", lambda: (True, ""))
    monkeypatch.setattr(app_module, "run_window", lambda *a, **k: 0)
    assert playback._cmd_app(SimpleNamespace(), ctx) == 0
    _assert_kept(ctx, capsys)


def test_play_session_keeps_broken_file(tmp_path, monkeypatch, capsys) -> None:
    ctx, _ = _ctx(tmp_path, monkeypatch)
    _fake_player(ctx, monkeypatch)
    args = SimpleNamespace(no_interactive=True, seconds=0)
    assert playback._play_session(args, ctx, lambda player: None) == 0
    _assert_kept(ctx, capsys)


def test_sound_profile_with_broken_file_exits_2(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    from neurowave.cli_commands import sound

    original = sound.ProfileRegistry.from_settings

    def corrupt(settings):
        Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)}).settings_file.write_text("{ сломано", encoding="utf-8")
        return original(settings)

    monkeypatch.setattr(sound.ProfileRegistry, "from_settings", staticmethod(corrupt))
    assert main(["--provider", "yandex", "sound", "--profile", "hifi"]) == 2
    assert Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)}).settings_file.read_text(encoding="utf-8") == "{ сломано"
    err = capsys.readouterr().err
    assert "Ошибка" in err


def test_cache_prints_shortage_line(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    monkeypatch.setattr(system, "disk_shortage", lambda *a, **k: DiskShortage(free_bytes=1024**3, quota_bytes=5 * 1024**3))
    assert system._cmd_cache(SimpleNamespace(action=None)) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("Кеш: ")
    assert lines[1] == "Внимание: свободно 1 ГБ — меньше квоты кеша 5 ГБ."


def test_cache_output_unchanged_without_shortage(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))
    monkeypatch.setattr(system, "disk_shortage", lambda *a, **k: None)
    assert system._cmd_cache(SimpleNamespace(action=None)) == 0
    assert capsys.readouterr().out == "Кеш: 0.0 МБ из 2048.0 МБ, файлов: 0\n"
