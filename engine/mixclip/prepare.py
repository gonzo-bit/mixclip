"""Getting a set ready to clip: every step from the video to the review screen, one call.

Stages run in order; the steps inside a stage run side by side. A step is skipped when its file exists and is newer
than everything it is made from, so a second run only redoes what changed, and a stopped run picks up where it was.
Every step writes to a temporary name and renames on success, so a half-made file is never taken for a finished one.

  audio    the set's sound as a WAV (audio.wav)                      needed
  review   a small 540p copy the screen plays and the scan reads      needed
  songs    Shazam's guesses, one 12 s snippet per 30 s (songid.json)  optional, switch: songs.auto
  keys     a key guess every 30 s (key.json)                          optional
  people   who is in the picture (people.json)                        optional, switch: people.auto
  moments  beats, bars, drops, stops, blends, crowd (analysis.json)   needed
  screen   the review screen's data (screen/)                         needed
"""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .export import _run, probe_source, to_sdr
from .ingest import BIG_WAV, ON_THE_CLOCK
from .job import Job

GB = 1e9
GB_PER_HOUR = 2.2           # measured on a real set: sound 0.69 GB/h, review copy 1.21 GB/h, plus room
MARGIN_GB = 1.0


@dataclass
class Step:
    name: str
    label: str
    output: Callable[[Job], Path]
    inputs: Callable[[Job], list[Path]]
    run: Callable[..., bool]                 # (job, progress, should_cancel, settings) -> False if stopped
    optional: bool = False                   # a failure here doesn't stop the set
    wanted: Callable[[dict], bool] = field(default=lambda s: True)


def is_done(job: Job, step: Step) -> bool:
    out = step.output(job)
    if not out.is_file():
        return False
    made = out.stat().st_mtime
    return all(made >= p.stat().st_mtime for p in step.inputs(job) if p.is_file())


def duration_of(video: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    return float(r.stdout.strip())


def has_sound(video: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0",
                        str(video)], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode != 0 or bool(r.stdout.strip())   # can't tell: let the later steps say what's wrong


def space_problem(duration_s: float, free: float) -> str | None:
    need = duration_s / 3600 * GB_PER_HOUR + MARGIN_GB
    if free >= need * GB:
        return None
    return (f"Not enough room on the drive: this set needs about {need:.1f} GB (its sound and a small review copy, "
            f"kept next to the video), and {free / GB:.1f} GB is free.")


def _ffmpeg_to(job: Job, final: Path, args: list[str], progress, should_cancel, encoders=(None,)) -> bool:
    """Run FFmpeg on the set into a temporary file, renamed into place on success; False if stopped."""
    tmp = final.with_name(final.stem + ".part" + final.suffix)
    dur = duration_of(job.source)
    err = ""
    for enc in encoders:
        cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(job.source),
               *[a for a in args if a is not None], *(_review_codec(enc) if enc else []),
               "-progress", "pipe:1", "-nostats", str(tmp)]
        code, err, cancelled = _run(cmd, dur, progress, should_cancel)
        if cancelled:
            tmp.unlink(missing_ok=True)
            return False
        if code == 0 and tmp.is_file():
            tmp.replace(final)
            return True
        tmp.unlink(missing_ok=True)
    raise RuntimeError(f"FFmpeg failed: {err.strip().splitlines()[-1] if err.strip() else 'no message'}")


def _review_codec(enc: str) -> list[str]:
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "30", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "28"]


def extract_audio_step(job, progress, should_cancel, settings) -> bool:
    return _ffmpeg_to(job, job.audio_wav, ["-vn", *ON_THE_CLOCK, "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", *BIG_WAV],
                      progress, should_cancel)


def review_copy(job, progress, should_cancel, settings, encoders=("h264_nvenc", "libx264")) -> bool:
    """960 wide-ish, 540 high, a keyframe every second (so the screen seeks fast), AAC sound. HDR becomes ordinary
    video, as in the export."""
    sdr = to_sdr(probe_source(job.source))
    return _ffmpeg_to(job, job.dir / "review.mp4",
                      ["-map", "0:v:0", "-map", "0:a:0?", "-vf", f"scale=-2:540,{sdr}format=yuv420p",
                       "-force_key_frames", "expr:gte(t,n_forced*1)", "-c:a", "aac", "-b:a", "160k",
                       "-movflags", "+faststart"], progress, should_cancel, encoders=encoders)


