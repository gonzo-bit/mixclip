"""Blend finder, experimental: where Shazam's answer changes from one song to the next, the DJ mixed them there.

Input is Shazam's answer for a short snippet every STEP_S seconds (see experiments/songid_probe.py). Only songs
named by two or more snippets are trusted: a single match is often a sample, a quick cut or a wrong answer, and
Shazam names the original when the DJ plays a remix or edit, so a blend is "Shazam's answer
changed here", never a tracklist fact.

The change happened somewhere between the last snippet of the old song and the end of the first snippet of the new
one, so the clip covers that whole window, on bar lines. Scores stay at or below 0.5: these are leads, not finds.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

from .grid import Bar

SNIPPET_S = 12.0
MIN_HITS = 2
SCORE = 0.4


@dataclass(frozen=True)
class Blend:
    bar: int
    time: float
    bpm: float
    score: float
    in_bar: int
    out_bar: int
    from_song: str
    to_song: str
    source: str = "shazam"   # shazam · both (the sound changes there too) · sound (heard only; see changes.py)


def _name(s: dict) -> str | None:
    return f"{s['artist']} - {s['title']}" if s.get("title") else None


def trusted_runs(snippets: list[dict]) -> list[dict]:
    """Runs of the same answer, keeping only songs heard at least MIN_HITS times: {key, name, first, last, hits}."""
    runs: list[dict] = []
    for s in sorted(snippets, key=lambda s: s["t"]):
        name = _name(s)
        if name is None:
            continue
        key = name.casefold()
        if runs and runs[-1]["key"] == key:
            runs[-1]["last"] = s["t"]; runs[-1]["hits"] += 1
        else:
            runs.append({"key": key, "name": name, "first": s["t"], "last": s["t"], "hits": 1})
    return [r for r in runs if r["hits"] >= MIN_HITS]


def find_blends(snippets: list[dict], bars: list[Bar]) -> list[Blend]:
    if not bars:
        return []
    trusted = trusted_runs(snippets)

    starts = [b.start for b in bars]
    def bar_at(t: float) -> int:
        return max(0, min(len(bars) - 1, bisect_right(starts, t) - 1))

    out: list[Blend] = []
    for a, b in zip(trusted, trusted[1:]):
        if a["key"] == b["key"]:
            continue
        lo, hi = a["last"], b["first"] + SNIPPET_S
        in_bar, last_bar = bar_at(lo), bar_at(hi)
        mid = bar_at((lo + hi) / 2)
        if bars[mid].start < lo and mid + 1 <= last_bar:
            mid += 1  # the moment sits on a bar line inside the window
        out.append(Blend(bar=mid, time=bars[mid].start, bpm=bars[mid].bpm, score=SCORE, in_bar=in_bar,
                         out_bar=min(len(bars), last_bar + 1), from_song=a["name"], to_song=b["name"]))
    return out
