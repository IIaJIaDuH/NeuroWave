"""CLI-интерфейс headless-ядра NeuroWave.

Это не заменяет будущий Qt-интерфейс: CLI работает поверх того же сервиса и
позволяет проверить авторизацию, каталог, очередь и аудиовыход без браузера.

Модуль — тонкий фасад: точка входа `main()`, диспетчер команд и обработчики
сигналов. Сами команды лежат в `neurowave.cli_commands.*`; имена, на которые
ссылаются снаружи, реэкспортируются здесь в форме `X as X`.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path
from typing import Callable, Sequence

from . import __version__
from .cli_commands.account import _cmd_login as _cmd_login
from .cli_commands.account import _cmd_logout as _cmd_logout
from .cli_commands.account import _cmd_me as _cmd_me
from .cli_commands.catalog import _cmd_library as _cmd_library
from .cli_commands.catalog import _cmd_like as _cmd_like
from .cli_commands.catalog import _cmd_playlists as _cmd_playlists
from .cli_commands.catalog import _cmd_search as _cmd_search
from .cli_commands.catalog import _cmd_unlike as _cmd_unlike
from .cli_commands.context import API_HOSTS as API_HOSTS
from .cli_commands.context import Context as Context
from .cli_commands.context import _build_backend as _build_backend
from .cli_commands.context import _context as _context
from .cli_commands.context import _persist_refreshed_token as _persist_refreshed_token
from .cli_commands.context import _require_capability as _require_capability
from .cli_commands.context import _require_token as _require_token
from .cli_commands.context import _resolve_provider_id as _resolve_provider_id
from .cli_commands.doctor import YANDEX_MUSIC_MIN_VERSION as YANDEX_MUSIC_MIN_VERSION
from .cli_commands.doctor import _cmd_doctor as _cmd_doctor
from .cli_commands.doctor import _probe_network as _probe_network
from .cli_commands.doctor import _provider_dependency_checks as _provider_dependency_checks
from .cli_commands.doctor import _version_pair as _version_pair
from .cli_commands.lifecycle import install_excepthooks as _install_excepthooks
from .cli_commands.lifecycle import install_signal_handlers as _install_signal_handlers
from .cli_commands.lifecycle import log_hint as _log_hint
from .cli_commands.lifecycle import maybe_show_gui_error as _maybe_show_gui_error

# Реэкспорт: `build_parser` и `_add_playback_options` остаются доступны из
# `neurowave.cli`, как и до выделения модуля.
# Форма `X as X` — явный реэкспорт: линтер не считает импорт лишним.
from .cli_commands.parser import DEFAULT_SEARCH_LIMIT as DEFAULT_SEARCH_LIMIT
from .cli_commands.parser import _add_playback_options as _add_playback_options
from .cli_commands.parser import build_parser as build_parser
from .cli_commands.playback import _build_player as _build_player
from .cli_commands.playback import _cmd_app as _cmd_app
from .cli_commands.playback import _cmd_play as _cmd_play
from .cli_commands.playback import _cmd_playlist as _cmd_playlist
from .cli_commands.playback import _cmd_status as _cmd_status
from .cli_commands.playback import _cmd_tray as _cmd_tray
from .cli_commands.playback import _cmd_wave as _cmd_wave
from .cli_commands.playback import _handle_key as _handle_key
from .cli_commands.playback import _play_session as _play_session
from .cli_commands.playback import _run_session as _run_session
from .cli_commands.playback import _start_mpris as _start_mpris
from .cli_commands.playback import _still_playing as _still_playing
from .cli_commands.playback import _stop_quietly as _stop_quietly
from .cli_commands.playback import _wait_for_seconds as _wait_for_seconds
from .cli_commands.remote import _cmd_connect as _cmd_connect
from .cli_commands.remote import _cmd_devices as _cmd_devices
from .cli_commands.remote import _cmd_remote as _cmd_remote
from .cli_commands.remote import _match_device as _match_device
from .cli_commands.render import _console_listener as _console_listener
from .cli_commands.render import _print_account as _print_account
from .cli_commands.sound import _cmd_output as _cmd_output
from .cli_commands.sound import _cmd_sound as _cmd_sound
from .cli_commands.sound import probe_default_sink as probe_default_sink
from .cli_commands.sound import probe_mpv_devices as probe_mpv_devices
from .cli_commands.sound import probe_sinks as probe_sinks
from .cli_commands.system import _cmd_cache as _cmd_cache
from .cli_commands.system import _cmd_providers as _cmd_providers
from .config import Paths
from .errors import NeuroWaveError
from .logs import close_logging, configure_logging

log = logging.getLogger(__name__)


# --- точка входа -------------------------------------------------------
def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.home:
        os.environ["NEUROWAVE_HOME"] = args.home
    _install_signal_handlers()
    log_file: Path | None = None
    restore_hooks: Callable[[], None] | None = None
    reporter: dict[str, bool] = {}
    try:
        log_file = configure_logging(Paths.resolve().log_dir, verbose=args.verbose)
        restore_hooks = _install_excepthooks(args.command, log_file, reporter)
        log.info("neurowave %s: команда %s, провайдер %s, журнал %s", __version__,
                 args.command, getattr(args, "provider", None) or "по настройкам",
                 log_file or "выключен")
        code = _dispatch(args, parser)
        log.info("команда %s завершена с кодом %s", args.command, code)
        if code != 0:
            # Окно не открылось (нет Qt, трей недоступен): из ярлыка это
            # выглядело как «нажал — и тишина».
            log.warning("команда %s завершилась с кодом %s", args.command, code)
            _maybe_show_gui_error(args.command, reporter=reporter, message=(
                f"NeuroWave завершился с ошибкой (код {code}).\n\n{_log_hint(log_file)}"))
        return code
    except KeyboardInterrupt:
        log.info("команда %s остановлена пользователем", args.command)
        print("\nОстановлено.", file=sys.stderr)
        return 130
    except NeuroWaveError as exc:
        log.warning("команда %s: %s: %s", args.command, type(exc).__name__, exc)
        print(f"Ошибка: {exc}", file=sys.stderr)
        _maybe_show_gui_error(args.command, f"Ошибка: {exc}\n\n{_log_hint(log_file)}", reporter)
        return 2
    except Exception as exc:
        # Фатальная ошибка: полный traceback — в журнал, человеку — понятное
        # сообщение и, при запуске из ярлыка, окно. Код 1 — тот же, что давал
        # интерпретатор на необработанном исключении.
        if restore_hooks is None:
            # Упали до настройки журнала: одна повторная попытка, чтобы
            # traceback всё же попал в файл, а не только в stderr.
            try:
                log_file = configure_logging(Paths.resolve().log_dir, verbose=args.verbose)
            except Exception:
                log_file = None
        log.exception("необработанная ошибка в команде %s", args.command)
        message = (
            f"NeuroWave завершился из-за внутренней ошибки: "
            f"{type(exc).__name__}: {exc}. {_log_hint(log_file)}"
        )
        print(message, file=sys.stderr)
        _maybe_show_gui_error(args.command, message, reporter)
        return 1
    finally:
        if restore_hooks is not None:
            restore_hooks()
        close_logging()


#: Команды без контекста (без базы, кеша и провайдера).
STANDALONE_COMMANDS = {
    "doctor": _cmd_doctor,
    "cache": _cmd_cache,
    "providers": _cmd_providers,
}

#: Команды, которым нужен контекст: ``handler(args, ctx)``.
COMMANDS = {
    "login": _cmd_login,
    "logout": _cmd_logout,
    "me": _cmd_me,
    "search": _cmd_search,
    "library": _cmd_library,
    "playlists": _cmd_playlists,
    "like": _cmd_like,
    "unlike": _cmd_unlike,
    "status": _cmd_status,
    "sound": _cmd_sound,
    "output": _cmd_output,
    "wave": _cmd_wave,
    "play": _cmd_play,
    "playlist": _cmd_playlist,
    "tray": _cmd_tray,
    "app": _cmd_app,
    "devices": _cmd_devices,
    "connect": _cmd_connect,
    "remote": _cmd_remote,
}


def _dispatch(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    standalone = STANDALONE_COMMANDS.get(args.command)
    if standalone is not None:
        return standalone(args)
    with _context(args) as ctx:
        try:
            return COMMANDS[args.command](args, ctx)
        finally:
            if args.command not in {"login", "logout"}:
                _persist_refreshed_token(ctx)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
