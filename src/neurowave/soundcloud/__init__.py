"""Совместимость: реализация переехала в `neurowave.providers.soundcloud`.

Старый путь сохранён на один релиз. Подмодули — те же объекты модулей,
поэтому `monkeypatch` по старому пути действует на настоящий код.
"""

import sys

from ..providers.soundcloud import adapter
from ..providers.soundcloud import client
from ..providers.soundcloud import HttpResponse, SoundCloudAdapter, SoundCloudClient, UrllibTransport

sys.modules[__name__ + ".adapter"] = adapter
sys.modules[__name__ + ".client"] = client

__all__ = ["HttpResponse", "SoundCloudAdapter", "SoundCloudClient", "UrllibTransport", "adapter", "client"]
