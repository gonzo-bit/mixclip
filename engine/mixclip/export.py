"""Export: the kept clips, cut from the 4K original, vertical, on their bars.

Each clip is cut with an accurate seek, cropped to the 9:16 window the user placed, scaled to the export size and
encoded on the graphics card (NVENC), falling back to the processor (x264) if the card refuses. The source's frame rate
is kept. Audio is brought to a loudness target in two passes (measure, then apply) and faded in and out over a beat at
the clip's own tempo. Every clip is probed afterwards: wrong length, audio out of step with the picture or the wrong
size gets the clip flagged, never kept silently. A clip with a logo, words, captions or a voice is one file with them on;
a raw copy beside it is a setting (off), and is kept anyway if putting them on fails. Every export goes into the same folder and takes the next numbers there,
so nothing is overwritten.

The approach follows BridgeClip's rendering_service (MIT, Copyright (c) 2026 BridgeMind); the code here is new.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Callable

from . import files
from .follow import pan_at
from .looks import BLUR, front_box, wide_window, wider

TYPE_NAME = {"drop": "drop", "rewind": "stop", "blend": "blend", "crowd": "crowd",
             "own": "pick"}   # own: a clip made from scratch on the review screen
SIZES = {1080: 1920, 720: 1280}
HDR = ("arib-std-b67", "smpte2084")   # HLG and PQ, as FFmpeg names them
QUALITY = {  # (NVENC constant quality, x264 CRF, x264 preset)
    "high": (19, 18, "slow"),
    "balanced": (23, 21, "medium"),
    "small": (27, 24, "medium"),
}


@dataclass
class ExportSettings:
    width: int = 1080
    height: int = 1920
    quality: str = "high"
    encoder: str = "auto"  # auto: graphics card, then processor · gpu · cpu
    fade_beats: float = 1.0
    loudness: bool = True
    lufs: float = -14.0
    true_peak: float = -1.5
    end_card: bool = False   # a clip with a logo ends on it, big, over the last two bars
    brand_corner: str = "tl"  # where the logo and line sit: tl tr bl br (a clip can move them)
    brand_size: str = "m"     # s m l
    raw_copy: bool = False    # also keep each edited clip without its logo, words, captions and voice ("… - Raw.mp4")
    auto_name: bool = True    # "<the mix> - Clip 01 - Drop.mp4"; off: "clip_01_drop_1-40.mp4"

    @classmethod
    def from_dict(cls, d: dict | None) -> "ExportSettings":
        d = d or {}
        s = cls()
        if d.get("width") in SIZES:
            s.width, s.height = int(d["width"]), SIZES[int(d["width"])]
        if d.get("quality") in QUALITY:
            s.quality = d["quality"]
        if d.get("encoder") in ("auto", "gpu", "cpu"):
            s.encoder = d["encoder"]
        if d.get("brand_corner") in ("tl", "tr", "bl", "br"):
            s.brand_corner = d["brand_corner"]
        if d.get("brand_size") in ("s", "m", "l"):
            s.brand_size = d["brand_size"]
        for name in ("loudness", "end_card", "auto_name", "raw_copy"):
            if isinstance(d.get(name), bool):
                setattr(s, name, d[name])
        for name, lo, hi in (("fade_beats", 0.0, 4.0), ("lufs", -24.0, -6.0), ("true_peak", -3.0, -0.5)):
            v = d.get(name)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                setattr(s, name, float(min(hi, max(lo, v))))
        return s

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class ClipSpec:
    start: float
    end: float
    crop_x: float
    bpm: float
    type: str
    set_time: float
    bars: int
    fade: bool = True
    loud: bool = True
    pan: list | None = None   # keyframes [set time, crop position]; none or one = a still frame
    who: str | None = None    # the words on this clip: None = the set's line, "" = none
    logo: str | None = None   # this clip's logo file from the shelf; None = no logo
    place: tuple | None = None   # where this clip's logo and line sit (fractions of the frame); None = the corner
    voice: dict | None = None    # {"file": WAV path, "at": seconds into the clip, "len": seconds} (voice.py)
    caps: dict | None = None     # {"lines": [...], "style": {...}, "place": [x, y] or None} (captions.py)
    look: str = "full"           # how the picture fills the frame (looks.py)
    box: tuple | None = None     # where the look puts the picture; worked out from the video when it is exported
    missing: str = ""            # something the clip should have had but can't: told with the finished clip

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class ExportedClip:
    n: int
    spec: ClipSpec
    path: Path
    problems: list[str] = field(default_factory=list)
    seconds: float = 0.0
    raw: bool = False   # the copy without the logo, words, captions and voice


@dataclass
class ExportResult:
    folder: Path
    clips: list[ExportedClip] = field(default_factory=list)
    encoder: str = ""
    cancelled: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.cancelled and not self.error and all(not c.problems for c in self.clips)


# ---- the pieces ----

def crop_window(src_w: int, src_h: int, crop_x: float) -> tuple[int, int, int]:
    """(x, width, height) of the 9:16 window; crop_x 0 = left edge, 1 = right edge, as on the screen. It is as high as
    the picture, unless the picture is narrower than 9:16 (a tall phone): then it is as wide, and the middle of its height."""
    w, h = 2 * round(src_h * 9 / 32), src_h
    if w > src_w:
        w = src_w - src_w % 2
        h = min(src_h, 2 * round(w * 8 / 9))
    x = 2 * round(min(1.0, max(0.0, crop_x)) * (src_w - w) / 2)
    return int(min(max(0, x), src_w - w)), int(w), int(h)


def to_sdr(info: dict) -> str:
    """HDR (an iPhone's HLG, or PQ) brought down to ordinary video; "" for anything else. Ends with a comma."""
    if info.get("hdr") not in HDR:
        return ""
    return (f"zscale=tin={info['hdr']}:pin=bt2020:min=bt2020nc:t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,")


def clip_moves(spec: ClipSpec) -> list[list[float]]:
    """The clip's keyframes in clip time (0 = its first frame), with the position at both ends; one point = still."""
    if not spec.pan:
        return [[0.0, spec.crop_x]]
    pan = sorted(spec.pan)
    pts = [[0.0, pan_at(pan, spec.start)]]
    pts += [[t - spec.start, x] for t, x in pan if spec.start < t < spec.end]
    pts.append([spec.duration, pan_at(pan, spec.end)])
    return [pts[0]] if max(x for _, x in pts) - min(x for _, x in pts) < 1e-4 else pts


def _moving_x(pts: list[list[float]]) -> str:
    """The position as an ffmpeg expression of t (seconds into the clip): smoothstep between keyframes, as pan_at."""
    expr = f"{pts[-1][1]:.5f}"
    for (t0, x0), (t1, x1) in reversed(list(zip(pts, pts[1:]))):
        u = f"((t-{t0:.4f})/{max(t1 - t0, 1e-3):.4f})"
        expr = f"if(lt(t,{t1:.4f}),{x0:.5f}+{x1 - x0:.5f}*{u}*{u}*(3-2*{u}),{expr})"
    return expr


def lead(spec: ClipSpec) -> float:
    """How much earlier than the cut the source is read: right after a jump, some files' first sound can't be decoded
    (up to 0.2 s measured), and the rest then slid up and played early. The lead is trimmed off in the filters."""
    return min(0.5, max(0.0, spec.start))


def source(spec: ClipSpec, src: Path) -> list[str]:
    """FFmpeg's input for a clip, its lead included."""
    return ["-ss", f"{spec.start - lead(spec):.3f}", "-t", f"{spec.duration + lead(spec):.3f}", "-i", str(src)]


def _crop(spec: ClipSpec, src_w: int, src_h: int, w: int, h: int) -> str:
    """A w x h window on the video, where the clip's position or moves put it."""
    pts = clip_moves(spec)
    x = 2 * round(min(1.0, max(0.0, pts[0][1])) * (src_w - w) / 2)
    y = 2 * round((src_h - h) / 4)
    return f"crop={w}:{h}:{min(x, src_w - w)}:{y}" if len(pts) == 1 else f"crop=w={w}:h={h}:x='(iw-ow)*({_moving_x(pts)})':y={y}"


def _front(spec: ClipSpec, src_w: int, src_h: int, w: int, h: int, sdr: str) -> str:
    """The picture in front of a look that isn't full screen, w x h."""
    crop = ""
    if spec.look.startswith("wide"):
        to = lambda x: wider(x, src_w, src_h)   # noqa: E731
        crop = _crop(replace(spec, crop_x=to(spec.crop_x), pan=spec.pan and [[t, to(x)] for t, x in spec.pan]),
                     src_w, src_h, *wide_window(src_w, src_h)) + ","
    return f"{crop}scale={w}:{h}:flags=lanczos,setsar=1,{sdr}format=yuv420p"


def video_filter(spec: ClipSpec, src_w: int, src_h: int, settings: ExportSettings, info: dict | None = None) -> str:
    info = info or {}
    _, w, h = crop_window(src_w, src_h, 0)
    crop, sdr = _crop(spec, src_w, src_h, w, h), to_sdr(info)
    square = f"scale={src_w}:{src_h},setsar=1," if info.get("squash") else ""   # a camcorder's narrow pixels, made square
    # the cut rarely falls on a frame: start the picture at 0 like the sound, within one frame of the cut
    start = f"trim=start={lead(spec):.3f},setpts=PTS-STARTPTS,{square}"
    box = front_box(spec.look, src_w, src_h)
    if box is None:
        return f"{start}{crop},scale={settings.width}:{settings.height}:flags=lanczos,setsar=1,{sdr}format=yuv420p"
    fx, fy, fw, fh = (2 * round(v * settings.width / 1080 / 2) for v in box)
    front = _front(spec, src_w, src_h, fw, fh, sdr)
    if spec.look.endswith("-black"):
        return f"{start}{front},pad={settings.width}:{settings.height}:{fx}:{fy}:black"
    (bw, bh), sigma, light = BLUR   # blurred small, which is quick and the same at every export size
    dark = f"lutyuv=y=(val-16)*{light}+16:u=(val-128)*{light}+128:v=(val-128)*{light}+128"
    return (f"{start}split[front][back];"
            f"[back]{crop},scale={bw}:{bh}:flags=area,setsar=1,{sdr}format=yuv420p,gblur=sigma={sigma},"
            f"scale={settings.width}:{settings.height}:flags=bicubic,{dark},setsar=1[blur];"
            f"[front]{front}[picture];[blur][picture]overlay={fx}:{fy},format=yuv420p")


def fade_seconds(spec: ClipSpec, settings: ExportSettings) -> float:
    if not spec.fade or settings.fade_beats <= 0 or spec.bpm <= 0:
        return 0.0
    return min(settings.fade_beats * 60.0 / spec.bpm, spec.duration / 4)


def audio_filter(spec: ClipSpec, settings: ExportSettings, measured: dict | None = None) -> str:
    # the sound keeps its own time against the cut; a part that really isn't there is silence
    parts = [f"atrim=start={lead(spec):.3f},asetpts=PTS-{lead(spec):.3f}/TB,aresample=async=1:first_pts=0"]
    if settings.loudness and spec.loud:
        target = f"I={settings.lufs:.1f}:TP={settings.true_peak:.1f}:LRA=11"
        if measured:
            parts.append(
                f"loudnorm={target}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
                f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
                f":offset={measured['target_offset']}:linear=true"
            )
        else:
            parts.append(f"loudnorm={target}")
        # the loudness step can stamp its last block up to 0.1 s late, and the clip's end was then cut early: count again
        parts.append("aresample=48000,asetpts=N/SR/TB")
    d = fade_seconds(spec, settings)
    if d > 0:
        parts.append(f"afade=t=in:st=0:d={d:.3f}")
        parts.append(f"afade=t=out:st={spec.duration - d:.3f}:d={d:.3f}")
    return ",".join(parts)


def mix_name(mix: str) -> str:
    """A mix's name as it can stand in a Windows file name; "" if nothing is left of it."""
    return " ".join(re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", mix).split())[:75].strip(" .")


def fit_mix(folder: Path, mix: str) -> str:
    """The mix's name, cut further when the folder is so deep that a clip's whole path would pass Windows' 260 letters."""
    mix = mix_name(mix)
    room = 250 - len(str(Path(folder).absolute())) - len("\\ - Clip 0000 - Crowd.top.part.mp4")
    return mix if len(mix) <= room else mix[:max(8, room)].strip(" .")


def next_number(folder: Path, mix: str = "") -> int:
    """The number an export's first clip gets: one after the highest this mix already has in the folder."""
    mix = mix_name(mix)
    pattern = re.compile((re.escape(mix) + r" - Clip (\d+) - .*\.mp4") if mix else r"clip_(\d+)_.*\.mp4", re.IGNORECASE)
    try:
        found = [pattern.fullmatch(p.name) for p in Path(folder).iterdir()]
    except OSError:
        return 1
    return max((int(m[1]) for m in found if m), default=0) + 1


def clip_filename(n: int, spec: ClipSpec, mix: str = "") -> str:
    """With a mix name: "<mix> - Clip 01 - Drop.mp4" (characters Windows refuses in a file name left out, a very long
    name cut). Without one: the plain "clip_01_drop_1-40.mp4"."""
    mix = mix_name(mix)
    if mix:
        return f"{mix} - Clip {n:02d} - {TYPE_NAME.get(spec.type, spec.type).capitalize()}.mp4"
    t = int(spec.set_time)
    return f"clip_{n:02d}_{TYPE_NAME.get(spec.type, spec.type)}_{t // 60}-{t % 60:02d}.mp4"


def _video_codec(encoder: str, quality: str) -> list[str]:
    cq, crf, preset = QUALITY.get(quality, QUALITY["high"])
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq", "-rc", "vbr", "-cq", str(cq), "-b:v", "0",
                "-profile:v", "high"]
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-profile:v", "high"]


# ---- running FFmpeg ----

def probe_source(src: Path, ffprobe: str = "ffprobe") -> dict:
    r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,sample_aspect_ratio,color_transfer"
                        ":stream_side_data=rotation:stream_tags=rotate",
                        "-show_entries", "format=duration", "-of", "json", str(src)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    num, den = (int(x) for x in s["r_frame_rate"].split("/"))
    w, h = int(s["width"]), int(s["height"])
    try:
        across, down = (int(x) for x in s.get("sample_aspect_ratio", "1:1").split(":"))
        pixel = across / down if across > 0 and down > 0 else 1.0
    except ValueError:
        pixel = 1.0
    squash = abs(pixel - 1) > 0.005
    if squash:                           # the size it is shown at, not the size it is stored at
        w = 2 * round(w * pixel / 2)
    turn = next((sd.get("rotation") for sd in s.get("side_data_list", []) if "rotation" in sd), None)
    if turn is None:
        turn = (s.get("tags") or {}).get("rotate", 0)
    try:
        if round(float(turn)) % 180 == 90:   # filmed upright on a phone: FFmpeg turns it before cropping
            w, h = h, w
    except (TypeError, ValueError):
        pass
    return {"width": w, "height": h, "fps": num / den, "duration": float(j["format"]["duration"]), "squash": squash,
            "hdr": s["color_transfer"] if s.get("color_transfer") in HDR else ""}


def measure_loudness(src: Path, spec: ClipSpec, settings: ExportSettings, ffmpeg: str = "ffmpeg") -> dict | None:
    af = f"loudnorm=I={settings.lufs:.1f}:TP={settings.true_peak:.1f}:LRA=11:print_format=json"
    r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", *source(spec, src),
                        "-vn", "-af", f"atrim=start={lead(spec):.3f},{af}", "-f", "null", "-"], capture_output=True, text=True, encoding="utf-8", errors="replace")
    text = r.stderr
    start, end = text.rfind("{"), text.rfind("}")
    if r.returncode != 0 or start < 0 or end < start:
        return None
    try:
        m = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    if m.get("input_i") in (None, "-inf") or m.get("input_tp") in (None, "-inf"):
        return None  # silence: nothing to measure, the single-pass filter copes
    return m


