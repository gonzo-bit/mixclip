"""The review screen's data for one set, built inside the set's own folder (moved here from tools/build_ui_data.py).

<job>/screen/: peaks.json (band levels every 0.25 s), songs.json (Shazam's guesses merged into songs, each with its
most-voted key), moments.json (the analysis' moments, each with a cover frame), bars.json (every bar's start), and
frames/NN.jpg (one frame per moment, 1.5 s after it, taken from the review copy). The server hands these to the
screen under /set/.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

import numpy as np
import soundfile as sf

from .job import Job

STEP = 0.25                       # seconds per waveform column
BANDS = {"low": (20, 120), "mid": (120, 4000), "high": (4000, 16000)}
SNIPPET_STEP = 30.0               # the song-naming step's spacing


def screen_dir(job: Job) -> Path:
    return job.dir / "screen"


def peaks(wav: Path) -> dict:
    info = sf.info(str(wav))
    sr = info.samplerate
    hop = int(sr * STEP)
    freqs = np.fft.rfftfreq(hop, 1 / sr)
    masks = {b: (freqs >= lo) & (freqs < hi) for b, (lo, hi) in BANDS.items()}
    out: dict[str, list] = {b: [] for b in BANDS}
    win = np.hanning(hop).astype(np.float32)
    for block in sf.blocks(str(wav), blocksize=hop * 240, dtype="float32"):   # no padding: the waveform ends with the set
        mono = block.mean(axis=1) if block.ndim == 2 else block
        n = len(mono) // hop
        if n == 0:
            continue
        spec = np.abs(np.fft.rfft(mono[: n * hop].reshape(n, hop) * win, axis=1)) ** 2
        for b, m in masks.items():
            out[b].extend(np.sqrt(spec[:, m].mean(axis=1)).tolist())
    top = max((max(v) for v in out.values() if v), default=0.0) or 1.0
    return {"step": STEP, "duration": round(info.frames / sr, 2),
            **{b: [round(x / top, 3) for x in v] for b, v in out.items()}}


def songs(hits: list[dict], keys: list[dict], duration: float) -> list[dict]:
    """Consecutive snippets with the same Shazam answer become one song. A single no-match between two snippets of the
    same song is folded into it. Gaps stay as unknown blocks. `hits` counts the snippets that named it: 1 means
    unconfirmed (a sample, a quick cut, or a wrong match)."""
    ids = [(h["artist"], h["title"]) if h.get("title") else None for h in hits]
    for i in range(1, len(ids) - 1):
        if ids[i] is None and ids[i - 1] is not None and ids[i - 1] == ids[i + 1]:
            ids[i] = ids[i - 1]
    out: list[dict] = []
    for h, sid in zip(hits, ids):
        start = h["t"]
        if out and out[-1]["_id"] == sid:
            out[-1]["end"] = start + SNIPPET_STEP
            out[-1]["hits"] += 1 if h.get("title") else 0
        else:
            out.append({"_id": sid, "start": start, "end": start + SNIPPET_STEP,
                        "artist": sid[0] if sid else None, "title": sid[1] if sid else None,
                        "hits": 1 if h.get("title") else 0})
    if out:
        out[-1]["end"] = duration
    for s in out:
        votes: dict[str, float] = defaultdict(float)
        cam = {}
        for k in keys:
            if s["start"] <= k["t"] < s["end"]:
                votes[k["key"]] += max(0.0, k["r"])
                cam[k["key"]] = k["camelot"]
        best = max(votes, key=votes.get) if votes else None
        s["key"], s["camelot"] = best, cam.get(best)
        del s["_id"]
    return out


def _frames(video: Path, moments: list[dict], folder: Path) -> list[dict]:
    if folder.exists():
        shutil.rmtree(folder)          # only ever our own cover frames, rebuilt from the review copy
    folder.mkdir(parents=True)
    for i, m in enumerate(moments):
        name = f"{i + 1:02d}.jpg"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{m['time'] + 1.5:.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", "format=yuvj420p", "-q:v", "4",
                        "-update", "1", str(folder / name)], check=True)
        m["frame"] = f"set/frames/{name}"
    return moments


def _read(path: Path) -> list:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def build_screen(job: Job) -> Path:
    out = screen_dir(job)
    out.mkdir(parents=True, exist_ok=True)
    pk = peaks(job.audio_wav)
    an = json.loads(job.analysis_json.read_text())
    sg = songs(_read(job.dir / "songid.json"), _read(job.dir / "key.json"), pk["duration"])
    ms = _frames(job.dir / "review.mp4", an["moments"], out / "frames")
    files = {"peaks.json": pk, "songs.json": {"songs": sg}, "bars.json": {"starts": [round(b["start"], 3) for b in an["bars"]]},
             "moments.json": {"moments": ms}}   # moments last: its date says the whole screen is built
    for name, data in files.items():
        tmp = out / (name + ".part")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(out / name)
    return out
