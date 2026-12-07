"""Совместимость: реализация переехала в `neurowave.providers.local`.

Старый путь сохранён на один релиз. Подмодули — те же объекты модулей,
поэтому `monkeypatch` по старому пути действует на настоящий код.
"""

import sys

from ..providers.local import adapter
from ..providers.local import LocalMusicAdapter, default_root

sys.modules[__name__ + ".adapter"] = adapter

__all__ = ["LocalMusicAdapter", "default_root", "adapter"]
