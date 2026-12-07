"""Команды аккаунта: login, logout, me.

Перенесено из `neurowave.cli` без изменения поведения.
"""

from __future__ import annotations

import argparse
import logging
import sys

from ..errors import AuthError, NetworkError, NeuroWaveError
from ..providers import AuthKind, ProviderContext, ProviderNotImplemented, create, get_spec
from .context import Context, _require_token
from .render import _print_account

log = logging.getLogger(__name__)


def _cmd_login(args: argparse.Namespace, ctx: Context) -> int:
    spec = get_spec(ctx.provider)
    if spec.info.auth is AuthKind.NONE:
        print(f"Вход не требуется: «{spec.info.title}» работает с локальными файлами.")
        return 0
    if args.token:
        if spec.info.auth is not AuthKind.API_TOKEN:
            raise AuthError(
                f"«{spec.info.title}» не принимает ключ вручную: выполните "
                "интерактивный вход neurowave login."
            )
        token = args.token.strip()
        if not token:
            raise AuthError("Ключ пустой")
        stored_token = token
        if args.refresh_token or args.client_id:
            if spec.info.id != "spotify":
                raise AuthError(
                    "--refresh-token и --client-id поддержаны только для Spotify"
                )
            from ..spotify.auth import SpotifyCredentials

            stored_token = SpotifyCredentials(
                access_token=token,
                refresh_token=(args.refresh_token or "").strip() or None,
                client_id=(args.client_id or "").strip() or None,
            ).to_storage()
        adapter = create(
            spec,
            ProviderContext(token=stored_token, paths=ctx.paths, settings=ctx.settings),
        )
        verify = getattr(adapter, "verify", None)
        if verify is not None:
            print("Проверяю ключ…", flush=True)
            try:
                verify()
            except NetworkError as exc:
                # Ключ не подтверждён, но и не опровергнут: сеть — не повод его терять.
                print(
                    f"Ключ не проверен: {exc}. Сохраняю — проверить можно позже.",
                    file=sys.stderr,
                    flush=True,
                )
        ctx.tokens.save(stored_token)
        ctx.adapter = adapter
        print(f"Ключ сохранён ({spec.info.title}). Хранилище: {ctx.tokens.backend}.")
        if args.refresh_token and args.client_id:
            print(
                "Обновление токена настроено: при истечении access token будет "
                "использован refresh token."
            )
        return 0
    if spec.login is None:
        raise ProviderNotImplemented(
            f"Вход для «{spec.info.title}» не поддержан: провайдеру нужен API-ключ, "
            "а не интерактивный вход. Передайте его: neurowave login --token <ключ>"
        )

    def on_code(url: str, code: str) -> None:
        print("Откройте страницу подтверждения:", url)
        print("Введите код:", code)
        print("Ожидаю подтверждения…", flush=True)

    token = spec.login(
        ProviderContext(token=None, paths=ctx.paths, settings=ctx.settings), on_code
    )
    ctx.tokens.save(token)
    print(f"Вход выполнен ({spec.info.title}). Токен сохранён: {ctx.tokens.backend}.")
    ctx.adapter = create(
        spec, ProviderContext(token=token, paths=ctx.paths, settings=ctx.settings)
    )
    try:
        account = ctx.adapter.account()
    except NeuroWaveError as exc:
        print(f"Аккаунт пока недоступен: {exc}")
        return 0
    _print_account(
        account, args.json, spec.info.subscription, spec.info.unavailable_hint or None
    )
    return 0


def _cmd_logout(args: argparse.Namespace, ctx: Context) -> int:
    ctx.tokens.delete()
    if ctx.provider == "yandex":
        print("Токен удалён. Персональные данные больше не запрашиваются.")
    else:
        print(f"Токен провайдера «{ctx.provider}» удалён.")
    return 0


def _cmd_me(args: argparse.Namespace, ctx: Context) -> int:
    _require_token(ctx)
    info = ctx.provider_info
    _print_account(
        ctx.adapter.account(), args.json, info.subscription, info.unavailable_hint or None
    )
    return 0
