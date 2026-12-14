"""Crowd moments from the video: hands going up, from the people scan (people.json).

A filmed set's sound is usually the mixer's recording, so the crowd can't be heard (measured 2026-12-09); the picture is the only
clue. A crowd moment is a stretch where, averaged over three seconds, enough people in shot have a hand above their
head. It becomes a moment of its own only away from the sound's moments (a drop with hands up is already a drop), and
it is always marked as found from the video alone: club lights and a moving camera fool any picture-based finder.
Every moment also gets the crowd level during its clip (its peak of hands up), shown on the screen as a clue.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

WINDOW_S = 3.0
MIN_HANDS = 1.5      # averaged over the window
MERGE_S = 20.0       # hands up again within this is the same moment
NEAR_S = 12.0        # this close to a moment the sound found, it belongs to that moment
FULL_SCORE = 6.0     # this many hands up (averaged) scores 1
BARS_BEFORE, BARS_AFTER = 8, 8


@dataclass(frozen=True)
class Crowd:
    bar: int
    time: float
    bpm: float
    score: float
    in_bar: int
    out_bar: int
    hands: float
    visual_only: bool = True


def _curve(people: dict) -> tuple[np.ndarray, np.ndarray]:
    ts = np.array([s["t"] for s in people["samples"]], dtype=float)
    hands = np.array([sum(p[6] for p in s["p"]) for s in people["samples"]], dtype=float)
    k = max(1, int(round(WINDOW_S * people["fps"])))
    if len(hands) == 0:
        return ts, hands
    pad = np.pad(hands, (k // 2, k - 1 - k // 2), mode="edge")
    return ts, np.convolve(pad, np.ones(k) / k, mode="valid")


def crowd_level(people: dict, start: float, end: float) -> float:
    ts, level = _curve(people)
    inside = level[(ts >= start) & (ts <= end)]
    return round(float(inside.max()), 1) if inside.size else 0.0


def find_crowd(people: dict, bars: list, others: list[float], min_hands: float = MIN_HANDS) -> list[Crowd]:
    ts, level = _curve(people)
    above = np.flatnonzero(level >= min_hands)
    if above.size == 0 or not bars:
        return []
    groups, cur = [], [above[0]]
    for i in above[1:]:
        if ts[i] - ts[cur[-1]] < MERGE_S:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
    groups.append(cur)
    starts = np.array([b.start for b in bars])
    out = []
    for g in groups:
        peak = g[int(np.argmax(level[g]))]
        tp = float(ts[peak])
        if any(abs(tp - o) < NEAR_S for o in others):
            continue
        if not bars[0].start <= tp < bars[-1].end:  # no bars to cut on (before the music or after it ends)
            continue
        bar = max(0, int(np.searchsorted(starts, tp, side="right")) - 1)
        out.append(Crowd(bar=bar, time=float(bars[bar].start), bpm=float(bars[bar].bpm),
                         score=round(min(1.0, float(level[peak]) / FULL_SCORE), 2),
                         in_bar=max(0, bar - BARS_BEFORE), out_bar=min(len(bars), bar + BARS_AFTER),
                         hands=round(float(level[peak]), 1)))
    return out
