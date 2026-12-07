"""Выбор аудиовыхода: проверка по списку mpv, откат при отказе, синхронизация."""

from __future__ import annotations

from typing import Callable

from ..audio.backend import AudioBackend
from ..audio.devices import AudioOutput, build_outputs, classify, probe_default_sink, probe_sinks
from ..config import Settings
from ..errors import PlayerError
from ..events import OutputChanged, PlayerEvent


class OutputManager:
    """Аудиовыходы плеера. Замок не держит: его берёт вызывающий `PlayerService`."""

    def __init__(
        self,
        backend: AudioBackend,
        settings: Settings,
        emit: Callable[[PlayerEvent], None],
    ) -> None:
        self._backend = backend
        self._settings = settings
        self._emit = emit

    def outputs(self) -> list[AudioOutput]:
        """Выходы с типами и кодеками; без запущенного mpv — только настройка."""
        running = bool(getattr(self._backend, "is_running", False))
        devices = self._backend.audio_devices() if running else []
        current = self._backend.audio_device() if running else None
        return build_outputs(
            devices, probe_sinks(), current or (self._settings.audio_output or None), probe_default_sink()
        )

    def set_output(self, device_id: str) -> AudioOutput:
        """Выбрать выход. Несуществующий id отвергается до отправки в mpv.

        mpv молча принимает любой id и продолжает играть «в никуда», поэтому
        проверка по списку обязательна — иначе пользователь думает, что звук
        переключился.
        """
        device_id = (device_id or "auto").strip()
        running = bool(getattr(self._backend, "is_running", False))
        available = self._backend.audio_devices() if running else []
        known = {str(item.get("name")) for item in available if isinstance(item, dict)}
        if known and device_id not in known:
            options = ", ".join(sorted(known))
            raise PlayerError(f"Нет такого аудиовыхода: {device_id}. Доступны: {options}")
        previous = self._settings.audio_output
        self._settings.audio_output = device_id
        if not running:
            return AudioOutput(id=device_id, name=device_id, kind=classify(device_id), current=True)
        try:
            self._backend.set_audio_device(device_id)
            actual = self._backend.audio_device()
            if actual is not None and actual != device_id:
                raise PlayerError(f"mpv оставил другой выход: {actual}")
        except PlayerError:
            self._settings.audio_output = previous
            if previous:
                try:
                    self._backend.set_audio_device(previous)
                except PlayerError:
                    pass
            raise
        chosen = next((item for item in self.outputs() if item.id == device_id), None)
        output = chosen or AudioOutput(id=device_id, name=device_id, kind=classify(device_id), current=True)
        self._emit(OutputChanged(output=output.to_dict()))
        return output

    def sync(self) -> None:
        """Применить сохранённый выход. Исчезнувшее устройство не ломает звук."""
        desired = (self._settings.audio_output or "").strip()
        if not desired or desired == "auto":
            return
        if self._backend.audio_device() == desired:
            return
        known = {str(item.get("name")) for item in self._backend.audio_devices() if isinstance(item, dict)}
        if desired not in known:
            return
        try:
            self._backend.set_audio_device(desired)
        except PlayerError:
            pass
