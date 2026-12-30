"""Follow the DJ: turn the people scan into a few keyframes for the 9:16 frame, the way a camera operator would.

  * Who: every look at the clip is weighed together. Each look says where people are (bigger and surer counts more;
    people under a third of the frame tall, a crowd shot, don't count). The frame's path is the one that keeps the most
    people-weight in the middle of the frame while paying for every move (a Viterbi path over positions), so someone
    who walks in for a second, or a look where the DJ isn't found, can't pull the frame across. Nobody in view: it holds.
  * How much: the path is smoothed over two seconds. If the DJ stays within the comfortable middle of the 9:16 window
    for the whole clip, it is one still frame. Otherwise it is cut down to the few keyframes that keep them there, at
    least two seconds apart.
  * Camera cuts: a set filmed with several cameras is followed shot by shot. The frame jumps on the cut (two keyframes
    a hundredth of a second apart, between the last frame of one shot and the first of the next); a shot with nobody
    close enough, a crowd shot, is framed in the middle.
  * Between keyframes the frame eases in and out (smoothstep): starts gently, settles gently, never overshoots.

Keyframes are [set time in seconds, crop position 0..1], the same crop position the screen and the export use.
Tuned 2026-12-10 on a real set's drop, where a frame-by-frame pick jumped between the DJ and the people beside
him (27 keyframes for 42 s).
"""

from __future__ import annotations

import numpy as np

CROP_W = (9 / 16) / (16 / 9)   # a full-height 9:16 window is this fraction of a 16:9 frame's width
MIN_H = 0.3                    # a person shorter than this (fraction of frame height) is too far away to follow
MIN_SCORE = 0.45
BINS = 81                      # positions the path can take, 0..1
SPREAD = 0.05                  # how far a person's weight reaches either side of them (crop units)
FOLLOW_STYLES = {               # cost of moving the whole width between two looks; a look's weight is at most 1
    "calm": 16.0,                # measured on a real set: ~2.4 moves a minute, half the clips one still frame
    "close": 6.0,                # ~9 moves a minute, the main person in shot more often
}
SMOOTH_S = 2.0
STILL = 0.26                   # within this overall the DJ stays in the middle 60% of the 9:16 window: one still frame
SIMPLIFY = 0.12                # keyframes keep the DJ within about a quarter of the window from its middle
MIN_GAP_S = 2.0
SHOT_MIN_S = 0.3               # a cut this close to the clip's ends doesn't matter
SAME_FRAME = 0.05              # shots framed this alike are one still frame


def to_crop_x(cx: float, w: float = CROP_W) -> float:
    return float(min(1.0, max(0.0, (cx - w / 2) / (1 - w))))


def _evidence(people: dict, start: float, end: float) -> tuple[np.ndarray, np.ndarray]:
    grid = np.linspace(0.0, 1.0, BINS)
    ts, rows = [], []
    for s in people["samples"]:
        if not start <= s["t"] <= end:
            continue
        e = np.zeros(BINS)
        for p in s["p"]:  # each person's weight is their size times how sure the model is: a far-off one counts less
            h = p[3] - p[1]
            if h >= MIN_H and p[4] >= MIN_SCORE:
                e = np.maximum(e, h * p[4] * np.exp(-((grid - to_crop_x(p[5])) ** 2) / (2 * SPREAD ** 2)))
        ts.append(s["t"])
        rows.append(e)
    return np.asarray(ts), np.asarray(rows)


def _best_path(ev: np.ndarray, move_cost: float) -> np.ndarray:
    grid = np.linspace(0.0, 1.0, BINS)
    move = move_cost * np.abs(grid[:, None] - grid[None, :])
    score = ev[0].copy()
    back = np.zeros(ev.shape, dtype=int)
    for t in range(1, len(ev)):
        cand = score[None, :] - move
        back[t] = np.argmax(cand, axis=1)
        score = cand[np.arange(BINS), back[t]] + ev[t]
    idx = [int(np.argmax(score))]
    for t in range(len(ev) - 1, 0, -1):
        idx.append(int(back[t][idx[-1]]))
    return grid[np.asarray(idx[::-1])]


def _rdp(ts: np.ndarray, xs: np.ndarray, tol: float) -> list[int]:
    keep = {0, len(ts) - 1}
    stack = [(0, len(ts) - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        line = xs[a] + (xs[b] - xs[a]) * (ts[a + 1:b] - ts[a]) / (ts[b] - ts[a])
        dev = np.abs(xs[a + 1:b] - line)
        i = int(np.argmax(dev))
        if dev[i] > tol:
            keep.add(a + 1 + i)
            stack += [(a, a + 1 + i), (a + 1 + i, b)]
    return sorted(keep)


def follow_path(people: dict, start: float, end: float, style: str = "calm", cuts=()) -> list[list[float]]:
    edges = [start, *sorted(c for c in cuts if start + SHOT_MIN_S <= c <= end - SHOT_MIN_S), end]
    if len(edges) == 2:
        return _shot_path(people, start, end, style)
    shots = [_shot_path(people, a, b - (0 if b == end else 1e-6), style) for a, b in zip(edges, edges[1:])]
    if not any(shots):
        return []
    path: list[list[float]] = []
    for a, shot in zip(edges, shots):
        shot = shot or [[round(float(a), 3), 0.5]]
        if path:
            path.append([round(a - 0.025, 3), path[-1][1]])   # the old shot's frame, up to its last moment
            shot[0][0] = round(a - 0.015, 3)                  # and the new one's, in place before its first frame
        path += shot
    if max(x for _, x in path) - min(x for _, x in path) < SAME_FRAME:
        return [path[0]]
    return path


def _shot_path(people: dict, start: float, end: float, style: str) -> list[list[float]]:
    ts, ev = _evidence(people, start, end)
    if not len(ts) or not ev.any():
        return []
    xs = _best_path(ev, FOLLOW_STYLES.get(style, FOLLOW_STYLES["calm"]))
    k = max(1, int(round(SMOOTH_S * people["fps"])))
    pad = np.pad(xs, (k // 2, k - 1 - k // 2), mode="edge")
    xs = np.convolve(pad, np.ones(k) / k, mode="valid")
    if xs.max() - xs.min() < STILL:
        return [[round(float(start), 3), round(float(np.median(xs)), 4)]]
    idx = _rdp(ts, xs, SIMPLIFY)
    kept = [idx[0]]
    for i in idx[1:]:
        if ts[i] - ts[kept[-1]] >= MIN_GAP_S:
            kept.append(i)
        elif i == idx[-1] and len(kept) > 1:
            kept[-1] = i
    path = [[round(float(ts[i]), 3), round(float(xs[i]), 4)] for i in kept]
    path[0][0] = round(float(start), 3)
    return path


def pan_at(points: list[list[float]], t: float) -> float:
    if t <= points[0][0]:
        return points[0][1]
    for (t0, x0), (t1, x1) in zip(points, points[1:]):
        if t < t1:
            u = (t - t0) / (t1 - t0)
            return x0 + (x1 - x0) * u * u * (3 - 2 * u)
    return points[-1][1]
