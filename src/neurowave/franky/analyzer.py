"""Bounded streaming analysis. No look-ahead, audio device access, file I/O or Qt."""

from __future__ import annotations

import math

import numpy as np

from .engine import AnalysisFrame, NEVER

RATE = 48000
HOP = 960  # 20 ms of stereo S16LE
CHUNK = HOP * 4
WINDOW = 3072
EDGES = (32, 85, 180, 400, 880, 1900, 4700, 14600)


class Analyzer:
    def __init__(self, generation: int):
        self.generation = generation
        self._data = np.zeros((WINDOW, 2))
        self._window = np.hanning(WINDOW)[:, None] / WINDOW
        self._bins = np.searchsorted(np.fft.rfftfreq(WINDOW, 1 / RATE), EDGES)
        self._peak = np.full(7, 0.004)
        self._baseline = 0.0
        self._last = self._hit = NEVER
        self._armed = True

    def push(self, pcm: bytes, captured_at: float) -> AnalysisFrame:
        """One frame per 960 stereo pairs. The owner carries partial reads between calls."""
        if len(pcm) != CHUNK or not math.isfinite(captured_at) or captured_at <= self._last:
            raise ValueError("Expected 20 ms S16LE stereo and increasing capture time")
        if captured_at - self._last > 0.25:
            self._data.fill(0)
            self._baseline = 0.0
            self._armed = True
            self._peak.fill(0.004)
        self._last = captured_at
        self._data[:-HOP] = self._data[HOP:]
        self._data[-HOP:] = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2) / 32768.0
        spec = np.abs(np.fft.rfft(self._data * self._window, axis=0)) ** 2
        # Sum power, not signed samples: a stereo bass with inverted polarity still counts.
        bands = np.sqrt(np.add.reduceat(spec.sum(axis=1), self._bins)[:-1])
        rms = float(np.linalg.norm(bands))
        low = float(np.linalg.norm(bands[:2]))
        self._peak = np.maximum(np.maximum(0.002, self._peak * 0.993), bands)
        bars = np.clip((bands - 0.00015) / np.maximum(0.09 * rms, self._peak), 0.0, 1.0)
        energy = min(1.0, max(0.0, (20 * math.log10(max(1.0e-8, rms)) + 58.0) / 40.0))
        bass = min(1.0, max(0.0, (20 * math.log10(max(1.0e-8, low)) + 55.0) / 34.0))
        if low < max(0.002, self._baseline * 1.14):
            self._armed = True
        onset = (
            self._armed
            and low > 0.003
            and low > 0.40 * rms
            and low > 1.55 * self._baseline + 0.0015
            and captured_at - self._hit >= 0.25
        )
        if onset:
            self._hit = captured_at
            self._armed = False
        self._baseline += (0.19 if low > self._baseline else 0.135) * (low - self._baseline)
        return AnalysisFrame(self.generation, captured_at, bass, energy, bool(onset), tuple(float(v) for v in bars))
