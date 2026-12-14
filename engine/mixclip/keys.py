"""Key guess per 30 s window (Krumhansl-Schmuckler on harmonic chroma), with Camelot codes.
Moved here from experiments/key_probe.py. A guess, shown as one: prepare.py saves the rows as key.json."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np
import soundfile as sf

WIN = 30
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
CAM_MAJ = {0: "8B", 7: "9B", 2: "10B", 9: "11B", 4: "12B", 11: "1B", 6: "2B", 1: "3B", 8: "4B", 3: "5B", 10: "6B", 5: "7B"}
CAM_MIN = {9: "8A", 4: "9A", 11: "10A", 6: "11A", 1: "12A", 8: "1A", 3: "2A", 10: "3A", 5: "4A", 0: "5A", 7: "6A", 2: "7A"}


def key_of(chroma_mean: np.ndarray) -> tuple[str, str, float]:
    best = None
    for tonic in range(12):
        for mode, prof in (("maj", MAJ), ("min", MIN)):
            r = np.corrcoef(chroma_mean, np.roll(prof, tonic))[0, 1]
            if best is None or r > best[0]:
                best = (r, tonic, mode)
    r, tonic, mode = best
    return NAMES[tonic] + ("m" if mode == "min" else ""), (CAM_MIN if mode == "min" else CAM_MAJ)[tonic], float(r)


def estimate_keys(wav: Path, on_progress: Callable[[float], None] | None = None,
                  should_cancel: Callable[[], bool] = lambda: False) -> list[dict] | None:
    import librosa

    info = sf.info(str(wav))
    sr0, dur = info.samplerate, info.frames / info.samplerate
    starts = [t for t in range(0, int(dur), WIN) if t + WIN <= dur]
    rows = []
    for i, t in enumerate(starts):
        if should_cancel():
            return None
        y, _ = sf.read(str(wav), start=int(t * sr0), frames=int(WIN * sr0), dtype="float32")
        y = librosa.resample(y.mean(axis=1) if y.ndim == 2 else y, orig_sr=sr0, target_sr=22050)
        ch = librosa.feature.chroma_cqt(y=librosa.effects.harmonic(y, margin=4), sr=22050)
        name, cam, r = key_of(ch.mean(axis=1))
        rows.append({"t": t, "key": name, "camelot": cam, "r": round(r, 3)})
        if on_progress:
            on_progress((i + 1) / len(starts))
    return rows
