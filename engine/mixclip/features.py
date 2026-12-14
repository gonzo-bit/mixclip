"""Per-bar sound measurements: how much sub/bass, overall level and top end each bar has.

Each bar is read from the WAV on its own (the whole set never sits in memory) and measured with Welch's
method, then summed into bands. Levels are in dB so jumps compare the way ears hear them.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import welch

from .grid import Bar

BANDS = {"low_db": (20.0, 120.0), "high_db": (4000.0, 16000.0)}
FLOOR = 1e-12


def _db(x: float) -> float:
    return 10.0 * np.log10(max(x, FLOOR))


def loudness_envelope(wav: Path, hop_s: float) -> np.ndarray:
    """Overall loudness (dB) of every hop_s slice of the WAV, read in chunks so a whole set never sits in memory."""
    out: list[np.ndarray] = []
    with sf.SoundFile(str(wav)) as f:
        hop = max(1, int(round(f.samplerate * hop_s)))
        while True:
            x = f.read(hop * 2000, dtype="float32", always_2d=True)
            if not len(x):
                break
            x = x.mean(axis=1).astype(np.float64)
            n = len(x) // hop
            if n:
                out.append(10.0 * np.log10(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + FLOOR))
    return np.concatenate(out) if out else np.zeros(0)


def bar_features(wav: Path, bars: list[Bar]) -> dict[str, np.ndarray]:
    out: dict[str, list[float]] = {"low_db": [], "full_db": [], "high_db": []}
    with sf.SoundFile(str(wav)) as f:
        sr = f.samplerate
        for bar in bars:
            start = max(0, int(round(bar.start * sr)))
            f.seek(min(start, f.frames))
            frames = max(0, int(round(bar.end * sr)) - start)
            chunk = f.read(frames, dtype="float32", always_2d=True).mean(axis=1)
            if len(chunk) < 256:
                for k in out:
                    out[k].append(_db(0.0))
                continue
            freqs, psd = welch(chunk, fs=sr, nperseg=min(4096, len(chunk)))
            df = freqs[1] - freqs[0]
            for key, (lo, hi) in BANDS.items():
                band = (freqs >= lo) & (freqs < min(hi, sr / 2))
                out[key].append(_db(float(psd[band].sum() * df)))
            out["full_db"].append(_db(float(np.mean(chunk.astype(np.float64) ** 2))))
    return {k: np.asarray(v) for k, v in out.items()}
