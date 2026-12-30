"""Captions.

Words come from the clip's voice, heard on this computer by faster-whisper's small model (nothing is sent anywhere), or
are typed. They are grouped into short lines, every one editable on the review screen. The export burns them
in with FFmpeg's subtitle renderer (libass) from an ASS file: one font, from ui\\fonts\\captions or the person's own
(the screen draws the same files), a colour, a size, a backdrop (none, outline, shadow, a box behind the words, or a bar across the frame),
and either whole lines with hard cuts or each word appearing as it is said in a highlight colour. No pops, bounces or
fades (brand file 13). Sizes and places are in 1080x1920 units and scale to the export size.
"""

from __future__ import annotations

import re
import shutil
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from .looks import CLEAR, words_bottom
from .paths import ROOT, bundled_model, data_dir

FONT_DIR = ROOT / "ui" / "fonts" / "captions"
FONTS = {   # key: (label on the screen, file): the ones that come with the app, all SIL Open Font License (OFL-*.txt)
    "russo": ("Russo One", "RussoOne-Regular.ttf"),
    "anton": ("Anton", "Anton-Regular.ttf"),
    "bebas": ("Bebas Neue", "BebasNeue-Regular.ttf"),
    "khand": ("Khand", "Khand.otf"),
    "poppins": ("Poppins", "Poppins-SemiBold.ttf"),
    "krona": ("Krona One", "KronaOne-Regular.ttf"),
    "archivo": ("Archivo Black", "ArchivoBlack-Regular.ttf"),
    "lilita": ("Lilita One", "LilitaOne-Regular.ttf"),
    "stencil-one": ("Saira Stencil", "SairaStencilOne-Regular.ttf"),
    "silkscreen": ("Silkscreen (pixels)", "Silkscreen-Bold.ttf"),
    "knewave": ("Knewave (marker)", "Knewave-Regular.ttf"),
    "caveat": ("Caveat Brush", "CaveatBrush-Regular.ttf"),
    "abril": ("Abril Fatface", "AbrilFatface-Regular.ttf"),
}
DEFAULT_FONTS = ("nippo", "russo")   # the first of these there is
MODEL = "small"
MODEL_REPO = "Systran/faster-whisper-small"
FW, FH = 1080, 1920
USABLE = 0.84 * FW          # a line may run this wide before it wraps
PLACE = (0.5, 0.68)         # the middle of the captions: low, but above the bottom sixth


# ---- fonts ----

def _name(data: bytes, t: int, want: int) -> str:
    _, count, str_off = struct.unpack(">HHH", data[t:t + 6])
    found = {}
    for i in range(count):
        pid, eid, lid, nid, length, off = struct.unpack(">HHHHHH", data[t + 6 + 12 * i:t + 18 + 12 * i])
        if nid != want:
            continue
        raw = data[t + str_off + off:t + str_off + off + length]
        found[(pid, lid)] = raw.decode("utf-16-be", "replace") if pid in (0, 3) else raw.decode("latin-1")
    for key in ((3, 0x409), (1, 0)):
        if key in found:
            return found[key]
    return next(iter(found.values()), "")


def own_fonts() -> dict[str, tuple[str, Path]]:
    """The fonts the person put in their data folder's fonts\\, by their file's name; one that can't be read is left out."""
    out = {}
    try:
        found = sorted(p for p in (data_dir() / "fonts").iterdir() if p.suffix.lower() in (".ttf", ".otf"))
    except OSError:
        return {}
    for p in found:
        key = re.sub(r"[^a-z0-9]+", "-", p.stem.lower()).strip("-")
        try:
            name = _measure(p, p.stat().st_mtime_ns)["name"]
        except (OSError, KeyError, struct.error, ZeroDivisionError):
            continue
        if key and name:
            out[key] = (name, p)
    return out


def all_fonts() -> dict[str, tuple[str, Path]]:
    """Every font there is to pick, {key: (label, file)}: the person's own first."""
    own = own_fonts()
    return {**own, **{k: (label, FONT_DIR / file) for k, (label, file) in FONTS.items() if k not in own}}


def default_font() -> str:
    own = own_fonts()
    return next(k for k in DEFAULT_FONTS if k in own or k in FONTS)


