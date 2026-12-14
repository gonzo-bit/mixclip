"""Stop finder: the music cuts out mid-set and comes back. Rewinds, DJ stops and hard cuts to the next track all
look like this, and they are often the best moments of a set; the finder can't tell them apart, so each one is a
"stop, check it" moment for a person to judge by ear.

Measured on a real set (2026-12-09): the set's audio is the mixer's own recording, so a stop falls to near silence
(-40 to -57 dB against music at about -20 dB) and no crowd noise fills it. Tracks also carry their own short holes
(0.15-0.3 s, often every bar), which the minimum length rules out.

How: loudness every 50 ms; a frame is "stopped" when it sits STOP_DB or more below the median of the 16 s around
it. Stopped runs separated by less than FLICKER_S merge (a scratchy stop flickers). A run of MIN_LEN_S to MAX_LEN_S
is a stop. Stops closer than CLUSTER_S are one moment (a stutter, stop-start-stop). A stop that ends within a bar of
a found drop is that drop's own build-up silence, so it is left to the drop.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import median_filter

from .drops import IN_BARS, OUT_BARS
from .features import loudness_envelope
from .grid import Bar

HOP_S = 0.05
CONTEXT_S = 16.0
STOP_DB = 15.0
FLICKER_S = 0.3
MIN_LEN_S = 0.5
MAX_LEN_S = 6.0
CLUSTER_S = 4.0


@dataclass(frozen=True)
class Stop:
    bar: int
    time: float
    bpm: float
    score: float
    in_bar: int
    out_bar: int
    length: float
    depth_db: float


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def find_stops(wav: Path, bars: list[Bar], drop_bars=()) -> list[Stop]:
    if not bars:
        return []
    level = loudness_envelope(wav, HOP_S)
    if len(level) == 0:
        return []
    dip = median_filter(level, size=max(1, int(CONTEXT_S / HOP_S)), mode="nearest") - level

    merged: list[list[int]] = []
    for a, b in _runs(dip >= STOP_DB):
        if merged and (a - merged[-1][1]) * HOP_S < FLICKER_S:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    runs = [(a, b) for a, b in merged if MIN_LEN_S <= (b - a) * HOP_S <= MAX_LEN_S]

    clusters: list[list[tuple[int, int]]] = []
    for r in runs:
        if clusters and (r[0] - clusters[-1][-1][1]) * HOP_S < CLUSTER_S:
            clusters[-1].append(r)
        else:
            clusters.append([r])

    starts = [b.start for b in bars]
    drop_starts = [bars[i].start for i in drop_bars if 0 <= i < len(bars)]
    out: list[Stop] = []
    for c in clusters:
        a, b = c[0]
        t, end = a * HOP_S, c[-1][1] * HOP_S
        i = max(0, min(len(bars) - 1, bisect_right(starts, t) - 1))
        if any(ds - (bars[i].end - bars[i].start) <= end <= ds + 0.25 for ds in drop_starts):
            continue
        length = max((y - x) * HOP_S for x, y in c)
        depth = float(max(dip[x:y].max() for x, y in c))
        score = 0.6 * min(1.0, length / 2.0) + 0.4 * min(1.0, (depth - STOP_DB) / 30.0)
        out.append(Stop(bar=i, time=round(t, 3), bpm=bars[i].bpm, score=round(score, 3),
                        in_bar=max(0, i - IN_BARS), out_bar=min(len(bars), i + OUT_BARS),
                        length=round(length, 2), depth_db=round(depth, 1)))
    return out
