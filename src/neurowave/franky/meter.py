"""Спектр и уровни PCM для Sound Lab. Это измерение, а не нормированные полосы Франки.

Точка измерения: поток своего mpv после DSP и громкости плеера, до громкости
устройства. Звуковой сервер отдаёт его как стерео S16, 48 кГц.

* Ноль шкалы: |отсчёт| = 1,0. RMS полномасштабного синуса равен −3,01 dBFS.
* Пик берётся по отсчётам (sample peak). Это не true peak: между отсчётами
  сигнал может быть выше. RMS не взвешен по частоте, это не LUFS.
* Окно Ханна: чистый тон занимает около четырёх бинов, поэтому тоны ближе
  ~23 Гц не различаются, а внизу шкалы один тон виден в соседних полосах.
"""

from __future__ import annotations

from collections import deque

import numpy as np

from .analyzer import CHUNK, HOP
from .levels import BAND_BINS, WINDOW, LevelFrame, dbfs

#: Спектр считается через шаг: 25 раз в секунду экрану хватает.
STRIDE = 2
#: RMS усредняется по 300 мс (15 шагов по 20 мс).
RMS_HOPS = 15


class Meter:
    """Принимает блоки по 20 мс, на каждый второй возвращает :class:`LevelFrame`.

    Первый замер готов через 180 мс.
    """

    def __init__(self, generation: int):
        self.generation = generation
        self._data = np.zeros((WINDOW, 2))
        window = np.hanning(WINDOW + 1)[:-1]
        self._window = window[:, None]
        # Односторонний спектр (×2), энергия окна, среднее L и R (÷2).
        self._scale = 1.0 / (WINDOW * float(np.sum(window**2)))
        self._squares: deque[np.ndarray] = deque(maxlen=RMS_HOPS)
        self._peak = np.zeros(2)
        self._hops = 0

    def push(self, pcm: bytes, captured_at: float) -> LevelFrame | None:
        if len(pcm) != CHUNK:
            raise ValueError("Ожидались 20 мс стерео S16LE")
        block = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2) / 32768.0
        self._data[:-HOP] = self._data[HOP:]
        self._data[-HOP:] = block
        self._squares.append(np.mean(block**2, axis=0))
        self._peak = np.maximum(self._peak, np.max(np.abs(block), axis=0))
        self._hops += 1
        # Пока окно не заполнено, уровни полос были бы занижены: такие кадры не выдаются.
        if self._hops % STRIDE or self._hops * HOP < WINDOW:
            return None
        spectrum = np.fft.rfft(self._data * self._window, axis=0)
        # Складываются мощности каналов, а не отсчёты: противофаза не гасится.
        power = (spectrum.real**2 + spectrum.imag**2).sum(axis=1) * self._scale
        bands = np.add.reduceat(power, BAND_BINS)[:-1]
        rms = np.mean(np.stack(self._squares), axis=0)
        peak, self._peak = self._peak**2, np.zeros(2)
        return LevelFrame(
            self.generation,
            captured_at,
            tuple(dbfs(v) for v in bands.tolist()),
            (dbfs(float(peak[0])), dbfs(float(peak[1]))),
            (dbfs(float(rms[0])), dbfs(float(rms[1]))),
        )