def check_clip(path: Path, spec: ClipSpec, settings: ExportSettings, fps: float, ffprobe: str = "ffprobe") -> list[str]:
    try:
        r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,width,height,duration,avg_frame_rate",
                            "-of", "json", str(path)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
        streams = {s["codec_type"]: s for s in json.loads(r.stdout)["streams"]}
    except (subprocess.CalledProcessError, json.JSONDecodeError, KeyError):
        return ["the file could not be read back"]
    problems = []
    v, a = streams.get("video"), streams.get("audio")
    if not v:
        return ["no picture in the file"]
    if (int(v["width"]), int(v["height"])) != (settings.width, settings.height):
        problems.append(f"size is {v['width']}x{v['height']}, should be {settings.width}x{settings.height}")
    vd = float(v.get("duration", 0))
    frame = 1 / fps
    num, _, den = str(v.get("avg_frame_rate", "")).partition("/")
    real = int(num) / int(den) if num.isdigit() and den.isdigit() and int(den) else 0.0
    if 0 < real < 0.95 * fps:   # a phone's frame rate moves, and its file names the fastest: go by the frames really there
        frame = 1.5 / real
    if abs(vd - spec.duration) > frame + 0.002:
        problems.append(f"clip is {vd:.2f} s, should be {spec.duration:.2f} s ({spec.bars} bars)")
    if not a:
        problems.append("no sound in the file")
    elif abs(float(a.get("duration", 0)) - vd) > 0.05:
        problems.append(f"sound and picture differ in length by {abs(float(a['duration']) - vd):.2f} s")
    return problems


