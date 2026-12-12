"""SoundCloud как провайдер: каталог, поиск и прямой поток.

Сеть живёт только в :mod:`neurowave.providers.soundcloud.client`; адаптер и
тесты работают через подменяемый транспорт, поэтому unit-тесты не ходят в
интернет.
"""

from .adapter import SoundCloudAdapter
from .client import HttpResponse, SoundCloudClient, UrllibTransport
from .spec import SOUNDCLOUD_INFO, SOUNDCLOUD_SPEC, build, check_dependencies

__all__ = [
    "HttpResponse",
    "SOUNDCLOUD_INFO",
    "SOUNDCLOUD_SPEC",
    "SoundCloudAdapter",
    "SoundCloudClient",
    "UrllibTransport",
    "build",
    "check_dependencies",
]
