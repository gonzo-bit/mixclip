"""Where the video cuts from one camera to another, so the 9:16 frame can jump with the cut instead of sliding through it.

Each frame of the review copy, tiny and grey, is compared with the ones around it by its pattern, not its brightness, so
club lights changing colour don't look like a cut. A cut is a sudden change that stays: the picture just after differs
from the picture just before. A strobe or a white flash is sudden too, but the same picture is back right after it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

W, H = 96, 54
SUDDEN = 0.7      # how different two neighbouring frames must be (0 the same picture, 1 unrelated)
STAYS = 0.6       # and how different the pictures either side of it
SIDE = 4          # frames compared either side
FLAT = 4.0        # a picture with less contrast than this (of 255) is black, or a plain colour: nothing to compare
MIN_GAP_S = 0.4   # two cuts closer than this are one


def cut_frames(x: np.ndarray, fps: float) -> list[int]:
    """Grey frames (n, height, width) -> the index of each new shot's first frame."""
    if len(x) < 3:
        return []
    x = x.reshape(len(x), -1).astype(np.float32)
    spread = x.std(1)
    z = (x - x.mean(1, keepdims=True)) / (spread[:, None] + 1e-3)
    d = 1 - (z[1:] * z[:-1]).mean(1)
    out: list[int] = []
    for i in np.where(d > SUDDEN)[0] + 1:
        before, after = z[max(0, i - SIDE):i], z[i:i + SIDE]
        if max(np.median(spread[max(0, i - SIDE):i]), np.median(spread[i:i + SIDE])) < FLAT:   # noise in the dark
            continue
        if (1 - (before @ after.T) / z.shape[1]).min() < STAYS:   # any frame before looks like any frame after: a flash
            continue
        if not out or i - out[-1] >= MIN_GAP_S * fps:
            out.append(int(i))
    return out


def find_cuts(video: Path, start: float, end: float, ffmpeg: str = "ffmpeg") -> list[float]:
    """The set times of the camera cuts between start and end; [] if the video can't be read (a guess isn't needed)."""
    fps = 30.0
    try:
        raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(video),
                              "-an", "-vf", f"fps={fps:g},scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
                             capture_output=True, check=True, timeout=120).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    x = np.frombuffer(raw[: len(raw) // (W * H) * (W * H)], np.uint8).reshape(-1, H, W)
    return [round(start + i / fps, 3) for i in cut_frames(x, fps)]