def _ready_folder(folder: Path) -> None:
    """Make the folder if needed and prove a file can be written there; OSError if not."""
    folder.mkdir(parents=True, exist_ok=True)
    probe = folder / f".mixclip-{uuid.uuid4().hex}.tmp"
    probe.write_bytes(b"")
    probe.unlink()


def _run(cmd: list[str], duration: float, on_progress: Callable[[float], None],
         should_cancel: Callable[[], bool]) -> tuple[int, str, bool]:
    """Run FFmpeg, reporting progress (0-1); returns (exit code, error text, cancelled).

    FFmpeg's error text goes to a temporary file, not a pipe: a damaged recording can make it write more than a pipe
    holds, and it would then wait forever for MixClip to read it. Stop is checked four times a second on its own, so
    it works even while FFmpeg says nothing."""
    with tempfile.TemporaryFile() as errf:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=errf, text=True, encoding="utf-8", errors="replace")
        cancelled = threading.Event()

        def watch():
            while p.poll() is None:
                if should_cancel():
                    cancelled.set()
                    p.kill()
                    return
                time.sleep(0.25)
        threading.Thread(target=watch, daemon=True).start()
        assert p.stdout is not None
        for line in p.stdout:
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    on_progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / max(duration, 1e-6)))
                except ValueError:
                    pass
        code = p.wait()
        errf.seek(0)
        err = errf.read().decode("utf-8", "replace")
    return code, err, cancelled.is_set()


