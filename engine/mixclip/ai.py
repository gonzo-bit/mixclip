"""What an AI model can do in MixClip, for the connector (mcp.py): look at the sets, make clips, preview and export them.

An AI's clips live in a file of their own in the set's folder (ai.json). The review screen picks them up from there and
shows them as AI PICKs, undecided. Your own list (review.json) is only ever read here, so nothing an AI does can keep,
skip, change or remove a clip of yours. There is nothing here that deletes, posts, uses the internet, or opens a file
that isn't one of the sets on MixClip's list.
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import threading
import time
from bisect import bisect_left
from datetime import datetime
from pathlib import Path

from . import files
from .export import ClipSpec, ExportSettings, export_clips
from .follow import follow_path
from .job import Job
from .looks import CLEAR, LOOKS
from .sets import SetList
from .shots import find_cuts

MAX_CLIPS = 200        # AI clips in one set
MAX_BARS = 64
BACKDROPS = ("none", "outline", "shadow", "box", "bar")
LINE_Y = 0.6           # the middle of a line of words: two rows still end above Instagram's caption


class Refused(Exception):
    """Something the AI asked for can't be done; the message says why, in plain words."""


def number(v, name: str, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise Refused(f"{name} must be a number from {lo:g} to {hi:g}")
    return float(v)


def clock(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


# ---- the AI's own clips ----

class AiClips:
    """The AI's clips of one set, in <set folder>/ai.json."""

    def __init__(self, job: Job):
        self.job, self.path = job, job.dir / "ai.json"

    def all(self) -> list[dict]:
        d = files.read_json(self.path)
        found = d.get("clips") if isinstance(d, dict) else None
        return [c for c in found if isinstance(c, dict) and c.get("id")] if isinstance(found, list) else []

    def change(self, fn):
        """Read, change and write as one step, also when two AI models work on the same set."""
        self.job.ensure()
        lock = self.path.with_name("ai.lock")
        for _ in range(100):
            try:
                os.close(os.open(lock, os.O_CREAT | os.O_EXCL))
                break
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - lock.stat().st_mtime > 30:   # left behind by one that crashed
                        lock.unlink(missing_ok=True)
                except OSError:
                    pass
                time.sleep(0.05)
        else:
            raise Refused("another AI is saving a clip in this set: try again in a moment")
        try:
            clips = self.all()
            out = fn(clips)
            files.write_text(self.path, json.dumps({"v": 1, "clips": clips}, indent=1, ensure_ascii=False))
            return out
        finally:
            lock.unlink(missing_ok=True)


# ---- the tools ----

class AiTools:
    def __init__(self, data: Path, exporter=export_clips):
        self.data, self.exporter = Path(data), exporter
        self.sets = SetList(self.data / "sets.json")
        self.lock, self.exporting = threading.Lock(), None

    # -- reading --
    def settings(self) -> dict:
        from .api import normalize_settings

        try:
            return normalize_settings(files.read_json(self.data / "settings.json"))
        except (OSError, ValueError):
            return normalize_settings({})

    def _job(self, name) -> Job:
        known = self.sets.all()
        hits = [s for s in known if s["name"] == name] or [s for s in known if str(s["name"]).lower() == str(name).strip().lower()]
        if len(hits) != 1:
            names = ", ".join(repr(s["name"]) for s in known) or "none yet: a set is added in MixClip itself"
            raise Refused(f"{'two sets are' if hits else 'no set is'} called {name!r}. The sets are: {names}")
        job = Job(source=Path(hits[0]["source"]), dir=Path(hits[0]["job"]))
        if not (job.dir / "screen" / "moments.json").is_file():
            raise Refused(f"{name} isn't ready: its folder {job.dir} can't be read (is its drive plugged in?), or MixClip hasn't finished with it")
        return job

    @staticmethod
    def _screen(job: Job, name: str, key: str) -> list:
        d = files.read_json(job.dir / "screen" / f"{name}.json")
        return d.get(key, []) if isinstance(d, dict) else []

    def _bars(self, job: Job) -> list[float]:
        bars = self._screen(job, "bars", "starts")
        if len(bars) < 2:
            raise Refused("this set has no bar lines, so a clip can't be placed on the beat")
        return bars

    @staticmethod
    def _length(job: Job, bars: list[float]) -> float:
        pk = files.read_json(job.dir / "screen" / "peaks.json")
        return float((pk or {}).get("duration") or bars[-1])

    @staticmethod
    def _review(job: Job) -> dict:
        try:
            d = files.read_json(job.review_json)
        except ValueError:
            d = None
        return d if isinstance(d, dict) else {}

    def _song(self, songs: list, t: float) -> str | None:
        s = next((s for s in songs if s["start"] <= t < s["end"] and s.get("title")), None)
        return f"{s['artist']} - {s['title']}{' (heard once)' if s.get('hits') == 1 else ''}" if s else None

    def list_sets(self) -> dict:
        out = []
        for s in self.sets.all():
            job = Path(s["job"])
            ready = (job / "screen" / "moments.json").is_file()
            row = {"set": s["name"], "ready": ready, "original_video_found": Path(s["source"]).is_file()}
            if ready:
                j = Job(source=Path(s["source"]), dir=job)
                bars = self._screen(j, "bars", "starts")
                row.update(length=clock(self._length(j, bars)) if bars else None, moments=len(self._screen(j, "moments", "moments")),
                           ai_clips=len(AiClips(j).all()))
            out.append(row)
        return {"sets": out, "note": "" if out else "No sets yet: add one in MixClip itself."}

    def list_moments(self, set: str, type: str | None = None, start: float = 0, end: float | None = None, limit: int = 60) -> dict:
        job = self._job(set)
        songs, m = self._screen(job, "songs", "songs"), self._review(job).get("m") or {}
        names = {"rewind": "stop"}          # the file says rewind, the screen says stop: it can't tell which
        rows = []
        for x in self._screen(job, "moments", "moments"):
            if type and names.get(x["type"], x["type"]) != type or x["time"] < start or end is not None and x["time"] > end:
                continue
            said = m.get(f"{x['type']}@{x['time']:.2f}") or {}
            rows.append({"time": x["time"], "clock": clock(x["time"]), "type": names.get(x["type"], x["type"]),
                         "score": x.get("score"), "bpm": round(x["bpm"], 1), "hands_up": x.get("crowd"),
                         "song_guess": self._song(songs, x["time"]), "person_decided": said.get("state") if said.get("state") in ("kept", "skipped") else None})
        limit = int(number(limit, "limit", 1, 500))
        return {"moments": rows[:limit], "found": len(rows), "note": "Song names are Shazam's guesses: never credit one before a person has checked it by ear."
                + (f" Only the first {limit} are shown: narrow it with start and end." if len(rows) > limit else "")}

    def list_clips(self, set: str) -> dict:
        job = self._job(set)
        review = self._review(job)
        return {"clips": [self._told(job, c, review) for c in AiClips(job).all()]}

    def _told(self, job: Job, c: dict, review: dict | None = None) -> dict:
        review = self._review(job) if review is None else review
        own = next((o for o in review.get("own") or [] if isinstance(o, dict) and o.get("ai") == c["id"]), None)
        state = ((review.get("m") or {}).get(f"own@{own['time']:.2f}") or {}).get("state") if own else None
        if c["id"] in (review.get("aiGone") or []):
            state = "removed"
        return {"id": c["id"], "moment": c["time"], "clock": clock(c["time"]), "start": c["start"], "end": c["end"],
                "seconds": round(c["end"] - c["start"], 2), "bars_before": c["inBars"], "bars_after": c["outBars"],
                "words": c.get("line") or None, "look": c.get("look") or "full", "framing": [{"at": round(t - c["start"], 3), "x": x} for t, x in c["pan"] or [[c["start"], c["cropX"]]]],
                "note": c.get("note") or None, "person_decided": state if state in ("kept", "skipped", "removed") else "not yet"}

    # -- looking --
    def look(self, set: str, start: float, end: float, frames: int = 12) -> tuple[dict, bytes]:
        job = self._job(set)
        length = self._length(job, self._bars(job))
        start = number(start, "start", 0, length)
        end = number(end, "end", 0, length + 1)
        if end <= start:
            raise Refused("end must come after start")
        n = int(number(frames, "frames", 1, 30))
        video = self._review_copy(job)
        ts = [start + (end - start) * i / max(1, n - 1) for i in range(n)]
        ts[-1] = min(ts[-1], length - 0.1) if n > 1 else ts[-1]
        cuts = find_cuts(video, start, end) if end - start <= 120 else []
        return {"frames_at": [round(t, 2) for t in ts], "camera_cuts": cuts,
                "note": "Each frame is marked with its set time. The faint grid lines are tenths of the width, for placing the frame."}, sheet(video, ts, grid=True)

    @staticmethod
    def _review_copy(job: Job) -> Path:
        video = job.dir / "review.mp4"
        if not video.is_file():
            raise Refused("this set has no review copy yet: open it in MixClip once")
        return video

    # -- making --
    def make_clip(self, set: str, at: float, bars_before: int = 8, bars_after: int = 16, words: str = "", framing=None, note: str = "",
                  words_style: dict | None = None, look: str = "full") -> dict:
        job = self._job(set)
        bars = self._bars(job)
        length = self._length(job, bars)
        at = number(at, "at", 0, length)
        i = bisect_left(bars, at)
        bar = i - 1 if i == len(bars) or i > 0 and at - bars[i - 1] <= bars[i] - at else i
        t = round(bars[bar], 3)
        c = {"time": t, "bpm": self._bpm(bars, bar), "fade": True, "loud": True, "made": datetime.now().isoformat(timespec="seconds"), "rev": 1}
        self._fill(job, c, bars, bar, bars_before, bars_after, words, framing, note, words_style, look)

        def add(clips):
            if len(clips) >= MAX_CLIPS:
                raise Refused(f"this set already has {MAX_CLIPS} AI clips")
            taken = next((x for x in clips if abs(x["time"] - t) < 0.05), None)
            if taken:
                raise Refused(f"{taken['id']} is already on that bar ({clock(t)}): change it with change_clip, or pick another bar")
            if any(isinstance(o, dict) and not o.get("ai") and abs((o.get("time") or -9) - t) < 0.05 for o in self._review(job).get("own") or []):
                raise Refused(f"the person already has a clip of their own on that bar ({clock(t)}): pick another bar")
            c["id"] = f"ai-{max([int(x['id'][3:]) for x in clips if x['id'][3:].isdigit()], default=0) + 1}"
            clips.append(c)
        AiClips(job).change(add)
        return {"clip": self._told(job, c), "next": "Look at it with preview_clip. It's in MixClip's list as an AI PICK for the person to keep or skip."}

    def change_clip(self, set: str, id: str, bars_before: int | None = None, bars_after: int | None = None, words: str | None = None, framing=None,
                    note: str | None = None, words_style: dict | None = None, look: str | None = None) -> dict:
        job = self._job(set)
        bars = self._bars(job)
        old = self._clip(job, id)
        c = dict(old)
        bar = min(range(len(bars)), key=lambda k: abs(bars[k] - c["time"]))
        same_length = bars_before is None and bars_after is None
        if framing is None and same_length:
            framing = "keep"
        self._fill(job, c, bars, bar, c["inBars"] if bars_before is None else bars_before, c["outBars"] if bars_after is None else bars_after,
                   c.get("line", "") if words is None else words, framing, c.get("note", "") if note is None else note,
                   words_style if words_style is not None else c.get("lineStyle"), (c.get("look") or "full") if look is None else look)

        def put(clips):
            i = next(i for i, x in enumerate(clips) if x["id"] == id)
            c["rev"] = clips[i].get("rev", 1) + 1
            clips[i] = c
        AiClips(job).change(put)
        told = self._told(job, c)
        done = told["person_decided"] != "not yet"
        return {"clip": told, "note": f"The person already {told['person_decided']} this clip, so their version in MixClip stays as it is." if done else
                "MixClip shows the new version, unless the person has adjusted the clip themselves: then theirs stays."}

    def _clip(self, job: Job, cid) -> dict:
        clips = AiClips(job).all()
        c = next((x for x in clips if x["id"] == cid), None)
        if c is None:
            raise Refused(f"no AI clip {cid!r} in this set. There {'are' if clips else 'are none:'} {', '.join(x['id'] for x in clips) or 'make one with make_clip'}")
        return c

    @staticmethod
    def _bpm(bars: list[float], bar: int) -> float:
        """The tempo around a bar: the middle one of the bars beside it, as the screen counts it."""
        d = sorted(b - a for a, b in zip(bars[max(0, bar - 5):bar + 5], bars[max(0, bar - 5) + 1:bar + 5]))
        bpm = 240 / d[len(d) // 2] if d and d[len(d) // 2] > 0 else 140
        return round(bpm, 3) if 30 < bpm < 400 else 140.0

    def _fill(self, job, c, bars, bar, before, after, words, framing, note, style, look) -> None:
        if look not in LOOKS:
            raise Refused(f"look is one of: {', '.join(LOOKS)}")
        before, after = int(number(before, "bars_before", 0, MAX_BARS)), int(number(after, "bars_after", 0, MAX_BARS))
        if before + after < 1:
            raise Refused("a clip needs at least one bar")
        if bar - before < 0 or bar + after >= len(bars):
            raise Refused(f"that runs past the set's {'start' if bar - before < 0 else 'end'}: at {clock(bars[bar])} there are {bar} bars before "
                          f"and {len(bars) - 1 - bar} after")
        start, end = round(bars[bar - before], 3), round(bars[bar + after], 3)
        if framing != "keep":
            c["pan"], c["cropX"], c["followed"] = self._framing(job, start, end, framing)
        c.update(inBars=before, outBars=after, start=start, end=end, note=text(note, "note", 300), line=text(words, "words", 160))
        c["caps"], c["lineStyle"], c["look"] = self._caps(c["line"], end - start, style, look), style or None, look

    def _framing(self, job: Job, start: float, end: float, framing) -> tuple[list | None, float, bool]:
        """(keyframes in set time or None, still position, followed)."""
        if framing is None or framing == "follow":
            from .people import load_people

            people = load_people(job)
            pan = follow_path(people, start, end, self.settings()["clips"]["follow"],
                              find_cuts(self._review_copy(job), start, end)) if people else []
            return (pan if len(pan) > 1 else None), (pan[0][1] if pan else 0.5), len(pan) > 1
        if isinstance(framing, (int, float)) and not isinstance(framing, bool):
            return None, number(framing, "framing", 0, 1), False
        if not isinstance(framing, list) or not 1 <= len(framing) <= 60:
            raise Refused('framing is "follow", one number from 0 to 1, or a list of shots like {"at": 0, "x": 0.4}')
        shots = []
        for s in framing:
            if not isinstance(s, dict):
                raise Refused('each shot is like {"at": 1.7, "x": 0.4}, with "to" and "over" for a slow move')
            at, x = number(s.get("at"), "a shot's at (seconds into the clip)", 0, end - start), number(s.get("x"), "a shot's x", 0, 1)
            to = number(s["to"], "a shot's to", 0, 1) if s.get("to") is not None else None
            shots.append((at, x, to, number(s.get("over", 1.0), "a shot's over (seconds)", 0.2, end - start) if to is not None else 0.0))
        shots.sort(key=lambda s: s[0])
        if any(b[0] - a[0] < 0.1 for a, b in zip(shots, shots[1:])):
            raise Refused("two shots start at the same moment")
        pan: list[list[float]] = []
        for k, (at, x, to, over) in enumerate(shots):
            t = start + (at if k else 0)
            nxt = start + shots[k + 1][0] if k + 1 < len(shots) else end
            if pan:   # jump between the last frame of the old shot and the first of this one
                pan.append([round(t - 0.025, 3), pan[-1][1]])
            pan.append([round(t - (0.015 if pan else 0), 3), x])
            if to is not None:
                pan.append([round(min(t + over, nxt - 0.04), 3), to])
        if len({x for _, x in pan}) == 1:
            return None, pan[0][1], False
        return pan, pan[0][1], False

    @staticmethod
    def _caps(words: str, seconds: float, style, look: str = "full") -> dict | None:
        from .captions import CaptionStyle, all_fonts

        if not words:
            return None
        s = style if isinstance(style, dict) else {}
        if s.get("font") is not None and s["font"] not in all_fonts():
            raise Refused(f"no font {s['font']!r}. The fonts are: {', '.join(all_fonts())}")
        if s.get("backdrop") is not None and s["backdrop"] not in BACKDROPS:
            raise Refused(f"backdrop is one of: {', '.join(BACKDROPS)}")
        y = number(s.get("y", LINE_Y), "y (0 top, 1 bottom)", 0, 1)
        st = CaptionStyle.from_dict({"font": s.get("font"), "size": number(s.get("size", 60), "size", 28, 140), "color": s.get("color", "#FFFFFF"),
                                       "back": s.get("backdrop", "outline")})
        return {"lines": [{"text": words, "s": 0, "e": round(seconds, 2), "words": []}], "place": None if s.get("y") is None and look != "full" else [0.5, y],
                "fromVoice": False,
                "style": {"font": st.font, "size": st.size, "color": st.color, "back": st.back, "backColor": st.back_color,
                          "backOpacity": st.back_opacity, "mode": "line", "hi": st.hi}}

    # -- seeing and exporting it --
    @staticmethod
    def _spec(c: dict) -> ClipSpec:
        return ClipSpec(start=c["start"], end=c["end"], crop_x=c["cropX"], bpm=c["bpm"], type="own", set_time=c["time"], bars=c["inBars"] + c["outBars"],
                        fade=c["fade"], loud=c["loud"], pan=c["pan"], who="", caps=c["caps"],
                        look=c.get("look") or "full")

    def preview_clip(self, set: str, id: str, frames: int = 10) -> tuple[dict, bytes]:
        job = self._job(set)
        c = self._clip(job, id)
        n = int(number(frames, "frames", 2, 24))
        with tempfile.TemporaryDirectory(prefix="mixclip-ai-") as tmp:   # the real export, small, from the review copy
            res = self.exporter(self._review_copy(job), [self._spec(c)], ExportSettings(width=720, height=1280, quality="small", loudness=False), Path(tmp))
            if res.error or not res.clips or not res.clips[0].path.is_file():
                raise Refused(f"the preview couldn't be made: {res.error or '; '.join(res.clips[0].problems if res.clips else []) or 'no reason given'}")
            d = c["end"] - c["start"]
            ts = [(d - 0.1) * i / (n - 1) for i in range(n)]
            picture = sheet(res.clips[0].path, ts, shade=True)
        return {"clip": self._told(job, c), "frames_at_seconds_into_clip": [round(t, 2) for t in ts],
                "note": "Red is what Instagram covers with its name, caption and buttons: keep words and faces out of it."}, picture

    def export(self, set: str, ids: list[str], wait: float = 45) -> dict:
        job = self._job(set)
        if not isinstance(ids, list) or not 1 <= len(ids) <= 20:
            raise Refused("ids is a list of 1 to 20 AI clips")
        specs = [self._spec(self._clip(job, i)) for i in ids]
        s = self.settings()
        root = Path(s["export"]["folder"]) if s["export"]["folder"] else job.out_dir
        with self.lock:
            if self.exporting and self.exporting["running"]:
                raise Refused("an export is still running: ask export_status")
            now = self.exporting = {"running": True, "set": job.source.stem, "total": len(specs), "files": [], "error": "", "folder": str(root / "AI clips")}

        def run():
            try:
                res = self.exporter(job.source, specs, ExportSettings.from_dict(s["export"]), root / "AI clips",
                                    on_event=lambda e: now["files"].append({"id": ids[e["n"] - 1], "file": str(root / "AI clips" / e["name"]), "problems": e["problems"]})
                                    if e.get("kind") == "checked" and not e.get("raw") else None)
                now["error"] = res.error
            except Exception as e:  # noqa: BLE001  told to the AI rather than lost
                now["error"] = str(e) or type(e).__name__
            finally:
                now["running"] = False
        t = threading.Thread(target=run, daemon=False, name="ai-export")   # finishes even if the AI goes away
        t.start()
        t.join(wait)
        return self.export_status()

    def export_status(self) -> dict:
        if self.exporting is None:
            return {"running": False, "note": "nothing has been exported in this session"}
        return json.loads(json.dumps(self.exporting))


def text(v, name: str, most: int) -> str:
    if v is None:
        return ""
    if not isinstance(v, str) or len(v) > most:
        raise Refused(f"{name} is text of at most {most} letters")
    return " ".join(v.split())


# ---- pictures ----

def sheet(video: Path, ts: list[float], shade: bool = False, grid: bool = False) -> bytes:
    """A JPEG with one small frame for each time, each marked with it."""
    import cv2
    import numpy as np

    from concurrent.futures import ThreadPoolExecutor

    def grab(t: float):
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", str(video), "-frames:v", "1", "-f", "image2pipe",
                            "-c:v", "png", "-"], capture_output=True, timeout=30)
        return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR) if r.stdout else None
    with ThreadPoolExecutor(6) as ex:
        got = list(ex.map(grab, ts))
    first = next((g for g in got if g is not None), None)
    if first is None:
        raise Refused("no picture could be read from the video there")
    tall = first.shape[0] > first.shape[1]
    w = 240 if tall else 420
    h, cols = round(w * first.shape[0] / first.shape[1]), min(len(ts), 6 if tall else 4)
    rows = math.ceil(len(ts) / cols)
    out = np.zeros((rows * (h + 4), cols * (w + 4), 3), np.uint8)
    for i, (t, g) in enumerate(zip(ts, got)):
        if g is None:
            continue
        g = cv2.resize(g, (w, h), interpolation=cv2.INTER_AREA)
        if shade:
            x0, y0, x1, y1 = (round(v * w / 1080) for v in CLEAR)
            red = np.full_like(g, (60, 0, 255))
            red[y0:y1, x0:x1] = g[y0:y1, x0:x1]
            g = cv2.addWeighted(g, 0.65, red, 0.35, 0)
        if grid:
            for k in range(1, 10):
                g[:, round(w * k / 10)] = g[:, round(w * k / 10)] // 2 + 60
        for color, thick in (((0, 0, 0), 4), ((0, 255, 255), 1)):
            cv2.putText(g, f"{t:.1f}", (6, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, thick, cv2.LINE_AA)
        r, c = divmod(i, cols)
        out[r * (h + 4):r * (h + 4) + h, c * (w + 4):c * (w + 4) + w] = g
    return cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, 82])[1].tobytes()
