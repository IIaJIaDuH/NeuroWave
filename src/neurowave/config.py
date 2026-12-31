"""Пути XDG, настройки и их атомарное сохранение."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any, Callable, Mapping

from .domain import RepeatMode
from .errors import ConfigError

APP_NAME = "neurowave"
DEFAULT_VOLUME = 80
MAX_VOLUME = 130  # верхняя граница, которую принимает backend
# Предел пользовательской цифровой громкости, пока лимитер не подтверждён
# измерениями: выше 100 % возможен клиппинг без защиты.
SAFE_VOLUME = 100
DEFAULT_CACHE_QUOTA_GB = 2.0
DEFAULT_CACHE_TTL_DAYS = 7
#: Верхние границы квоты и срока кеша. Нижняя — 0 (отрицательное по-прежнему
#: приводится к нулю свойствами, а окно отвергает его явно).
MAX_CACHE_QUOTA_GB = 1024.0
MAX_CACHE_TTL_DAYS = 3650


def _bad_setting(name: str, value: Any, expected: str) -> ConfigError:
    """Ошибка с именем поля: пользователь должен знать, что править."""
    return ConfigError(
        f"Некорректное значение настройки «{name}»: "
        f"ожидалось {expected}, получено {value!r}"
    )


def _coerce_volume(value: Any) -> int:
    """Громкость: целое число; числовая строка «80» поддержана как раньше."""
    expected = "целое число 0…130"
    if isinstance(value, bool):
        raise _bad_setting("volume", value, expected)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _bad_setting("volume", value, expected)
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as exc:
            raise _bad_setting("volume", value, expected) from exc
    raise _bad_setting("volume", value, expected)


def _coerce_quota(value: Any) -> float:
    """Квота кеша: конечное число гигабайт; отрицательное по-прежнему = 0."""
    expected = "конечное число гигабайт"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _bad_setting("cache_quota_gb", value, expected)
    number = float(value)
    if not math.isfinite(number):
        raise _bad_setting("cache_quota_gb", value, expected)
    return number


def _coerce_ttl(value: Any) -> int:
    """TTL кеша: целое число дней; числовая строка поддержана как раньше."""
    expected = "целое число дней"
    if isinstance(value, bool):
        raise _bad_setting("cache_ttl_days", value, expected)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _bad_setting("cache_ttl_days", value, expected)
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError as exc:
            raise _bad_setting("cache_ttl_days", value, expected) from exc
    raise _bad_setting("cache_ttl_days", value, expected)


_TRUE = frozenset({"true", "1", "yes", "on"})
_FALSE = frozenset({"false", "0", "no", "off"})
BOOL_FIELDS = ("shuffle", "reduced_motion", "ai_enabled", "autoplay_wave_feedback", "boost_verified",
               "pause_on_output_loss")
STR_FIELDS = ("provider", "local_music_dir", "language", "dsp_profile", "audio_output")
AUDIO_BACKENDS = ("mpv", "null")


def _coerce_bool(name: str, value: Any) -> bool:
    """Флаг: bool, 0/1 или строка true/false. ``"false"`` больше не даёт True."""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
    raise _bad_setting(name, value, "true или false")


def _coerce_str(name: str, value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    raise _bad_setting(name, value, "строка")


@dataclass(frozen=True)
class Paths:
    """Каталоги приложения. ``NEUROWAVE_HOME`` подменяет всё дерево (тесты)."""

    config_dir: Path
    data_dir: Path
    cache_dir: Path
    #: XDG_STATE_HOME: журнал. ``None`` — внутри data_dir (старые вызовы).
    state_dir: Path | None = None

    @classmethod
    def resolve(cls, env: Mapping[str, str] | None = None) -> "Paths":
        env = os.environ if env is None else env
        override = env.get("NEUROWAVE_HOME")
        if override:
            root = Path(override).expanduser()
            return cls(root / "config", root / "data", root / "cache", root / "state")

        def xdg(variable: str, default: str) -> Path:
            raw = env.get(variable)
            base = Path(raw).expanduser() if raw else Path.home() / default
            return base

        return cls(
            xdg("XDG_CONFIG_HOME", ".config") / APP_NAME,
            xdg("XDG_DATA_HOME", ".local/share") / APP_NAME,
            xdg("XDG_CACHE_HOME", ".cache") / APP_NAME,
            xdg("XDG_STATE_HOME", ".local/state") / APP_NAME,
        )

    def ensure(self) -> "Paths":
        for directory in (self.config_dir, self.data_dir, self.cache_dir):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        return self

    @property
    def log_dir(self) -> Path:
        return self.state_dir if self.state_dir is not None else self.data_dir / "logs"

    @property
    def settings_file(self) -> Path:
        return self.config_dir / "config.json"

    @property
    def database_file(self) -> Path:
        return self.data_dir / "state.db"

    @property
    def token_file(self) -> Path:
        return self.data_dir / "token"


@dataclass
class Settings:
    volume: int = DEFAULT_VOLUME
    cache_quota_gb: float = DEFAULT_CACHE_QUOTA_GB
    cache_ttl_days: int = DEFAULT_CACHE_TTL_DAYS
    repeat: str = RepeatMode.OFF.value
    shuffle: bool = False
    audio_backend: str = "mpv"
    provider: str = "yandex"
    local_music_dir: str = ""
    reduced_motion: bool = False
    language: str = "ru"
    ai_enabled: bool = False
    autoplay_wave_feedback: bool = True
    #: id выбранного профиля DSP; сами профили живут в audio/dsp_profiles.py.
    dsp_profile: str = "flat"
    #: id аудиовыхода mpv; пусто — авто (системный выбор PipeWire).
    audio_output: str = ""
    #: Пауза, когда выход с музыкой исчез (наушники отключились).
    pause_on_output_loss: bool = True
    #: Пользовательские профили звука, уже проверенные при чтении.
    custom_profiles: list[dict[str, Any]] = field(default_factory=list)
    # Ставится в True только когда в цепи есть проверенный лимитер (PR-04).
    # До этого громкость выше SAFE_VOLUME не применяется.
    boost_verified: bool = False

    def clamp_volume(self, value: int) -> int:
        """Ограничить значение рамками шкалы, сохранив желание пользователя."""
        return max(0, min(MAX_VOLUME, int(value)))

    def effective_volume(self) -> int:
        """Фактическая громкость: без проверенного лимитера — не выше 100 %."""
        limit = MAX_VOLUME if self.boost_verified else SAFE_VOLUME
        return max(0, min(limit, int(self.volume)))

    def volume_limited(self) -> bool:
        """Запрошено больше, чем безопасно применить сейчас."""
        return self.effective_volume() != int(self.volume)

    @property
    def cache_quota_bytes(self) -> int:
        return int(max(0.0, self.cache_quota_gb) * 1024**3)

    @property
    def cache_ttl_seconds(self) -> int:
        return max(0, int(self.cache_ttl_days)) * 24 * 3600

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Settings":
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        settings = cls(**filtered)
        # Проверяем числовые поля сразу: иначе ошибка всплывёт только при
        # первом обращении к свойству (кеш, громкость) и уже с traceback.
        settings.volume = settings.clamp_volume(_coerce_volume(settings.volume))
        # Верх приводим к границе, а не отбрасываем: файл с 5000 ГБ загрузится.
        settings.cache_quota_gb = min(_coerce_quota(settings.cache_quota_gb), MAX_CACHE_QUOTA_GB)
        settings.cache_ttl_days = min(_coerce_ttl(settings.cache_ttl_days), MAX_CACHE_TTL_DAYS)
        settings.repeat = RepeatMode.parse(settings.repeat).value
        for name in BOOL_FIELDS:
            setattr(settings, name, _coerce_bool(name, getattr(settings, name)))
        for name in STR_FIELDS:
            setattr(settings, name, _coerce_str(name, getattr(settings, name)))
        backend = _coerce_str("audio_backend", settings.audio_backend)
        if backend not in AUDIO_BACKENDS:
            raise _bad_setting("audio_backend", backend, " или ".join(AUDIO_BACKENDS))
        settings.audio_backend = backend
        if not settings.provider:
            settings.provider = "yandex"
        if not isinstance(settings.custom_profiles, list):
            raise _bad_setting("custom_profiles", settings.custom_profiles, "список профилей")
        # Ленивый импорт: audio импортирует config (MAX_VOLUME), поэтому
        # обычный импорт на уровне модуля дал бы цикл.
        from .audio.dsp_profiles import AudioProfile, DspError

        # Битые и устаревшие профили отбрасываются по одному: один испорченный
        # JSON не должен уносить остальные настройки.
        valid: list[dict[str, Any]] = []
        for item in settings.custom_profiles or []:
            try:
                valid.append(AudioProfile.from_dict(item).to_dict())
            except (DspError, TypeError, ValueError):
                continue
        settings.custom_profiles = valid
        from .audio.profile_store import ProfileRegistry

        settings.dsp_profile = ProfileRegistry.from_settings(settings).resolve(settings.dsp_profile).id
        return settings


#: Поля, которые окно меняет через ``PlayerService.update_settings``. Список
#: намеренно свой: ядро не импортирует ``ui``; тест следит за совпадением с
#: ``ui.data.settings_model.EDITABLE``.
UPDATABLE_SETTINGS: frozenset[str] = frozenset(
    {
        "reduced_motion",
        "autoplay_wave_feedback",
        "local_music_dir",
        "cache_quota_gb",
        "cache_ttl_days",
        "pause_on_output_loss",
    }
)


def checked_update(settings: Settings, changes: Mapping[str, Any]) -> Settings:
    """Проверить набор изменений на копии и вернуть копию с ними; ``settings`` не меняется.

    Бросает :class:`ConfigError` с русским текстом: неизвестный или нередактируемый
    ключ, значение, которое не принимает ``Settings.from_dict``, отрицательные
    квота и срок кеша (``from_dict`` молча приводит их к нулю).
    """
    for key in changes:
        if key not in UPDATABLE_SETTINGS:
            raise ConfigError(f"Настройку «{key}» нельзя изменить.")
    # Верхнюю границу проверяем на сырых значениях: from_dict приведёт их к ней
    # молча, и ошибка потерялась бы. Нечисловое отдаём from_dict как обычно.
    # Сравниваем после того же приведения, что и в from_dict: числовая строка
    # «5000» тоже не должна молча стать границей. Ошибку типа даст from_dict ниже.
    bounds: tuple[tuple[str, Callable[[Any], float], float, str], ...] = (
        ("cache_quota_gb", _coerce_quota, MAX_CACHE_QUOTA_GB, "не больше 1024 гигабайт"),
        ("cache_ttl_days", _coerce_ttl, MAX_CACHE_TTL_DAYS, "не больше 3650 дней"),
    )
    for key, coerce, limit, expected in bounds:
        if key not in changes:
            continue
        try:
            number = coerce(changes[key])
        except ConfigError:
            continue
        if number > limit:
            raise _bad_setting(key, changes[key], expected)
    data = settings.to_dict()
    data.update(changes)
    try:
        candidate = Settings.from_dict(data)
    except ConfigError:
        raise
    except (TypeError, ValueError, OverflowError) as exc:
        raise ConfigError("Некорректное значение настройки.") from exc
    if candidate.cache_quota_gb < 0:
        raise _bad_setting("cache_quota_gb", candidate.cache_quota_gb, "неотрицательное число гигабайт")
    if candidate.cache_ttl_days < 0:
        raise _bad_setting("cache_ttl_days", candidate.cache_ttl_days, "неотрицательное число дней")
    return candidate


class ConfigStore:
    """Чтение и запись ``config.json`` без частично записанных файлов."""

    def __init__(self, paths: Paths):
        self._paths = paths

    def load(self) -> Settings:
        file = self._paths.settings_file
        if not file.exists():
            return Settings()
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"Не удалось прочитать {file}: {exc}") from exc
        if not isinstance(data, dict):
            raise ConfigError(f"Ожидался объект JSON в {file}")
        try:
            return Settings.from_dict(data)
        except ConfigError as exc:
            raise ConfigError(f"{exc}. Файл: {file}") from exc
        except (TypeError, ValueError, OverflowError) as exc:
            # Некорректный тип не должен доходить до команд как traceback.
            raise ConfigError(f"Некорректные настройки в {file}: {exc}") from exc

    def _unknown_on_disk(self) -> dict[str, Any]:
        """Ключи файла, которых нет в `Settings` (ключ новой версии, ручная пометка).

        Их не трогаем при записи. Нечитаемый файл — пусто: читать из него нечего.
        """
        try:
            raw = json.loads(self._paths.settings_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        known = {f.name for f in fields(Settings)}
        return {key: value for key, value in raw.items() if key not in known}

    def save(self, settings: Settings) -> None:
        self._paths.ensure()
        atomic_write_json(
            self._paths.settings_file, {**self._unknown_on_disk(), **settings.to_dict()}
        )

    def save_changes(
        self, settings: Settings, baseline: Mapping[str, Any], *, strict: bool = True
    ) -> dict[str, Any]:
        """Записать только поля, изменённые относительно ``baseline``.

        Долгая сессия держит снимок настроек с момента старта. Если записать
        его целиком, выбор, сделанный за это время другой командой
        (``neurowave sound --profile``, ``output --set``) или руками в файле,
        молча откатится. Поэтому файл перечитывается, поверх кладутся только
        собственные изменения сессии. Возвращает новый ``baseline``.

        ``strict`` (по умолчанию, D-02): файл, который есть, но не читается или не
        объект JSON, не заменяется молча — :class:`ConfigError`, файл не тронут.
        Явный ``strict=False`` заменяет битый файл целиком.

        Ключи файла, которых нет в `Settings`, сохраняются.
        """
        current = settings.to_dict()
        changed = {key: value for key, value in current.items() if baseline.get(key) != value}
        if not changed:
            return current
        on_disk: dict[str, Any] = {}
        file = self._paths.settings_file
        unreadable = False
        try:
            raw = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
            if isinstance(raw, dict):
                on_disk = raw
            else:
                unreadable = True
        except (OSError, json.JSONDecodeError):
            unreadable = True
        if unreadable and strict:
            # Текст исключения и путь не включаем: в них бывает содержимое файла и имя пользователя.
            raise ConfigError(
                "Файл настроек повреждён и не будет перезаписан: исправьте или удалите config.json. "
                "Изменение действует до выхода из программы."
            )
        # Без strict битый файл заменяем целиком: читать из него нечего.
        try:
            merged = Settings.from_dict({**on_disk, **changed})
        except (ConfigError, TypeError, ValueError, OverflowError):
            merged = settings  # чужое некорректное значение не должно блокировать запись
        self.save(merged)
        return merged.to_dict()


def atomic_write_json(path: Path, data: Mapping[str, Any]) -> None:
    """Записать JSON атомарно, с правами только для владельца."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_name, 0o600)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
