"""Step 2: beats → bars → per-bar sound → moments (drops, stops as rewind candidates, and blends when Shazam's
answers are in the job as songid.json). Writes analysis.json and a readable moments.txt.

The beat finder is passed in (beat_fn), so tests can feed a known grid and the real run uses beat_this on the GPU.
Its raw result is saved to beats.json, so re-running the later steps never re-tracks the beats.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Callable

import numpy as np

from .blends import find_blends
from .changes import heard_blends, sound_changes
from .crowd import crowd_level, find_crowd
from .drops import find_drops
from .features import bar_features
from .grid import bars_from_grid, clean_beats, normalize_tempo, regular_downbeats
from .job import Job
from .people import load_people
from .stops import find_stops

BeatFn = Callable[[Path], tuple[np.ndarray, np.ndarray]]


def fmt_time(seconds: float) -> str:
    s = int(seconds)
    h, m, sec = s // 3600, (s % 3600) // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".part.json")
    tmp.write_text(json.dumps(data, indent=1))
    tmp.replace(path)


def _beats(job: Job, beat_fn: BeatFn) -> tuple[np.ndarray, np.ndarray]:
    path = job.dir / "beats.json"
    if path.exists() and path.stat().st_mtime >= job.audio_wav.stat().st_mtime:
        raw = json.loads(path.read_text())
    else:
        beats, downbeats = beat_fn(job.audio_wav)
        raw = {"beats": [float(x) for x in beats], "downbeats": [float(x) for x in downbeats]}
        _write_json(path, raw)
    return np.asarray(raw["beats"]), np.asarray(raw["downbeats"])


def analyse(job: Job, beat_fn: BeatFn | None = None) -> dict:
    if beat_fn is None:
        from .beats import track_beats

        beat_fn = track_beats
    beats, downbeats = _beats(job, beat_fn)  # the tracker's raw grid, saved as it came
    beats = clean_beats(beats)
    downbeats = regular_downbeats(beats, downbeats)
    beats, downbeats, flags = normalize_tempo(beats, downbeats)
    bars = bars_from_grid(beats, downbeats)
    feats = bar_features(job.audio_wav, bars)
    drops = find_drops(bars, feats)

    stops = find_stops(job.audio_wav, bars, drop_bars=[d.bar for d in drops])
    songid = job.dir / "songid.json"
    snippets = json.loads(songid.read_text(encoding="utf-8")) if songid.exists() else []
    blends = find_blends(snippets, bars) if snippets else []
    # and where the sound itself moves to another track (changes.py): a drop's breakdown and a stop are not one
    avoid = [(bars[max(0, d.bar - d.absent_bars)].start, d.time) for d in drops] + [s.time for s in stops]
    blends = heard_blends(blends, sound_changes(job.audio_wav, bars), bars, snippets, avoid)

    # a stop inside a song-change window is the DJ cutting into the next track: one moment, the stop, naming both songs
    stop_moments = [{"type": "rewind", **asdict(s)} for s in stops]
    blend_moments = []
    for b in blends:
        hit = next((m for m in stop_moments if b.in_bar <= m["bar"] < b.out_bar), None)
        if hit is not None:
            if b.source != "sound":
                hit.update(from_song=b.from_song, to_song=b.to_song)
        else:
            blend_moments.append({"type": "blend", **asdict(b)})
    moments = [{"type": "drop", **asdict(d)} for d in drops] + stop_moments + blend_moments
    # the picture: hands up away from the sound's moments are crowd moments; every moment gets its crowd level
    people = load_people(job)
    if people is not None and bars:
        moments += [{"type": "crowd", **asdict(c)} for c in find_crowd(people, bars, others=[m["time"] for m in moments])]
        for m in moments:
            m["crowd"] = crowd_level(people, bars[max(0, m["in_bar"])].start, bars[min(m["out_bar"], len(bars)) - 1].end)
    moments.sort(key=lambda m: m["time"])
    result = {
        "version": 1,
        "beats": [round(float(b), 4) for b in beats],
        "bars": [
            {"start": round(b.start, 4), "end": round(b.end, 4), "bpm": round(b.bpm, 2),
             "tempo_flag": bool(flags[i]) if i < len(flags) else False,
             **{k: round(float(v[i]), 2) for k, v in feats.items()}}
            for i, b in enumerate(bars)
        ],
        "moments": moments,
    }
    _write_json(job.analysis_json, result)
    # analysis.json round-trips floats; keep the returned moments identical to what was saved
    result["moments"] = json.loads(job.analysis_json.read_text())["moments"]

    lines = [f"{fmt_time(m['time'])}  bar {m['bar'] + 1}  {round(m['bpm'])} BPM  {m['type']}  score {m['score']:.2f}"
             for m in result["moments"]]
    (job.dir / "moments.txt").write_text("\n".join(lines) + ("\n" if lines else ""))
    return result
