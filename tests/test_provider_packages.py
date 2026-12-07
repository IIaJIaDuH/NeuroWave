"""WO-10c: один пакет на провайдера, старые пути — те же объекты."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "neurowave"
PROVIDER_IDS = ("yandex", "soundcloud", "spotify", "local")

SUBMODULES = [
    ("yandex", "adapter"),
    ("soundcloud", "adapter"),
    ("soundcloud", "client"),
    ("spotify", "adapter"),
    ("spotify", "client"),
    ("spotify", "auth"),
    ("local", "adapter"),
]

PUBLIC_NAMES = {
    "yandex": [
        "YANDEX_SPEC",
        "YANDEX_INFO",
        "YANDEX_MUSIC_MIN_VERSION",
        "_version_pair",
        "build",
        "login",
        "check_dependencies",
        "YandexMusicAdapter",
    ],
    "soundcloud": [
        "SOUNDCLOUD_SPEC",
        "SOUNDCLOUD_INFO",
        "build",
        "check_dependencies",
        "SoundCloudAdapter",
        "SoundCloudClient",
        "HttpResponse",
        "UrllibTransport",
    ],
    "spotify": [
        "SPOTIFY_SPEC",
        "SPOTIFY_INFO",
        "build",
        "check_dependencies",
        "parse_credentials",
        "SpotifyAdapter",
        "SpotifyDevice",
        "SpotifyClient",
        "HttpResponse",
        "UrllibTransport",
    ],
    "local": [
        "LOCAL_SPEC",
        "LOCAL_INFO",
        "build",
        "check_dependencies",
        "LocalMusicAdapter",
        "default_root",
    ],
}

# Имена, которые существовали на старом пути `neurowave.<id>` до переноса.
OLD_PATH_NAMES = {
    "yandex": ["YandexMusicAdapter"],
    "soundcloud": ["SoundCloudAdapter", "SoundCloudClient", "HttpResponse", "UrllibTransport"],
    "spotify": ["SpotifyAdapter", "SpotifyDevice", "SpotifyClient", "HttpResponse", "UrllibTransport"],
    "local": ["LocalMusicAdapter", "default_root"],
}


def _py_files(root: Path):
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def _imported_modules(path: Path) -> list[str]:
    """Абсолютные имена модулей, которые импортирует файл (с учётом `..`)."""
    rel = path.relative_to(SRC.parent).with_suffix("")
    package = list(rel.parts[:-1])
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                prefix = ".".join(base)
                module = f"{prefix}.{node.module}" if node.module else prefix
            else:
                module = node.module or ""
            found.append(module)
            # `from .. import yandex` — имя может быть подмодулем.
            found.extend(f"{module}.{alias.name}" for alias in node.names)
    return found


def _is_old_path(module: str) -> bool:
    return any(
        module == f"neurowave.{pid}" or module.startswith(f"neurowave.{pid}.")
        for pid in PROVIDER_IDS
    )


@pytest.mark.parametrize(("provider", "sub"), SUBMODULES)
def test_old_module_paths_are_the_same_objects(provider: str, sub: str) -> None:
    old = importlib.import_module(f"neurowave.{provider}.{sub}")
    new = importlib.import_module(f"neurowave.providers.{provider}.{sub}")
    assert old is new


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_old_packages_contain_only_init(provider: str) -> None:
    files = {p.name for p in (SRC / provider).glob("*.py")}
    assert files == {"__init__.py"}


def test_src_does_not_use_old_paths() -> None:
    old_inits = {SRC / pid / "__init__.py" for pid in PROVIDER_IDS}
    offenders = []
    for path in _py_files(SRC):
        if path in old_inits:
            continue
        for module in _imported_modules(path):
            if _is_old_path(module):
                offenders.append(f"{path.relative_to(SRC)}: {module}")
    assert not offenders


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_public_names_available_on_both_paths(provider: str) -> None:
    new = importlib.import_module(f"neurowave.providers.{provider}")
    old = importlib.import_module(f"neurowave.{provider}")
    for name in PUBLIC_NAMES[provider]:
        assert hasattr(new, name), f"providers.{provider}.{name}"
    for name in OLD_PATH_NAMES[provider]:
        assert getattr(old, name) is getattr(new, name), name


@pytest.mark.parametrize("provider", PROVIDER_IDS)
def test_provider_packages_do_not_import_old_paths_or_cli(provider: str) -> None:
    offenders = []
    for path in _py_files(SRC / "providers" / provider):
        for module in _imported_modules(path):
            if _is_old_path(module) or module == "neurowave.cli" or module.startswith(
                ("neurowave.cli.", "neurowave.cli_commands")
            ):
                offenders.append(f"{path.name}: {module}")
    assert not offenders