@lru_cache(maxsize=None)
def _measure(path: Path, _changed: int) -> dict:
    """The font's family name and whether it is bold (what the ASS file asks for: libass looks fonts up by family
    and weight, and a full name like "Nippo Bold" quietly falls back to Arial), its PostScript name (what libass
    reports picking), and per em: its line height as libass sets it (the OS/2 Windows ascent and descent) and its
    average letter width, for wrapping."""
    data = path.read_bytes()
    n = struct.unpack(">H", data[4:6])[0]
    tables = {data[12 + 16 * i:16 + 16 * i].decode("latin-1"): struct.unpack(">I", data[20 + 16 * i:24 + 16 * i])[0]
              for i in range(n)}
    upm = struct.unpack(">H", data[tables["head"] + 18:tables["head"] + 20])[0]
    os2 = tables["OS/2"]
    avg, weight = struct.unpack(">hH", data[os2 + 2:os2 + 6])
    win = sum(struct.unpack(">HH", data[os2 + 74:os2 + 78]))
    if not win:
        asc, desc = struct.unpack(">hh", data[tables["hhea"] + 4:tables["hhea"] + 8])
        win = asc - desc
    return {"name": _name(data, tables["name"], 1), "ps": _name(data, tables["name"], 6), "bold": weight >= 600,
            "lh": round(win / upm, 4), "wide": round(avg / upm, 4)}


def font_info(key: str) -> dict:
    """What the export and the screen need to know about a font (_measure), and where the screen finds it."""
    label, path = all_fonts()[key]
    url = f"fonts/captions/{path.name}" if path.parent == FONT_DIR else f"own-fonts/{quote(path.name)}"
    return {"key": key, "label": label, "url": url, **_measure(path, path.stat().st_mtime_ns)}


def fonts_list() -> list[dict]:
    return [font_info(k) for k in all_fonts()]


# ---- style ----

def _hex(v, default: str) -> str:
    return v.upper() if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else default


@dataclass
class CaptionStyle:
    font: str = field(default_factory=default_font)
    color: str = "#F4EAE0"       # cream
    size: int = 64               # letter size (em) in 1080-wide pixels
    back: str = "box"            # none · outline · shadow · box · bar
    back_color: str = "#07060A"  # near-black
    back_opacity: float = 0.88
    mode: str = "line"           # line: whole lines, hard cuts · word: each word as it is said
    hi: str = "#FF5A1F"          # the word being said, in word mode

    @classmethod
    def from_dict(cls, d: dict | None) -> "CaptionStyle":
        d, s = d or {}, cls()
        s.font = d.get("font") if d.get("font") in all_fonts() else s.font
        s.color = _hex(d.get("color"), s.color)
        s.back_color = _hex(d.get("backColor"), s.back_color)
        s.hi = _hex(d.get("hi"), s.hi)
        size = d.get("size")
        if isinstance(size, (int, float)) and not isinstance(size, bool):
            s.size = int(min(140, max(28, size)))
        op = d.get("backOpacity")
        if isinstance(op, (int, float)) and not isinstance(op, bool):
            s.back_opacity = float(min(1.0, max(0.0, op)))
        s.back = d.get("back") if d.get("back") in ("none", "outline", "shadow", "box", "bar") else s.back
        s.mode = d.get("mode") if d.get("mode") in ("line", "word") else s.mode
        return s


# ---- words to lines ----

def _bare(s: str) -> str:
    return re.sub(r"[\W_]+", "", s.lower())


def spellings() -> dict[str, str]:
    """The person's own names, {as heard, bare letters: as written}, from spellings.txt in their data folder."""
    try:
        text = (data_dir() / "spellings.txt").read_text(encoding="utf-8-sig")
    except (OSError, ValueError):
        return {}
    pairs = [l.split("=", 1) for l in text.splitlines() if "=" in l and not l.lstrip().startswith("#")]
    return {_bare(a): b.strip() for a, b in pairs if _bare(a) and b.strip()}


def fix_words(words: list[dict]) -> list[dict]:
    """The person's own names, spelled their way however the speech model heard them (one word, or up to four)."""
    own, out, i = spellings(), [], 0
    while i < len(words):
        for n in range(min(4, len(words) - i), 0, -1):
            run = words[i:i + n]
            name = own.get("".join(_bare(w["w"]) for w in run))
            if name:
                out.append({**run[0], "w": name + re.search(r"\W*$", run[-1]["w"])[0], "e": run[-1]["e"]})
                i += n
                break
        else:
            out.append(dict(words[i]))
            i += 1
    return out


