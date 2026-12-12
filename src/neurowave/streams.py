"""Проверка ссылок на поток, общая для всех провайдеров."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

ALLOWED_STREAM_SCHEMES = frozenset({"http", "https"})


def valid_stream_url(value: Any) -> str | None:
    """Ссылка на поток, которую можно отдать плееру; иначе ``None``.

    Принимаем только абсолютные ``http(s)`` URL: ``file:``, ``javascript:`` и
    прочие схемы из ответа сервиса не должны попадать в mpv. Пробелы по краям
    срезаем, сам URL наружу в сообщениях не выводим.
    """
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url:
        return None
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.scheme.lower() not in ALLOWED_STREAM_SCHEMES:
        return None
    if not parts.netloc:
        return None
    return url