def _save_rows(path: Path, rows) -> bool:
    if rows is None:
        return False
    tmp = path.with_name(path.stem + ".part.json")
    tmp.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    return True


def songs_step(job, progress, should_cancel, settings) -> bool:
    from .songid import identify

    return _save_rows(job.dir / "songid.json", identify(job.audio_wav, on_progress=progress, should_cancel=should_cancel))


def keys_step(job, progress, should_cancel, settings) -> bool:
    from .keys import estimate_keys

    return _save_rows(job.dir / "key.json", estimate_keys(job.audio_wav, on_progress=progress, should_cancel=should_cancel))


def people_step(job, progress, should_cancel, settings) -> bool:
    from .people import scan_job

    return scan_job(job, on_progress=progress, should_cancel=should_cancel) is not None


def moments_step(job, progress, should_cancel, settings) -> bool:
    from .analyse import analyse

    analyse(job)
    return True


def screen_step(job, progress, should_cancel, settings) -> bool:
    from .screen import build_screen

    build_screen(job)
    return True


def _in(job: Job, *names: str) -> list[Path]:
    return [job.dir / n for n in names]


STAGES: list[list[Step]] = [
    [Step("audio", "Taking out the sound", lambda j: j.audio_wav, lambda j: [j.source], extract_audio_step)],
    [Step("review", "Making the review copy", lambda j: j.dir / "review.mp4", lambda j: [j.source], review_copy),
     Step("songs", "Naming the songs (Shazam)", lambda j: j.dir / "songid.json", lambda j: [j.audio_wav], songs_step,
          optional=True, wanted=lambda s: s["songs"]["auto"]),
     Step("keys", "Guessing the keys", lambda j: j.dir / "key.json", lambda j: [j.audio_wav], keys_step, optional=True)],
    [Step("people", "Finding the people", lambda j: j.dir / "people.json", lambda j: _in(j, "review.mp4"), people_step,
          optional=True, wanted=lambda s: s["people"]["auto"])],
    [Step("moments", "Finding the moments", lambda j: j.analysis_json,
          lambda j: [j.audio_wav, *_in(j, "songid.json", "people.json")], moments_step)],
    [Step("screen", "Building the screen", lambda j: j.dir / "screen" / "moments.json",
          lambda j: [j.analysis_json, *_in(j, "songid.json", "key.json", "review.mp4")], screen_step)],
]


def prepare(job: Job, settings: dict, on_event: Callable[[dict], None] = lambda e: None,
            should_cancel: Callable[[], bool] = lambda: False, stages: list[list[Step]] | None = None) -> dict:
    stages = STAGES if stages is None else stages
    job.ensure()
    states = {s.name: "waiting" for stage in stages for s in stage}
    res = {"ok": False, "cancelled": False, "error": "", "warnings": [], "steps": states}
    lock = threading.Lock()

    def tell(s: Step, state: str, fraction: float = 0.0, error: str = "") -> None:
        with lock:
            states[s.name] = state
        on_event({"kind": "step", "name": s.name, "label": s.label, "state": state, "fraction": fraction, "error": error})

    def one(s: Step) -> None:
        if not s.wanted(settings):
            return tell(s, "off")
        if is_done(job, s):
            return tell(s, "skipped", 1.0)
        tell(s, "running")
        try:
            finished = s.run(job, lambda f: tell(s, "running", float(f)), should_cancel, settings)
        except Exception as e:  # noqa: BLE001  reported on the screen, never silent
            msg = f"{s.label}: {e}"
            tell(s, "failed", error=msg)
            with lock:
                (res["warnings"] if s.optional else errors).append(msg)
            return
        if not finished:
            tell(s, "stopped")
            with lock:
                stopped.append(s.name)
            return
        tell(s, "done", 1.0)

    errors: list[str] = []
    stopped: list[str] = []
    for stage in stages:
        if should_cancel():
            stopped.append("before " + stage[0].name)
        if stopped or errors:
            break
        threads = [threading.Thread(target=one, args=(s,), daemon=True) for s in stage]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    res["cancelled"] = bool(stopped)
    res["error"] = errors[0] if errors else ""
    res["ok"] = not stopped and not errors
    on_event({"kind": "done", "ok": res["ok"], "cancelled": res["cancelled"], "error": res["error"],
              "warnings": res["warnings"]})
    return res
