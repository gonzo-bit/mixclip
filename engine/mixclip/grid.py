"""The beat grid: cleaning the tracker's beats and bar lines, bars from them, and the half/double-time tempo fix.

The tracker's beats are mostly right, but its bar starts are not: on a real 66-minute set 542 of 2,434 "bars" held
only 1 to 3 beats, which made clips cut on them come out short. So the beats are tidied first (a stray extra beat
removed, a missed one filled in), then bar lines are laid every 4 beats. The tracker's own bar starts only decide where
the count begins, and move it when most of them agree on a new place (a real shift after a transition).

Beat trackers often hear drum & bass at half speed (87 instead of 174 BPM) or a halftime groove at double speed.
Club music (house, UKG, 140, DNB, jungle, breaks) mostly sits between about 120 and 180 BPM, so each 16-bar section is checked against that range
and its grid doubled or halved when that brings it inside. A section that no factor fixes is flagged, not changed.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

LO_BPM = 120.0
HI_BPM = 180.0
SECTION_BARS = 16


@dataclass(frozen=True)
class Bar:
    index: int
    start: float
    end: float
    bpm: float


def bars_from_grid(beats: np.ndarray, downbeats: np.ndarray) -> list[Bar]:
    beats = np.asarray(beats, dtype=float)
    downbeats = np.asarray(downbeats, dtype=float)
    out = []
    for i, (start, end) in enumerate(zip(downbeats[:-1], downbeats[1:])):
        inside = beats[(beats >= start - 1e-6) & (beats <= end + 1e-6)]
        if len(inside) >= 2:
            bpm = 60.0 / float(np.median(np.diff(inside)))
        else:
            bpm = 240.0 / (end - start)
        out.append(Bar(i, float(start), float(end), bpm))
    return out


def _local_gaps(beats: np.ndarray, half: int = 128) -> np.ndarray:
    # about a minute either side, so a stretch where the tracker went wrong can't set its own standard
    gaps = np.diff(beats)
    return np.array([np.median(gaps[max(0, i - half) : i + half + 1]) for i in range(len(gaps))])


def clean_beats(beats: np.ndarray, tol: float = 0.3) -> np.ndarray:
    """Remove stray extra beats and fill in missed ones, judged against the local beat length.

    A gap under 0.7 of the local beat is an extra beat: whichever of its two beats leaves a normal gap when removed goes.
    A gap of a whole number of local beats (within tol) gets the missing beats spread evenly. So does any gap of 8 beats
    or more (a breakdown the tracker heard no beats in), where spreading them evenly is off by a few percent at most.
    A gradual tempo change stays inside both limits and is left alone.
    """
    b = np.asarray(beats, dtype=float)
    if len(b) < 4:
        return b
    loc = _local_gaps(b)
    out = [b[0]]
    i = 1
    while i < len(b):
        g, lg = b[i] - out[-1], loc[min(i - 1, len(loc) - 1)]
        if g < 0.7 * lg and i + 1 < len(b):
            # one of the two is extra: keep the one closer to where the beat before them says the beat should be
            expected = out[-2] + lg if len(out) >= 2 else out[-1]
            prev_ok = len(out) >= 2 and abs((b[i] - out[-2]) / lg - 1) < tol
            this_ok = abs((b[i + 1] - out[-1]) / lg - 1) < tol
            prefer_this = abs(b[i] - expected) < abs(out[-1] - expected)
            if prev_ok and (prefer_this or not this_ok):
                out[-1] = b[i]
                i += 1
                continue
            if this_ok:
                i += 1
                continue
        out.append(b[i])
        i += 1
    b = np.array(out)
    loc = _local_gaps(b)
    filled = [b[0]]
    for k in range(1, len(b)):
        g, lg = b[k] - b[k - 1], loc[k - 1]
        n = int(round(g / lg))
        if n >= 8 or (n >= 2 and abs(g / lg - n) < tol):
            filled.extend(b[k - 1] + g * np.arange(1, n) / n)
        filled.append(b[k])
    return np.array(filled)


def regular_downbeats(beats: np.ndarray, downbeats: np.ndarray, beats_per_bar: int = 4, window_bars: int = 8) -> np.ndarray:
    """Bar lines every 4 beats, starting at the tracker's first bar start.

    Stray or missing bar starts from the tracker are ignored. The count only moves when the next bar line is not one the
    tracker marked and, over the next 8 bars, the tracker's bar starts agree on another place clearly (at least 3 of them,
    2 more than agree with the current count). The one bar at such a shift gets 3, 5 or 6 beats.
    """
    beats = np.asarray(beats, dtype=float)
    downbeats = np.asarray(downbeats, dtype=float)
    n = beats_per_bar
    if len(downbeats) == 0 or len(beats) <= n:
        return downbeats
    gaps = np.diff(beats)
    marked = set()
    for t in downbeats:
        j = int(np.argmin(np.abs(beats - t)))
        if abs(beats[j] - t) < 0.35 * gaps[min(j, len(gaps) - 1)]:
            marked.add(j)
    if not marked:
        return downbeats
    marked_sorted = np.array(sorted(marked))
    i = int(marked_sorted[0])
    out = [i]
    while True:
        nxt = i + n
        if nxt not in marked:
            ahead = marked_sorted[(marked_sorted > i) & (marked_sorted <= i + n * window_bars)]
            votes = np.bincount((ahead - i) % n, minlength=n)
            p = int(np.argmax(votes))
            if p != 0 and votes[p] >= 3 and votes[p] >= votes[0] + 2:
                nxt = i + (p if p == n - 1 else n + p)
        if nxt >= len(beats):
            break
        out.append(nxt)
        i = nxt
    return beats[out]


def _factor(bpm: float, lo: float, hi: float) -> float | None:
    if lo <= bpm <= hi:
        return 1.0
    if lo <= bpm * 2 <= hi:
        return 2.0
    if lo <= bpm / 2 <= hi:
        return 0.5
    return None


def _midpoints_added(times: np.ndarray) -> np.ndarray:
    if len(times) < 2:
        return times
    mids = (times[:-1] + times[1:]) / 2
    return np.sort(np.concatenate([times, mids]))


def normalize_tempo(
    beats: np.ndarray,
    downbeats: np.ndarray,
    lo: float = LO_BPM,
    hi: float = HI_BPM,
    section_bars: int = SECTION_BARS,
) -> tuple[np.ndarray, np.ndarray, list[bool]]:
    """Return (beats, downbeats, flags) with each section's tempo brought into [lo, hi].

    flags has one entry per bar of the returned grid: True where the tempo could not be brought into range.
    """
    beats = np.asarray(beats, dtype=float)
    downbeats = np.asarray(downbeats, dtype=float)
    if len(downbeats) < 2:
        return beats, downbeats, []

    bars = bars_from_grid(beats, downbeats)
    new_beats: list[np.ndarray] = [beats[beats < downbeats[0] - 1e-6]]
    new_downbeats: list[np.ndarray] = []
    flags: list[bool] = []

    for s in range(0, len(bars), section_bars):
        section = bars[s : s + section_bars]
        t0, t1 = section[0].start, section[-1].end
        last = s + section_bars >= len(bars)
        bpm = float(np.median([b.bpm for b in section]))
        factor = _factor(bpm, lo, hi)

        sec_beats = beats[(beats >= t0 - 1e-6) & (beats <= t1 + 1e-6)]
        sec_down = downbeats[(downbeats >= t0 - 1e-6) & (downbeats <= t1 + 1e-6)]
        if factor == 2.0:
            sec_beats, sec_down = _midpoints_added(sec_beats), _midpoints_added(sec_down)
        elif factor == 0.5:
            sec_beats, sec_down = sec_beats[::2], sec_down[::2]

        keep = (lambda t: t <= t1 + 1e-6) if last else (lambda t: t < t1 - 1e-6)
        sec_beats = sec_beats[keep(sec_beats)]
        sec_down = sec_down[keep(sec_down)]
        new_beats.append(sec_beats)
        new_downbeats.append(sec_down)
        n_bars = len(sec_down) - (1 if last else 0)
        flags.extend([factor is None] * n_bars)

    new_beats.append(beats[beats > downbeats[-1] + 1e-6])
    return np.concatenate(new_beats), np.concatenate(new_downbeats), flags
