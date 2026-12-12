"""WO-10a: особые случаи провайдеров живут в ProviderSpec, а не в CLI."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from neurowave.cli import main
from neurowave.providers import (
    AuthKind,
    ProviderInfo,
    ProviderSpec,
    get_spec,
    register,
)
from neurowave.providers import registry as registry_module

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CLI_COMMANDS = PROJECT_ROOT / "src" / "neurowave" / "cli_commands"


@pytest.fixture(autouse=True)
def clean_registry(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("NEUROWAVE_KEYRING", "off")
    before = set(registry_module._REGISTRY)
    yield
    for provider_id in set(registry_module._REGISTRY) - before:
        registry_module._REGISTRY.pop(provider_id, None)
    registry_module._PLUGIN_ERRORS.clear()


def _acme(**info_kwargs) -> ProviderSpec:
    info_kwargs.setdefault("id", "acme-net")
    spec_kwargs = {
        key: info_kwargs.pop(key)
        for key in ("dependency_check", "parse_credentials", "factory")
        if key in info_kwargs
    }
    info = ProviderInfo(title="Acme", auth=AuthKind.API_TOKEN, **info_kwargs)
    return ProviderSpec(info=info, factory=spec_kwargs.pop("factory", lambda context: object()), **spec_kwargs)


def test_builtin_specs_declare_health_hosts() -> None:
    assert get_spec("yandex").info.health_host == "api.music.yandex.net"
    assert get_spec("soundcloud").info.health_host == "api.soundcloud.com"
    assert get_spec("spotify").info.health_host == "api.spotify.com"
    assert get_spec("local").info.health_host is None


def test_api_hosts_compat_matches_specs() -> None:
    import neurowave.cli as cli

    expected = {
        provider_id: get_spec(provider_id).info.health_host
        for provider_id in ("yandex", "soundcloud", "spotify", "local")
        if get_spec(provider_id).info.health_host
    }
    assert cli.API_HOSTS == expected


def test_doctor_uses_plugin_health_host(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from neurowave.cli_commands import doctor

    register(_acme(health_host="api.acme.test"), replace=True)
    probed: list[str] = []
    monkeypatch.setattr(
        doctor, "_probe_network", lambda host, port=443: (probed.append(host), (True, "ok"))[1]
    )
    main(["--home", str(tmp_path), "--provider", "acme-net", "--json", "doctor"])
    capsys.readouterr()
    assert probed == ["api.acme.test"]


def test_doctor_uses_plugin_dependency_check(
    tmp_path: Path, capsys: pytest.CaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from neurowave.cli_commands import doctor

    register(
        _acme(dependency_check=lambda: [("acme-lib", False, "pip install acme")]),
        replace=True,
    )
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    code = main(["--home", str(tmp_path), "--provider", "acme-net", "--json", "doctor"])
    checks = {item["check"]: item for item in json.loads(capsys.readouterr().out)}
    assert checks["acme-lib"]["ok"] is False
    assert checks["acme-lib"]["detail"] == "pip install acme"
    assert code == 1


def test_logout_message_from_spec(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    assert main(["--home", str(tmp_path), "logout"]) == 0
    assert (
        capsys.readouterr().out
        == "Токен удалён. Персональные данные больше не запрашиваются.\n"
    )
    assert main(["--home", str(tmp_path), "--provider", "soundcloud", "logout"]) == 0
    assert capsys.readouterr().out == "Токен провайдера «soundcloud» удалён.\n"

    register(_acme(logout_message="Пока!"), replace=True)
    assert main(["--home", str(tmp_path), "--provider", "acme-net", "logout"]) == 0
    assert capsys.readouterr().out == "Пока!\n"


def test_login_extra_credentials_use_parse_credentials(
    tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    register(_acme(), replace=True)
    code = main(
        ["--home", str(tmp_path), "--provider", "acme-net", "login", "--token", "x", "--refresh-token", "y"]
    )
    captured = capsys.readouterr()
    assert code == 2
    assert "--refresh-token и --client-id поддержаны только для Spotify" in captured.err

    from neurowave.spotify.auth import SpotifyCredentials

    parse = get_spec("spotify").parse_credentials
    assert parse is not None
    assert parse("tok", {"refresh_token": " ref ", "client_id": "cid"}) == SpotifyCredentials(
        access_token="tok", refresh_token="ref", client_id="cid"
    ).to_storage()
    assert parse("tok", {"refresh_token": None, "client_id": " "}) == "tok"

    seen: list[tuple[str, dict]] = []

    def parse_acme(token, extras):
        seen.append((token, dict(extras)))
        return f"acme:{token}:{extras['refresh_token']}"

    register(_acme(parse_credentials=parse_acme), replace=True)
    code = main(
        ["--home", str(tmp_path), "--provider", "acme-net", "login", "--token", "x", "--refresh-token", "y"]
    )
    capsys.readouterr()
    assert code == 0
    assert seen == [("x", {"refresh_token": "y", "client_id": None})]
    from neurowave.config import Paths
    from neurowave.storage import TokenStore

    paths = Paths.resolve({"NEUROWAVE_HOME": str(tmp_path)})
    assert TokenStore(paths, provider="acme-net").load() == "acme:x:y"


def test_providers_json_capabilities_are_sorted(tmp_path: Path) -> None:
    outputs = []
    for seed in ("1", "2"):
        env = dict(os.environ)
        env.update(
            {
                "PYTHONHASHSEED": seed,
                "PYTHONPATH": str(PROJECT_ROOT / "src"),
                "NEUROWAVE_KEYRING": "off",
            }
        )
        result = subprocess.run(
            [sys.executable, "-c", "import sys; from neurowave.cli import main; sys.exit(main(sys.argv[1:]))",
             "--home", str(tmp_path / f"home{seed}"), "--json", "providers"],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(PROJECT_ROOT),
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        data = json.loads(result.stdout)
        for row in data["connected"]:
            assert row["capabilities"] == sorted(row["capabilities"]), row["id"]
        outputs.append(result.stdout)
    assert outputs[0] == outputs[1]


def test_cli_has_no_provider_name_branches() -> None:
    pattern = re.compile(r'[!=]= "(yandex|spotify|soundcloud|local)"')
    offenders = [
        f"{path.name}:{number}: {line.strip()}"
        for path in sorted(CLI_COMMANDS.glob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if pattern.search(line)
    ]
    assert offenders == []