def group_lines(words: list[dict], max_chars: int = 32, gap: float = 0.5, max_len: float = 4.0) -> list[dict]:
    """Short lines: a new one after a pause, a full stop, or when the line would get long."""
    lines: list[list[dict]] = []
    for w in words:
        cur = lines[-1] if lines else None
        if (cur is None or w["s"] - cur[-1]["e"] > gap or re.search(r"[.!?]$", cur[-1]["w"])
                or len(" ".join(x["w"] for x in cur + [w])) > max_chars or w["e"] - cur[0]["s"] > max_len):
            lines.append([w])
        else:
            cur.append(w)
    out = []
    for i, ws in enumerate(lines):
        nxt = lines[i + 1][0]["s"] if i + 1 < len(lines) else None
        end = ws[-1]["e"] + 0.3
        out.append({"text": " ".join(w["w"] for w in ws), "s": ws[0]["s"],
                    "e": round(min(end, nxt) if nxt is not None else end, 2), "words": ws})
    return out


def rows(text: str, max_chars: int) -> list[str]:
    """Wrap a line to the frame's width, word by word."""
    out: list[str] = []
    for word in text.split():
        if out and len(out[-1]) + 1 + len(word) <= max_chars:
            out[-1] += " " + word
        else:
            out.append(word)
    return out or [""]


def max_chars(style: CaptionStyle) -> int:
    return max(8, int(USABLE / (style.size * font_info(style.font)["wide"])))


# ---- hearing the voice ----

def model_source() -> str:
    """The speech model that came with the app, or the one this computer downloaded."""
    return bundled_model("faster-whisper-small") or MODEL


def model_ready() -> bool:
    if model_source() != MODEL:
        return True
    try:
        from huggingface_hub import try_to_load_from_cache

        return isinstance(try_to_load_from_cache(MODEL_REPO, "model.bin"), str)
    except Exception:  # noqa: BLE001 - no library, no cache: not ready
        return False


@lru_cache(maxsize=1)
def _model():
    import sys
    import types

    try:
        import av  # noqa: F401
    except ImportError:         # left out of an installed MixClip: faster-whisper only needs it to open sound files itself
        sys.modules["av"] = types.ModuleType("av")
    from faster_whisper import WhisperModel

    return WhisperModel(model_source(), device="cpu", compute_type="int8", local_files_only=True)


def transcribe(wav: Path) -> list[dict]:
    """Timed words, [{w, s, e}], from a voice recording; on this computer only."""
    import librosa
    import soundfile as sf

    x, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    y = librosa.resample(x.mean(axis=1), orig_sr=sr, target_sr=16000)
    segs, _ = _model().transcribe(y, word_timestamps=True, vad_filter=True, language="en")
    words = [{"w": w.word.strip(), "s": round(float(w.start), 2), "e": round(float(w.end), 2)}
             for s in segs for w in (s.words or []) if w.word.strip()]
    return fix_words(words)


# ---- the ASS file ----

