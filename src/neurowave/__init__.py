"""NeuroWave Music Core.

Неофициальный клиент Яндекс Музыки для Linux. Этот пакет содержит
headless-ядро: адаптер сервиса, очередь, состояние плеера, кеш, локальное
хранилище и вывод звука. UI подключается поверх и не входит в аудиопоток.
"""

from importlib.metadata import PackageNotFoundError, version as _version

try:  # единственный источник версии — pyproject.toml
    __version__ = _version("neurowave")
except PackageNotFoundError:  # pragma: no cover - запуск из исходников без установки
    __version__ = "0.0.0+unknown"

USER_AGENT = f"NeuroWave/{__version__} (+https://github.com/IIaJIaDuH/NeuroWave)"

__all__ = ["USER_AGENT", "__version__"]
