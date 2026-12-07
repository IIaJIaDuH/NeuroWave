"""Совместимость: реализация переехала в `neurowave.providers.spotify`.

Старый путь сохранён на один релиз. Подмодули — те же объекты модулей,
поэтому `monkeypatch` по старому пути действует на настоящий код.
"""

import sys

from ..providers.spotify import adapter
from ..providers.spotify import auth
from ..providers.spotify import client
from ..providers.spotify import HttpResponse, SpotifyAdapter, SpotifyClient, SpotifyDevice, UrllibTransport

sys.modules[__name__ + ".adapter"] = adapter
sys.modules[__name__ + ".auth"] = auth
sys.modules[__name__ + ".client"] = client

__all__ = ["HttpResponse", "SpotifyAdapter", "SpotifyClient", "SpotifyDevice", "UrllibTransport", "adapter", "auth", "client"]