def _last_line(text: str) -> str:
    return text.strip().splitlines()[-1] if text.strip() else "no message"


def export_clips(
    src: Path,
    specs: list[ClipSpec],
    settings: ExportSettings,
    out_root: Path,
    on_event: Callable[[dict], None] = lambda e: None,
    should_cancel: Callable[[], bool] = lambda: False,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    brand=None,   # a brand.BrandSpec: the set's line and look, and the end card
) -> ExportResult:
    from .brand import BrandSpec, make_branded, needs_copy

    src, out_root = Path(src), Path(out_root)
    look = brand if brand is not None else BrandSpec()
    result = ExportResult(folder=out_root)

    def fail(message):
        result.error = message
        on_event({"kind": "error", "message": message})
        return result
    if not src.is_file():
        return fail(f"Can't find the set's video at {src}: was it moved or renamed, or is its drive unplugged?")
    try:
        info = probe_source(src, ffprobe)
    except FileNotFoundError:
        return fail("MixClip needs FFmpeg to make clips, and it isn't on this computer")
    except (subprocess.CalledProcessError, OSError, KeyError, ValueError, IndexError, json.JSONDecodeError):
        return fail(f"MixClip can't read the set's video at {src}: is it a whole, playable video?")
    try:
        _ready_folder(out_root)
    except OSError:
        return fail(f"The export folder {out_root} isn't there, or can't be written to: is its drive plugged in? "
                    "Pick another folder in Settings if not.")
    encoders = ["libx264"] if settings.encoder == "cpu" else ["h264_nvenc"] if settings.encoder == "gpu" else ["h264_nvenc", "libx264"]
    total, mix = len(specs), fit_mix(out_root, src.stem) if settings.auto_name else ""
    first = next_number(out_root, mix)
    for n, spec in enumerate(specs, start=1):
        if should_cancel():
            result.cancelled = True
            break
        out = result.folder / clip_filename(first + n - 1, spec, mix)
        part = out.with_name(out.stem + ".part.mp4")   # renamed when whole: a cut-off file never looks finished
        on_event({"kind": "clip", "n": n, "total": total, "name": out.name})
        spec.box = front_box(spec.look, info["width"], info["height"])   # the words, logo and captions go by it
        t0 = time.time()
        measured = measure_loudness(src, spec, settings, ffmpeg) if settings.loudness and spec.loud else None
        cancelled, code, err = False, 1, ""
        for enc in list(encoders):
            cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y",
                   *source(spec, src),
                   "-map", "0:v:0", "-map", "0:a:0?",
                   "-vf", video_filter(spec, info["width"], info["height"], settings, info),
                   "-af", audio_filter(spec, settings, measured),
                   *_video_codec(enc, settings.quality),
                   "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                   "-t", f"{spec.duration:.3f}",  # again on the output: the loudness filter pads the sound
                   "-movflags", "+faststart",
                   "-progress", "pipe:1", "-nostats", str(part)]
            code, err, cancelled = _run(cmd, spec.duration,
                                        lambda f, n=n: on_event({"kind": "progress", "n": n, "total": total, "fraction": f}),
                                        should_cancel)
            if cancelled or code == 0:
                result.encoder = enc
                break
            if len(encoders) > 1 and enc == encoders[0]:
                encoders.remove(enc)  # the graphics card refused: the processor does the rest
                on_event({"kind": "info", "message": "The graphics card's encoder failed; using the processor instead."})
        if cancelled:
            part.unlink(missing_ok=True)
            result.cancelled = True
            break
        def keep(made: Path, path: Path, problems: list[str], raw: bool = False) -> None:
            """Put a made file in place under its name, and report it."""
            if made.is_file():
                files.replace(made, path)
            elif not problems:
                problems = [f"the finished clip isn't in {path.parent}: try a folder with a shorter path"]
            clip = ExportedClip(n, spec, path, problems, 0.0 if raw and len(problems) == 0 else round(time.time() - t0, 1), raw)
            result.clips.append(clip)
            on_event({"kind": "checked", "n": n, "total": total, "name": path.name, "problems": problems,
                      "seconds": clip.seconds, "raw": raw})

        if code != 0:
            part.unlink(missing_ok=True)
            keep(part, out, [f"FFmpeg failed: {_last_line(err)}"])
            continue
        told = [spec.missing] if spec.missing else []
        if not needs_copy(spec, look):
            keep(part, out, check_clip(part, spec, settings, info["fps"], ffprobe) + told)
            continue
        if should_cancel():   # stopped before the edits went on: no half-done clip is left
            part.unlink(missing_ok=True)
            result.cancelled = True
            break
        # something goes on top: the clip gets it, and the raw one is kept only if asked for (or if this fails)
        raw_out = out.with_name(out.stem + (" - Raw.mp4" if mix_name(mix) else "_raw.mp4"))
        bpart = out.with_name(out.stem + ".top.part.mp4")
        try:
            bcode, berr = make_branded(part, bpart, spec, look, settings, result.encoder or encoders[-1], ffmpeg)
        except (OSError, ValueError) as exc:   # a logo or voice file that has gone, say
            bcode, berr = 1, str(exc)
        if bcode != 0 or not bpart.is_file():
            bpart.unlink(missing_ok=True)
            keep(part, raw_out, [f"the logo, words, captions or voice couldn't be added, so the raw clip was kept: {_last_line(berr)}"], raw=True)
            continue
        problems = check_clip(bpart, spec, settings, info["fps"], ffprobe)
        keep(bpart, out, problems + told)
        if settings.raw_copy or problems:
            keep(part, raw_out, check_clip(part, spec, settings, info["fps"], ffprobe), raw=True)
        else:
            part.unlink(missing_ok=True)
    on_event({"kind": "done", "ok": result.ok, "cancelled": result.cancelled, "folder": str(result.folder),
              "count": len(result.clips)})
    return result
