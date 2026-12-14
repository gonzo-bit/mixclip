"""Generated test tracks with known structure: which bars have bass is set exactly, so tests know the answer."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 22050


def make_track(
    bpm: float,
    bass_bars: list[bool],
    kick_bars: list[bool] | None = None,
    sr: int = SR,
    seed: int = 0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (audio, beats, downbeats). bass_bars[i] says whether bar i has sub bass; kicks follow kick_bars
    (default: same as bass_bars). Hats and a mid pad play throughout, so a breakdown is never silent."""
    rng = np.random.default_rng(seed)
    kick_bars = bass_bars if kick_bars is None else kick_bars
    n_bars = len(bass_bars)
    beat = 60.0 / bpm
    bar = 4 * beat
    total = int(np.ceil((n_bars * bar + 0.5) * sr))
    t = np.arange(total) / sr
    audio = np.zeros(total)

    audio += 0.05 * np.sin(2 * np.pi * 330 * t) + 0.04 * np.sin(2 * np.pi * 495 * t)  # pad
    for i in range(n_bars * 8):  # 8th-note hats
        s = int(i * beat / 2 * sr)
        n = int(0.03 * sr)
        audio[s : s + n] += 0.08 * rng.standard_normal(min(n, total - s)) * np.exp(-np.arange(min(n, total - s)) / (0.01 * sr))

    sub = 0.5 * np.sin(2 * np.pi * 50 * t)
    for b in range(n_bars):
        s, e = int(b * bar * sr), int((b + 1) * bar * sr)
        if bass_bars[b]:
            audio[s:e] += sub[s:e]
        if kick_bars[b]:
            for k in range(4):
                ks = int((b * bar + k * beat) * sr)
                kn = int(0.15 * sr)
                kt = np.arange(kn) / sr
                audio[ks : ks + kn] += 0.8 * np.sin(2 * np.pi * (40 + 60 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 12)

    beats = beat * np.arange(n_bars * 4 + 1)
    return audio.astype(np.float32), beats, beats[::4]


def write(path: Path, audio: np.ndarray, sr: int = SR) -> Path:
    sf.write(path, np.stack([audio, audio], axis=1), sr)
    return path


def pattern(*runs: tuple[int, bool]) -> list[bool]:
    """pattern((16, True), (16, False), (24, True)) -> 16 bars with bass, 16 without, 24 with."""
    out: list[bool] = []
    for n, v in runs:
        out += [v] * n
    return out
