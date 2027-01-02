"""The review screen's API: settings, the decision list on disk, and running an export in the background.

Everything is JSON. handle() returns (HTTP status, object) so it can be tested without a server; serve.py routes
/api/* here after checking the request really comes from the screen itself.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import traceback
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from .export import TYPE_NAME, ClipSpec, ExportSettings, export_clips, fit_mix, next_number
from .follow import FOLLOW_STYLES, follow_path
from .job import Job
from .looks import LOOKS
from .people import load_people, needs_scan, scan_job
from .prepare import duration_of, has_sound, space_problem
from .prepare import prepare as prepare_set
from .sets import SetList
from .shots import find_cuts
from . import files
from .ai import AiClips
from .logos import LogoShelf
from .voice import convert_voice

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".m4v", ".webm", ".avi", ".mts", ".m2ts"}
# what the screen may ask for with no set open
NO_SET_OK = {("GET", "/api/state"), ("GET", "/api/sets"), ("POST", "/api/sets"), ("POST", "/api/sets/open"),
             ("POST", "/api/sets/prepare"), ("POST", "/api/sets/forget"), ("GET", "/api/prepare"),
             ("POST", "/api/prepare/cancel"), ("PUT", "/api/settings"), ("GET", "/api/people"), ("GET", "/api/export"),
             ("GET", "/api/fonts"), ("GET", "/api/logos"), ("POST", "/api/logos"), ("POST", "/api/logos/remove")}
VOICE_FILE = re.compile(r"voice/[A-Za-z0-9_-]+\.wav")
MAX_VOICE = 40_000_000   # bytes of recording: minutes of phone audio, far more than a clip needs
MAX_LOGO = 20_000_000    # bytes of picture

DEFAULT_SETTINGS: dict = {
    "export": {**ExportSettings().to_dict(), "folder": ""},
    "clips": {"before": 8, "after": 16, "follow": "calm"},
    "screen": {"show": {"drop": True, "rewind": True, "blend": True, "crowd": True}, "hover_preview": True,
               "advance_after_decide": True},
    "people": {"auto": True},   # find the people in a new set by itself (Follow the DJ, crowd moments)
    "songs": {"auto": True},    # name the songs with Shazam when a set is added (song names, blends)
}
MAX_CLIPS = 500
OWN_FRAME = re.compile(r"own_(\d{1,8})\.jpg")
MAX_CLIP_S = 3600   # a blend Shazam lost track of can be long; an hour is a mistake


def _int_in(v, lo: int, hi: int, default: int) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    return int(min(hi, max(lo, round(v))))


def normalize_settings(d: dict | None) -> dict:
    """Any settings object in, a complete and valid one out: unknown keys dropped, numbers kept in range."""
    d = d if isinstance(d, dict) else {}
    ex, cl, sc, pe, so = (d.get(k) if isinstance(d.get(k), dict) else {}
                          for k in ("export", "clips", "screen", "people", "songs"))
    export = ExportSettings.from_dict(ex).to_dict()
    folder = ex.get("folder")
    export["folder"] = folder.strip() if isinstance(folder, str) and folder.strip() and Path(folder.strip()).is_absolute() else ""
    base = DEFAULT_SETTINGS["screen"]
    show_in = sc.get("show") if isinstance(sc.get("show"), dict) else {}
    screen = {
        "show": {k: bool(show_in[k]) if isinstance(show_in.get(k), bool) else v for k, v in base["show"].items()},
        "hover_preview": sc["hover_preview"] if isinstance(sc.get("hover_preview"), bool) else base["hover_preview"],
        "advance_after_decide": sc["advance_after_decide"] if isinstance(sc.get("advance_after_decide"), bool)
        else base["advance_after_decide"],
    }
    clips = {"before": _int_in(cl.get("before"), 1, 32, 8), "after": _int_in(cl.get("after"), 1, 32, 16),
             "follow": cl.get("follow") if cl.get("follow") in FOLLOW_STYLES else "calm"}
    return {"export": export, "clips": clips, "screen": screen,
            "people": {"auto": pe["auto"] if isinstance(pe.get("auto"), bool) else True},
            "songs": {"auto": so["auto"] if isinstance(so.get("auto"), bool) else True}}


def _open_folder(folder: Path) -> None:
    if sys.platform == "darwin":
        subprocess.run(["open", str(folder)], check=False)
    else:
        os.startfile(str(folder))  # type: ignore[attr-defined]


def _num(v) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError("not a number")
    return float(v)


def _pan(pan) -> list | None:
    if pan is None:
        return None
    if not isinstance(pan, list) or len(pan) > 500:
        raise ValueError("bad moves")
    pts = []
    for p in pan:
        if not isinstance(p, list) or len(p) != 2:
            raise ValueError("bad move")
        t, x = _num(p[0]), _num(p[1])
        if t < 0 or not 0 <= x <= 1:
            raise ValueError("bad move")
        pts.append([t, x])
    return pts or None


def _voice(v, job_dir: Path | None, clip_len: float) -> dict | None:
    """A clip's voice: a WAV in this set's voice folder, placed inside the clip. Anything else is dropped."""
    try:
        if not isinstance(v, dict) or job_dir is None or not VOICE_FILE.fullmatch(v.get("file") or ""):
            return None
        at, length = _num(v.get("at")), _num(v.get("len"))
        path = job_dir / v["file"]
        if not (0 <= at < clip_len and 0 < length <= 600 and path.is_file()):
            return None
        out = {"file": str(path), "at": at, "len": length}
    except (TypeError, ValueError):
        return None
    try:
        out["back"] = _num(v["back"])   # when the music comes back up, in clip time: the preview's bar line
    except (KeyError, ValueError):
        pass
    return out


def _voice_gone(v, job_dir: Path | None) -> str:
    """The clip has a voice, but its recording isn't in the set's folder any more: worth saying, not just leaving out."""
    f = v.get("file") if isinstance(v, dict) else None
    if job_dir is None or not isinstance(f, str) or not VOICE_FILE.fullmatch(f) or (job_dir / f).is_file():
        return ""
    return f"its voice recording ({f}) is gone from the set's folder, so the clip has no voice on it: record it again"


def _caps(c) -> dict | None:
    """A clip's captions: at most 200 lines of 200 letters, numbers where times go; the style is checked by
    captions.CaptionStyle when it is drawn."""
    if not isinstance(c, dict) or not isinstance(c.get("lines"), list):
        return None
    lines = []
    for line in c["lines"][:200]:
        try:
            s, e = _num(line.get("s")), _num(line.get("e"))
            text = line.get("text")
            s = max(0.0, s)   # a line moved to before the clip shows from the clip's start
            if not isinstance(text, str) or not text.strip() or not s < e:
                continue
            words = [{"w": str(w["w"])[:60], "s": _num(w["s"]), "e": _num(w["e"])}
                     for w in (line.get("words") or [])[:100] if isinstance(w, dict)]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        lines.append({"text": text.strip()[:200], "s": s, "e": e, "words": words})
    if not lines:
        return None
    place = c.get("place")
    try:
        place = [min(1.0, max(0.0, _num(v))) for v in place] if isinstance(place, list) and len(place) == 2 else None
    except (TypeError, ValueError):
        place = None
    return {"lines": lines, "style": c["style"] if isinstance(c.get("style"), dict) else {}, "place": place}


def _clip_spec(c: dict, job_dir: Path | None = None, shelf=None) -> ClipSpec:
    if not isinstance(c, dict):
        raise ValueError("clip is not an object")
    start, end, crop_x, bpm, set_time = (_num(c.get(k)) for k in ("start", "end", "crop_x", "bpm", "set_time"))
    if not (0 <= start < end) or end - start > MAX_CLIP_S:
        raise ValueError("bad start/end")
    if not 0 <= crop_x <= 1 or not 0 < bpm <= 400 or set_time < 0:
        raise ValueError("bad crop/tempo/time")
    if c.get("type") not in TYPE_NAME:
        raise ValueError("bad type")
    bars = _int_in(c.get("bars"), 1, 1000, -1)
    if bars < 1:
        raise ValueError("bad bars")
    look = c.get("look") if c.get("look") is not None else "full"
    if look not in LOOKS:
        raise ValueError("bad look")
    fade = c.get("fade", True)
    loud = c.get("loud", True)
    who = c.get("who")
    logo = c.get("logo")   # an id on the shelf; anything else is no logo (each clip picks its own)
    logo = str(shelf.path(logo)) if shelf is not None and shelf.path(logo) else None
    place = c.get("place")
    try:
        place = tuple(min(1.0, max(0.0, _num(v))) for v in place) if isinstance(place, list) and len(place) == 2 else None
    except (TypeError, ValueError):
        place = None
    return ClipSpec(start=start, end=end, crop_x=crop_x, bpm=bpm, type=c["type"], set_time=set_time, bars=bars,
                    fade=fade if isinstance(fade, bool) else True, loud=loud if isinstance(loud, bool) else True,
                    pan=_pan(c.get("pan")), who=who.strip()[:120] if isinstance(who, str) else None, logo=logo, place=place,
                    voice=_voice(c.get("voice"), job_dir, end - start), caps=_caps(c.get("caps")), look=look,
                    missing=_voice_gone(c.get("voice"), job_dir))


def _decided(review: dict | None) -> int:
    m = (review or {}).get("m")
    return sum(1 for v in m.values() if isinstance(v, dict) and v.get("state") in ("kept", "skipped")) if isinstance(m, dict) else 0


def _write_json(path: Path, obj) -> None:
    files.write_text(path, json.dumps(obj, indent=1))


def check_video(raw, space: Callable[[Path], float]) -> tuple[Path | None, str]:
    """A video path as pasted (Explorer's Copy as path adds quotes) -> (the video, "") or (None, why not)."""
    text = raw.strip().strip('"').strip("'").strip() if isinstance(raw, str) else ""
    if not text:
        return None, "paste the video's path first"
    video = Path(text)
    if not video.is_absolute():
        return None, "use the video's full path, like D:\\Sets\\night.mp4"
    if not video.is_file():
        return None, "can't find that video: check the path, and that its drive is plugged in"
    if video.suffix.lower() not in VIDEO_EXT:
        return None, "that isn't a video file (mp4, mov, mkv and so on)"
    try:
        seconds = duration_of(video)
    except FileNotFoundError:
        return None, "MixClip needs FFmpeg to read videos, and it isn't on this computer"
    except (subprocess.CalledProcessError, ValueError, OSError):
        return None, "MixClip can't read that video"
    if not has_sound(video):
        return None, "that video has no sound, and MixClip finds the moments by listening: use a recording with its sound"
    problem = space_problem(seconds, space(video.parent))
    if problem:
        return None, problem
    folder = Job.for_source(video).dir   # the set's files go next to the video: find out now whether they can
    new = not folder.exists()
    try:
        folder.mkdir(exist_ok=True)
        probe = folder / f"can-write-{os.getpid()}.tmp"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return None, (f"MixClip keeps a set's files in a folder next to its video, and it can't write in {video.parent} "
                      "(a read-only drive or share, or Windows is protecting that folder): copy the video to a folder of "
                      "your own, like Videos, and add that copy")
    if new:
        try:
            folder.rmdir()               # it's made for real when the set is got ready
        except OSError:
            pass
    return video, ""


class ReviewApi:
    def __init__(self, job: Job | None, settings_path: Path, exporter: Callable = export_clips,
                 opener: Callable[[Path], None] | None = None, scanner: Callable = scan_job,
                 sets_path: Path | None = None, preparer: Callable = prepare_set,
                 space: Callable[[Path], float] | None = None):
        self.sets = SetList(sets_path) if sets_path else None
        if job is None and self.sets is not None:
            job = self.sets.last()
        self.job, self.settings_path, self.exporter, self.scanner = job, Path(settings_path), exporter, scanner
        self.logos = LogoShelf(self.settings_path.parent / "logos")
        self.preparer, self.space = preparer, space or (lambda folder: shutil.disk_usage(folder).free)
        self.prep, self.prep_stop = self._prep_idle(), threading.Event()
        self.prep_next: list[Job] = []          # sets added while another is being got ready
        self.save_lock = threading.Lock()       # one save of the decisions at a time
        self.scan = {"running": False, "fraction": 0.0, "error": "", "job": ""}
        self.scan_stop = threading.Event()
        self.opener = opener or _open_folder
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.status = self._idle()

    # ---- state ----
    @staticmethod
    def _idle() -> dict:
        return {"running": False, "finished": False, "n": 0, "total": 0, "fraction": 0.0, "name": "", "clips": [],
                "folder": "", "ok": False, "cancelled": False, "error": "", "messages": [], "encoder": ""}

    def settings(self) -> dict:
        try:
            return normalize_settings(files.read_json(self.settings_path))
        except (OSError, ValueError):
            return normalize_settings({})

    def export_root(self) -> Path:
        folder = self.settings()["export"]["folder"]
        return Path(folder) if folder or self.job is None else self.job.out_dir

    def review(self) -> dict | None:
        return self._review_of(self.job)[0] if self.job is not None else None

    @staticmethod
    def _review_of(job: Job) -> tuple[dict | None, bool]:
        """(the set's decisions or None, whether there is a file that can't be read)."""
        try:
            d = files.read_json(job.review_json)
        except ValueError:
            return None, True
        return (d, False) if isinstance(d, dict) else (None, d is not None)

    # ---- routing ----
    def handle(self, method: str, path: str, body: bytes) -> tuple[int, dict]:
        """Every request; anything unexpected becomes a plain message (and its details go to the log)."""
        try:
            return self._route(method, path, body)
        except Exception as e:   # noqa: BLE001: the screen must always get an answer
            traceback.print_exc()
            return 500, {"error": f"something went wrong in MixClip ({e}); the details are in its log"}

    def _route(self, method: str, path: str, body: bytes) -> tuple[int, dict]:
        try:
            data = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return 400, {"error": "not JSON"}
        route = (method, path)
        if self.job is None and route not in NO_SET_OK:
            return 409, {"error": "no set open: add one on the Sets page"}
        if route in (("PUT", "/api/review"), ("POST", "/api/export"), ("POST", "/api/follow"), ("POST", "/api/voice"),
                     ("POST", "/api/transcribe")) and isinstance(data, dict) \
                and isinstance(data.get("job"), str) and Path(data["job"]) != self.job.dir:
            return 409, {"error": "this page still shows another set: reload it"}   # never save or export into the wrong set
        if route == ("GET", "/api/ai"):        # clips an AI model made (mcp.py), for the screen to pick up
            return 200, {"clips": AiClips(self.job).all(), "job": str(self.job.dir)}
        if route == ("GET", "/api/people"):
            return 200, self.people_status()
        if route == ("GET", "/api/state"):
            review, damaged = self._review_of(self.job) if self.job is not None else (None, False)
            return 200, {"settings": self.settings(), "review": review, "review_damaged": damaged, "export": self.export_status(),
                         "people": self.people_status(), "set": self.set_info(), "sets": self.sets_list(),
                         "prepare": self.prepare_status(), "logos": self.logos.list()}
        if route == ("GET", "/api/sets"):
            return 200, {"sets": self.sets_list(), "current": str(self.job.dir) if self.job else "",
                         "prepare": self.prepare_status()}
        if route == ("POST", "/api/sets"):
            return self.add_set(data)
        if route in (("POST", "/api/sets/open"), ("POST", "/api/sets/prepare"), ("POST", "/api/sets/forget")):
            return self.set_action(path.rsplit("/", 1)[1], data)
        if route == ("GET", "/api/prepare"):
            return 200, self.prepare_status()
        if route == ("POST", "/api/prepare/cancel"):
            with self.lock:
                self.prep_next.clear()
            self.prep_stop.set()
            return 200, self.prepare_status()
        if route == ("PUT", "/api/settings"):
            s = normalize_settings(data)
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(self.settings_path, s)
            if s["people"]["auto"]:
                self.start_people_scan()
            else:
                self.scan_stop.set()
            return 200, {"settings": s, "export_folder": str(self.export_root())}
        if route == ("PUT", "/api/review"):
            return self.put_review(data)
        if route == ("POST", "/api/export"):
            return self.start_export(data)
        if route == ("GET", "/api/export"):
            root, mix = self.export_root(), self.job.source.stem if self.job else ""
            return 200, {**self.export_status(), "next": {"named": next_number(root, fit_mix(root, mix)), "plain": next_number(root)}}
        if route == ("POST", "/api/export/cancel"):
            self.cancel.set()
            return 200, self.export_status()
        if route == ("POST", "/api/open"):
            return self.open_folder(data)
        if route == ("POST", "/api/follow"):
            return self.follow(data)
        if route == ("GET", "/api/fonts"):
            from .captions import CaptionStyle, fonts_list

            return 200, {"fonts": fonts_list(), "style": CaptionStyle().__dict__}
        if route == ("POST", "/api/voice"):
            return self.add_voice(data)
        if route == ("GET", "/api/logos"):
            return 200, {"logos": self.logos.list()}
        if route == ("POST", "/api/logos"):
            return self.add_logo(data)
        if route == ("POST", "/api/logos/remove"):
            gone = self.logos.remove(data.get("id") if isinstance(data, dict) else None)
            return (200 if gone else 404), {"logos": self.logos.list()}
        if route == ("POST", "/api/transcribe"):
            return self.transcribe(data)
        return 404, {"error": "no such API"}

    # ---- voiceover and captions ----
    def add_voice(self, data) -> tuple[int, dict]:
        """A recording from the screen (its microphone, or a file picked there), sent as base64: kept in the set's
        voice folder as a mono 48 kHz WAV, under a new name each time, so undo can always go back to an old one."""
        raw = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw, str) or not raw:
            return 400, {"error": "no recording sent"}
        try:
            audio = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            return 400, {"error": "the recording didn't arrive whole"}
        if len(audio) > MAX_VOICE:
            return 400, {"error": "that recording is too long for a clip"}
        folder = self.job.dir / "voice"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        upload = folder / f"upload-{stamp}.bin"
        out = folder / f"voice-{stamp}.wav"
        upload.write_bytes(audio)
        try:
            seconds = convert_voice(upload, out)
        except ValueError as e:
            return 400, {"error": str(e)}
        finally:
            upload.unlink(missing_ok=True)
        return 200, {"file": f"voice/{out.name}", "len": round(seconds, 3)}

    # ---- the logo shelf ----
    def add_logo(self, data) -> tuple[int, dict]:
        raw = data.get("data") if isinstance(data, dict) else None
        if not isinstance(raw, str) or not raw:
            return 400, {"error": "no picture sent"}
        try:
            pic = base64.b64decode(raw, validate=True)
        except (binascii.Error, ValueError):
            return 400, {"error": "the picture didn't arrive whole"}
        if len(pic) > MAX_LOGO:
            return 400, {"error": "that picture is too big for a logo (20 MB at most)"}
        name = data.get("name") if isinstance(data.get("name"), str) else ""
        try:
            item = self.logos.add(name, pic)
        except ValueError as e:
            return 400, {"error": str(e)}
        return 200, {"logo": item, "logos": self.logos.list()}

    def logo_file(self, rel: str) -> Path | None:
        """A logo on the shelf (/logos/<id>.png), for the screen's preview."""
        m = re.fullmatch(r"([a-z0-9-]+)\.png", rel or "")
        return self.logos.path(m.group(1)) if m else None

    def font_file(self, name: str) -> Path | None:
        """One of the person's own fonts (/own-fonts/<file>), for the screen."""
        from .captions import own_fonts

        return next((p for _, p in own_fonts().values() if p.name == name), None)

    def transcribe(self, data) -> tuple[int, dict]:
        from .captions import group_lines, model_ready, transcribe

        f = data.get("file") if isinstance(data, dict) else None
        if not isinstance(f, str) or not VOICE_FILE.fullmatch(f) or not (self.job.dir / f).is_file():
            return 400, {"error": "no such recording"}
        if not model_ready():
            return 503, {"error": "the speech model isn't on this computer: type the captions instead"}
        words = transcribe(self.job.dir / f)
        return 200, {"words": words, "lines": group_lines(words)}

    # ---- decisions ----
    def put_review(self, data) -> tuple[int, dict]:
        if not isinstance(data, dict) or not isinstance(data.get("m"), dict):
            return 400, {"error": "not a decision list"}
        with self.save_lock:
            job = self.job                      # once: the set may be switched while this save is under way
            if job is None or isinstance(data.get("job"), str) and Path(data["job"]) != job.dir:
                return 409, {"error": "this page still shows another set: reload it"}
            # the save this window last knew was on disk (null: it has never seen one; older pages don't say)
            says, base = "base" in data, data.get("base")
            data = {k: v for k, v in data.items() if k not in ("job", "base")}   # the page's checks, not decisions
            job.ensure()
            old, damaged = self._review_of(job)
            newer = old.get("saved") if old else None
            if says and isinstance(newer, (int, float)) and (not isinstance(base, (int, float)) or newer > base):
                return 409, {"stale": True, "error": "this set was changed in another window, so this one didn't save over "
                                                     "it: reload this page to see the newest"}
            if damaged:
                files.copy_aside(job.review_json, "damaged")
            elif old and (old.get("m") and (not data["m"] or _decided(old) and not _decided(data))
                          or old.get("own") and not data.get("own") and not data["m"]):
                files.copy_aside(job.review_json, "backup")   # everything cleared: keep the old list, just in case
            _write_json(job.review_json, data)
            return 200, {"saved": data.get("saved")}

    # ---- moving frame ----
    def follow(self, data) -> tuple[int, dict]:
        try:
            start, end = _num(data.get("start")), _num(data.get("end"))
        except (AttributeError, ValueError):
            return 400, {"error": "follow which stretch?"}
        if not 0 <= start < end:
            return 400, {"error": "follow which stretch?"}
        ps = self.people_status()
        if ps["state"] == "scanning":
            return 409, {"error": f"still finding the people in this set ({round(ps['fraction'] * 100)}%): "
                                  "try again when it's done"}
        people = load_people(self.job)
        if people is None:
            why = {"off": "switch on Find people automatically in Settings",
                   "failed": f"the scan failed ({ps['error']})", "no_review_copy": "the set has no review copy yet"}
            return 409, {"error": "no people scan for this set yet: " + why.get(ps["state"], "it starts in a moment")}
        pan = follow_path(people, start, end, style=self.settings()["clips"]["follow"],
                          cuts=find_cuts(self.job.dir / "review.mp4", start, end))
        return 200, {"pan": pan, "why": "" if pan else "nobody close enough to follow in this clip (a crowd shot?)"}

    # ---- sets: adding, getting ready, opening ----
    def set_info(self) -> dict | None:
        if self.job is None:
            return None
        j = self.job
        try:   # the video's own stamp goes in its address on the screen, so no player gets an answer from before it existed
            st = (j.dir / "review.mp4").stat()
            stamp = f"{st.st_mtime_ns:x}-{st.st_size:x}"
        except OSError:
            stamp = ""
        return {"name": j.source.stem, "source": str(j.source), "job": str(j.dir),
                "review_copy": bool(stamp), "review_stamp": stamp, "ready": (j.dir / "screen" / "moments.json").is_file(),
                "export_folder": str(self.export_root())}

    def sets_list(self) -> list[dict]:
        if self.sets is None:
            return []
        prep = self.prepare_status()
        with self.lock:
            waiting = [str(j.dir) for j in self.prep_next]
        out = []
        for s in self.sets.all():
            job = Path(s["job"])
            try:
                kept = sum(1 for v in json.loads((job / "review.json").read_text(encoding="utf-8"))["m"].values()
                           if isinstance(v, dict) and v.get("state") == "kept")
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                kept = 0
            out.append({"name": s["name"], "source": s["source"], "job": s["job"], "added": s.get("added", ""),
                        "ready": (job / "screen" / "moments.json").is_file(),
                        "found": Path(s["source"]).is_file() or job.is_dir(), "kept": kept,
                        "preparing": prep["running"] and prep["job"] == s["job"], "queued": s["job"] in waiting,
                        "current": self.job is not None and job == self.job.dir})
        return out

    def add_set(self, data) -> tuple[int, dict]:
        if self.sets is None:
            return 404, {"error": "this screen has no set list"}
        video, problem = check_video(data.get("video") if isinstance(data, dict) else None, self.space)
        if problem:
            return 400, {"error": problem}
        other = self.sets.clash(video)
        if other is not None:
            return 400, {"error": f"{other.name} in the same folder already uses the name {video.stem}, and MixClip keeps "
                                  f"each set's files in a folder named after its video: rename one of them first"}
        job = Job.for_source(video)
        status, obj = self._open(job)
        if status != 200:
            return status, obj
        self.sets.add(video)
        self.sets.set_last(job)
        self.start_prepare(job, queue=True)
        return 200, {"set": self.set_info()}

    def set_action(self, what: str, data) -> tuple[int, dict]:
        job = self.sets.job(data.get("job", "")) if self.sets is not None and isinstance(data, dict) else None
        if job is None:
            return 404, {"error": "that set isn't on the list"}
        if what == "open":
            status, obj = self._open(job)
            if status == 200:
                self.sets.set_last(job)
                self.start_people_scan()
            return status, obj
        if what == "prepare":
            return (202, self.prepare_status()) if self.start_prepare(job) else (409, {"error": "a set is already being got ready"})
        if self.job is not None and job.dir == self.job.dir:     # forget
            with self.lock:
                if self.status["running"]:
                    return 409, {"error": "an export is running: wait for it, or stop it first"}
            self.scan_stop.set()
            self.job = None
        with self.lock:
            self.prep_next = [j for j in self.prep_next if j.dir != job.dir]
        self.sets.forget(job.dir)
        return 200, {"sets": self.sets_list()}

    def _open(self, job: Job) -> tuple[int, dict]:
        with self.lock:
            if self.status["running"]:
                return 409, {"error": "an export is running: wait for it, or stop it first"}
            if self.job is None or job.dir != self.job.dir:
                self.scan_stop.set()          # a people scan of the old set stops; it picks up again next time
                self.status = self._idle()
            self.job = job
        return 200, {"set": self.set_info()}

    @staticmethod
    def _prep_idle() -> dict:
        return {"running": False, "job": "", "name": "", "steps": {}, "ok": False, "cancelled": False, "error": "",
                "warnings": []}

    def prepare_status(self) -> dict:
        with self.lock:
            p = dict(self.prep)
            p["steps"] = {k: dict(v) for k, v in self.prep["steps"].items()}
            p["warnings"] = list(self.prep["warnings"])
        return p

    def start_prepare(self, job: Job, queue: bool = False) -> bool:
        """Get a set ready in the background, one at a time; with `queue`, a set added meanwhile waits its turn."""
        with self.lock:
            if self.prep["running"] or (self.scan["running"] and self.scan["job"] == str(job.dir)):
                if queue and self.prep["running"] and self.prep["job"] != str(job.dir) \
                        and all(j.dir != job.dir for j in self.prep_next):
                    self.prep_next.append(job)
                return False
            self._begin_prepare(job)
        return True

    def _begin_prepare(self, job: Job) -> None:   # with the lock held
        self.prep = {**self._prep_idle(), "running": True, "job": str(job.dir), "name": job.source.stem}
        self.prep_stop.clear()
        threading.Thread(target=self._run_prepare, args=(job,), daemon=True).start()

    def _prep_event(self, e: dict) -> None:
        with self.lock:
            if e.get("kind") == "step":
                self.prep["steps"][e["name"]] = {"label": e.get("label", e["name"]), "state": e.get("state", ""),
                                                 "fraction": float(e.get("fraction", 0.0)), "error": e.get("error", "")}
            elif e.get("kind") == "done":
                self.prep.update(ok=bool(e.get("ok")), cancelled=bool(e.get("cancelled")), error=e.get("error", ""),
                                 warnings=list(e.get("warnings", [])))

    def _run_prepare(self, job: Job) -> None:
        try:
            self.preparer(job, self.settings(), on_event=self._prep_event, should_cancel=self.prep_stop.is_set)
        except Exception as e:  # noqa: BLE001  shown on the Sets page
            with self.lock:
                self.prep.update(ok=False, error=str(e) or type(e).__name__)
        finally:
            with self.lock:
                self.prep["running"] = False
                if self.prep_next:
                    self._begin_prepare(self.prep_next.pop(0))

    def media_path(self, name: str) -> Path | None:
        if self.job is None or name != "review.mp4":
            return None
        p = self.job.dir / "review.mp4"
        return p if p.is_file() else None

    def set_file(self, rel: str) -> Path | None:
        """The open set's screen data (/set/...): JSON files and cover frames inside its screen folder, nothing else."""
        if self.job is not None and VOICE_FILE.fullmatch(rel or ""):   # a clip's recorded voice, to play back
            p = self.job.dir / rel
            return p if p.is_file() else None
        if self.job is not None and (m := OWN_FRAME.fullmatch(rel or "")):
            return self._own_frame(int(m[1]))
        if self.job is None or not re.fullmatch(r"(frames/)?[A-Za-z0-9_-]+\.(json|jpg)", rel or ""):
            return None
        p = self.job.dir / "screen" / rel
        return p if p.is_file() else None

    def _own_frame(self, ms: int) -> Path | None:
        """The picture of a clip made from scratch, taken from the review copy the first time it's asked for."""
        out, video = self.job.dir / "screen" / "own" / f"{ms}.jpg", self.job.dir / "review.mp4"
        if out.is_file() or not video.is_file():
            return out if out.is_file() else None
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(f"{ms}.{threading.get_ident()}.tmp.jpg")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ms / 1000:.3f}", "-i", str(video), "-frames:v", "1",
                            "-vf", "format=yuvj420p", "-q:v", "4", "-update", "1", str(tmp)], check=True, timeout=30)
            tmp.replace(out)                        # past the video's end FFmpeg writes nothing: no picture
        except (OSError, subprocess.SubprocessError):
            tmp.unlink(missing_ok=True)
            return None
        return out

    # ---- finding people (Follow the DJ, crowd moments) ----
    def people_status(self) -> dict:
        if self.job is None:
            return {"state": "no_set", "fraction": 0.0, "error": ""}
        with self.lock:
            scan = dict(self.scan)
            step = self.prep["steps"].get("people", {}) if self.prep["job"] == str(self.job.dir) else {}
        if scan["job"] and scan["job"] != str(self.job.dir):
            scan = {"running": False, "fraction": 0.0, "error": "", "job": ""}
        if scan["running"]:
            state = "scanning"
        elif scan["error"]:
            state = "failed"
        elif not (self.job.dir / "review.mp4").is_file():
            state = "no_review_copy"
        elif not needs_scan(self.job):
            state = "done"
        elif not self.settings()["people"]["auto"]:
            state = "off"
        elif step.get("state") == "failed":   # it failed while the set was got ready
            return {"state": "failed", "fraction": 0.0, "error": step.get("error") or "no reason given"}
        else:
            state = "waiting"
        return {"state": state, "fraction": scan["fraction"], "error": scan["error"]}

    def start_people_scan(self) -> bool:
        """Start the scan in the background if the switch is on and the set needs one; False if nothing started."""
        job = self.job
        if job is None or not self.settings()["people"]["auto"] or not needs_scan(job):
            return False
        with self.lock:
            if self.scan["running"] or (self.prep["running"] and self.prep["job"] == str(job.dir)):
                return False
            self.scan = {"running": True, "fraction": 0.0, "error": "", "job": str(job.dir)}
            self.scan_stop.clear()
        threading.Thread(target=self._run_scan, args=(job,), daemon=True).start()
        return True

    def _run_scan(self, job: Job) -> None:
        def progress(f: float) -> None:
            with self.lock:
                self.scan["fraction"] = float(f)
        error, done = "", None
        try:
            done = self.scanner(job, on_progress=progress, should_cancel=self.scan_stop.is_set)
        except Exception as e:  # noqa: BLE001  shown on the screen; the scan can be tried again
            error = str(e) or type(e).__name__
        with self.lock:
            self.scan = {"running": False, "fraction": 0.0 if error else self.scan["fraction"], "error": error,
                         "job": str(job.dir)}
        if done is not None and job.audio_wav.is_file() and job.analysis_json.is_file():
            self.start_prepare(job)   # a set that was ready before: its crowd moments and screen are brought up to date
        now = self.job
        if now is not None and (now.dir != job.dir or done is None and not error):
            self.start_people_scan()  # asked for while this one was still stopping (another set opened, or off and on)

    # ---- export ----
    def busy(self) -> bool:
        """Working on something that mustn't be cut off: an export, a set getting ready, or a people scan."""
        with self.lock:
            return bool(self.status["running"] or self.prep["running"] or self.scan["running"])

    def export_status(self) -> dict:
        with self.lock:
            return json.loads(json.dumps(self.status))

    def start_export(self, data) -> tuple[int, dict]:
        clips = data.get("clips") if isinstance(data, dict) else None
        if not isinstance(clips, list) or not clips or len(clips) > MAX_CLIPS:
            return 400, {"error": "no clips to export"}
        try:
            specs = [_clip_spec(c, self.job.dir, self.logos) for c in clips]
        except ValueError as e:
            return 400, {"error": f"bad clip: {e}"}
        s = self.settings()   # everything read first: once it says "running", only the export itself can end that
        settings, root = ExportSettings.from_dict(s["export"]), self.export_root()
        brand = self._brand(s, settings)
        with self.lock:
            if self.status["running"]:
                return 409, {"error": "an export is already running"}
            self.status = {**self._idle(), "running": True, "total": len(specs)}
        self.cancel.clear()
        threading.Thread(target=self._run_export, args=(specs, settings, root, brand), daemon=True).start()
        return 202, self.export_status()

    def _event(self, e: dict) -> None:
        with self.lock:
            st = self.status
            kind = e.get("kind")
            if kind == "clip":
                st.update(n=e["n"], total=e["total"], name=e["name"], fraction=0.0)
            elif kind == "progress":
                st["fraction"] = float(e.get("fraction", 0.0))
            elif kind == "checked":
                st["clips"].append({"name": e["name"], "problems": e.get("problems", []), "seconds": e.get("seconds", 0),
                                    "n": e["n"], "raw": bool(e.get("raw"))})
                st["fraction"] = 1.0
            elif kind in ("info", "error"):
                st["messages"].append(e.get("message", ""))
            elif kind == "done":
                st["folder"] = e.get("folder", "")

    def _brand(self, s: dict, settings: ExportSettings):
        """The set's part of what goes on top of its clips, kept with its decisions: its who-and-where line and that line's
        look. No logo: each clip picks its own."""
        from .brand import BrandSpec, line_style

        doc = self.review() or {}
        who = doc.get("who")
        who = who.strip()[:120] if isinstance(who, str) else ""
        return BrandSpec(who=who, logo=None, end_card=settings.end_card,
                         line=line_style(doc.get("line")), corner=s["export"]["brand_corner"],
                         size=s["export"]["brand_size"])

    def _run_export(self, specs, settings, root, brand=None) -> None:
        try:
            res = self.exporter(self.job.source, specs, settings, root, on_event=self._event, brand=brand,
                                should_cancel=self.cancel.is_set)
            with self.lock:
                self.status.update(running=False, finished=True, ok=res.ok, cancelled=res.cancelled,
                                   error=res.error, folder=str(res.folder), encoder=res.encoder,
                                   clips=[{"name": c.path.name, "problems": c.problems, "seconds": c.seconds, "n": c.n, "raw": c.raw}
                                          for c in res.clips])
        except Exception as e:  # noqa: BLE001 - report anything to the screen rather than dying silently
            with self.lock:
                self.status.update(running=False, finished=True, ok=False, error=f"Export stopped: {e}")

    def open_folder(self, data) -> tuple[int, dict]:
        what = data.get("what") if isinstance(data, dict) else None
        if what == "last":
            folder = Path(self.export_status()["folder"]) if self.export_status()["folder"] else None
        elif what == "exports":
            folder = self.export_root()
        else:
            return 400, {"error": "open what?"}
        if not folder or not folder.is_dir():
            return 404, {"error": "that folder doesn't exist yet"}
        self.opener(folder)
        return 200, {"opened": str(folder)}