def _t(x: float) -> str:
    cs = max(0, round(x * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _bgr(hex_: str, opacity: float = 1.0) -> str:
    r, g, b = hex_[1:3], hex_[3:5], hex_[5:7]
    return f"&H{round((1 - opacity) * 255):02X}{b}{g}{r}"


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("\\", "/").replace("{", "(").replace("}", ")")).strip()


def _timed_words(line: dict) -> list[dict]:
    """The line's words with times: the voice's, if the words still match, else spread evenly over the line."""
    text = _clean(line.get("text", "")).split()
    ws = line.get("words") or []
    if len(ws) == len(text) and ws:
        return [{"w": t, "s": float(w["s"]), "e": float(w["e"])} for t, w in zip(text, ws)]
    s, e = float(line["s"]), float(line["e"])
    step = (e - s) / max(1, len(text))
    return [{"w": t, "s": s + i * step, "e": s + (i + 1) * step} for i, t in enumerate(text)]


def shown_lines(lines: list[dict]) -> list[dict]:
    """The lines in time order, each ending when the next one starts: one line on the frame at a time, as the screen's
    preview shows them (voice.js lineAt)."""
    out = sorted((dict(l) for l in lines), key=lambda l: float(l["s"]))
    for a, b in zip(out, out[1:]):
        a["until"] = min(float(a["e"]), float(b["s"]))
    return out


def ass_document(caps: dict, box: tuple | None = None) -> str:
    """box: where the clip's look puts the picture (looks.py), None for full screen. Captions that weren't given a place
    then end where the look has its words, every line on the same bottom edge."""
    st = CaptionStyle.from_dict(caps.get("style"))
    info = font_info(st.font)
    place = caps.get("place")
    cx, cy = (place if isinstance(place, (list, tuple)) and len(place) == 2 else PLACE)
    x, y = round(min(1, max(0, cx)) * FW), round(min(1, max(0, cy)) * FH)
    fs = round(st.size * info["lh"], 1)
    back = _bgr(st.back_color, st.back_opacity)
    bs, outline, shadow = 1, 0.0, 0.0
    if st.back == "outline":
        outline = max(2.0, round(st.size * 0.07, 1))
    elif st.back == "shadow":
        shadow = max(2.0, round(st.size * 0.06, 1))
    elif st.back == "box":
        bs, outline = 3, round(st.size * 0.22, 1)   # the box's padding
    pad = {"box": outline, "bar": st.size * 0.3}.get(st.back, 0)
    spot = words_bottom(box) if box and not (isinstance(place, (list, tuple)) and len(place) == 2) else None
    head = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {FW}", f"PlayResY: {FH}", "WrapStyle: 2",
            "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
            "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
            "MarginR, MarginV, Encoding",
            f"Style: Cap,{info['name']},{fs},{_bgr(st.color)},{_bgr(st.color)},{back},{back},{-1 if info['bold'] else 0},"
            f"0,0,0,100,100,0,0,"
            f"{bs},{outline},{shadow},5,0,0,0,1", "", "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    events = []
    limit = max_chars(st)
    hide = "\\1a&HFF&" if st.back == "box" else "\\alpha&HFF&"
    base = _bgr(st.color)[4:]
    for line in shown_lines(caps.get("lines") or []):
        ws = _timed_words(line)
        if not ws:
            continue
        s, e = float(line["s"]), float(line.get("until", line["e"]))   # words spread over the line as typed, shown until e
        if e <= s:
            continue
        said = " ".join(w["w"] for w in ws)
        rws = rows(said, max(8, int(limit / 1.2)) if box and said == said.upper() else limit)   # capitals run wider
        if spot:
            half = len(rws) * fs / 2 + pad
            y = round(max(CLEAR[1] + half, spot - half))
        if st.back == "bar":
            pad = st.size * 0.3
            bh = round(len(rws) * fs + 2 * pad)
            top = round(y - bh / 2)
            events.append(f"Dialogue: 0,{_t(s)},{_t(e)},Cap,,0,0,0,,{{\\an7\\pos(0,{top})\\p1\\bord0\\shad0"
                          f"\\1c&H{back[4:]}&\\1a&H{back[2:4]}&}}m 0 0 l {FW} 0 l {FW} {bh} l 0 {bh}{{\\p0}}")
        breaks, k = set(), 0   # the word index each new row starts at
        for r in rws[:-1]:
            k += len(r.split())
            breaks.add(k)
        pos = f"{{\\an5\\pos({x},{y})}}"
        if st.mode == "line":
            events.append(f"Dialogue: 1,{_t(s)},{_t(e)},Cap,,0,0,0,,{pos}" + "\\N".join(rws))
            continue
        for i, w in enumerate(ws):
            t0, t1 = max(s, w["s"]) if i else s, (min(e, ws[i + 1]["s"]) if i + 1 < len(ws) else e)
            if t1 <= t0:
                continue
            text = ""
            for j, v in enumerate(ws):
                sep = "" if j == 0 else ("\\N" if j in breaks else " ")
                if j == i:
                    text += f"{sep}{{\\1c&H{_bgr(st.hi)[4:]}&}}{v['w']}{{\\1c&H{base}&}}"
                elif j == i + 1:
                    text += f"{{{hide}}}{sep}{v['w']}"
                else:
                    text += f"{sep}{v['w']}"
            events.append(f"Dialogue: 1,{_t(t0)},{_t(t1)},Cap,,0,0,0,,{pos}{text}")
    return "\n".join(head + events) + "\n"


def write_ass(caps: dict, work: Path, box: tuple | None = None) -> str:
    """captions.ass and its font (in fonts\\) beside FFmpeg; returns the file's name, relative to `work`."""
    st = CaptionStyle.from_dict(caps.get("style"))
    (work / "fonts").mkdir(exist_ok=True)
    font = all_fonts()[st.font][1]
    shutil.copyfile(font, work / "fonts" / font.name)
    (work / "captions.ass").write_text(ass_document(caps, box), encoding="utf-8")
    return "captions.ass"
