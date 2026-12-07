"""Совместимость: реализация переехала в `neurowave.providers.yandex`.

Старый путь сохранён на один релиз. Подмодули — те же объекты модулей,
поэтому `monkeypatch` по старому пути действует на настоящий код.
"""

import sys

from ..providers.yandex import adapter
from ..providers.yandex import YandexMusicAdapter

sys.modules[__name__ + ".adapter"] = adapter

__all__ = ["YandexMusicAdapter", "adapter"]
