"""Drop detector v1: the bass comes back on a downbeat after a stretch without it.

For each bar, compare its sub/bass level with the bars before it. A drop candidate needs:
- a clear jump (JUMP_DB or more) over the average of the previous 4 bars, and
- at least MIN_ABSENT_BARS of reduced bass in the run-up (a single bar of bass inside the run-up is tolerated,
  so a fake-out doesn't erase the breakdown before the real drop).

Its score mixes the jump size, how long the bass was gone, whether that run-up is a whole phrase (4/8/16/32
bars), and a fake-drop guard: how many of the next 4 bars keep the bass. A bass hit that falls away within a
bar or two (the UKG fake drop) scores low. Candidates closer than MIN_GAP_BARS keep only the best.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .grid import Bar

JUMP_DB = 6.0
MIN_ABSENT_BARS = 4
MAX_LOOKBACK_BARS = 32
MIN_GAP_BARS = 8
MIN_SCORE = 0.3
IN_BARS, OUT_BARS = 8, 16


@dataclass(frozen=True)
class Drop:
    bar: int
    time: float
    bpm: float
    score: float
    in_bar: int
    out_bar: int
    absent_bars: int
    jump_db: float


def _absent_run(low: np.ndarray, i: int, level: float) -> int:
    """Bars of reduced bass right before bar i, allowing one interruption of a single bar."""
    n, skipped, j = 0, False, i - 1
    while j >= 0 and n < MAX_LOOKBACK_BARS:
        if low[j] < level - JUMP_DB:
            n += 1
        elif not skipped and j - 1 >= 0 and low[j - 1] < level - JUMP_DB:
            skipped = True
        else:
            break
        j -= 1
    return n


def find_drops(bars: list[Bar], feats: dict[str, np.ndarray]) -> list[Drop]:
    low = np.asarray(feats["low_db"], dtype=float)
    n = len(low)
    cands: list[Drop] = []
    for i in range(MIN_ABSENT_BARS, n):
        before = float(low[i - 4 : i].mean())
        jump = float(low[i] - before)
        if jump < JUMP_DB:
            continue
        absent = _absent_run(low, i, low[i])
        if absent < MIN_ABSENT_BARS:
            continue
        ahead = low[i : min(n, i + 4)]
        sustain = float(np.mean(ahead >= low[i] - JUMP_DB))
        jump_s = min(1.0, (jump - JUMP_DB) / 18.0 + 0.4)
        absent_s = min(1.0, absent / 16.0)
        phrase_s = 1.0 if absent in (4, 8, 16, 32) else 0.5
        score = sustain**2 * (0.5 * jump_s + 0.3 * absent_s + 0.2 * phrase_s)
        if score < MIN_SCORE:
            continue
        cands.append(
            Drop(
                bar=i,
                time=bars[i].start,
                bpm=bars[i].bpm,
                score=round(score, 3),
                in_bar=max(0, i - IN_BARS),
                out_bar=min(n, i + OUT_BARS),
                absent_bars=absent,
                jump_db=round(jump, 1),
            )
        )

    kept: list[Drop] = []
    for d in sorted(cands, key=lambda d: -d.score):
        if all(abs(d.bar - k.bar) >= MIN_GAP_BARS for k in kept):
            kept.append(d)
    return sorted(kept, key=lambda d: d.bar)
