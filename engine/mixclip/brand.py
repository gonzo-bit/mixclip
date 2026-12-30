"""Part 2, what goes on top of a clip: made from the raw cut, whenever the clip has anything on it. The clip
itself carries it; the raw copy beside it is a setting, off by default.

What can go on it:
  * a logo from the shelf (logos.py), the set's or the clip's own, small in a corner, still the whole clip, its own
    shape kept (never stretched), no more than 215 px tall at 1080 wide;
  * one "who and where" line typed per set (a clip may have its own words, or none), in a look kept per set: font,
    colour, backdrop (cream on a near-black box to start);
  * optionally an end card: over the last two bars the footage darkens and the logo sits big in the middle, cut in
    hard on the bar (the corner logo and line go, so the frame has one hero);
  * the clip's captions and voice (captions.py, voice.py).
Layout: text out of the bottom sixth and the right edge, nothing over the middle where the DJ is, hard cuts, no glows,
no moves.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .export import ClipSpec, ExportSettings, _video_codec
from .looks import CLEAR, front_box, words_bottom
from .voice import audio_graph

LINE_DEFAULT = {"color": "#F4EAE0", "back": "box", "backColor": "#07060A", "backOpacity": 0.88,
                "align": "center"}   # how the words line up with the logo; the font is captions.default_font()
LINE_BACKS = ("none", "outline", "shadow", "box")
LINE_ALIGNS = ("left", "center", "right")
_HEX = re.compile(r"#[0-9A-Fa-f]{6}")


def line_style(d) -> dict:
    """The line's look, each piece checked on its own and falling back to the default."""
    from .captions import all_fonts, default_font

    d = d if isinstance(d, dict) else {}
    out = {"font": d["font"] if d.get("font") in all_fonts() else default_font(), **LINE_DEFAULT}
    for k in ("color", "backColor"):
        if isinstance(d.get(k), str) and _HEX.fullmatch(d[k]):
            out[k] = d[k].upper()
    if d.get("back") in LINE_BACKS:
        out["back"] = d["back"]
    if d.get("align") in LINE_ALIGNS:
        out["align"] = d["align"]
    op = d.get("backOpacity")
    if isinstance(op, (int, float)) and not isinstance(op, bool):
        out["backOpacity"] = round(min(1.0, max(0.0, float(op))), 2)
    return out


@dataclass
class BrandSpec:
    who: str = ""
    logo: Path | None = None   # the set's logo from the shelf; None: no logo
    end_card: bool = False
    line: dict = field(default_factory=lambda: dict(LINE_DEFAULT))   # the who-and-where line's look
    corner: str = "tl"   # tl tr bl br; a clip's own place wins
    size: str = "m"      # s m l
    show: bool = True    # False: no logo, line or end card, whatever the set has


SIZES = {"s": 0.75, "m": 1.0, "l": 1.3}


MAX_WORDS = 80   # characters of who-and-where line; the screen's box stops there too


def words(spec: ClipSpec, brand: BrandSpec) -> str:
    """The line this clip carries: its own words if it has them (even none), else the set's."""
    return (spec.who if spec.who is not None else brand.who).strip()


def clip_logo(spec: ClipSpec, brand: BrandSpec) -> Path | None:
    """The logo this clip carries: its own pick ("" = none), else the set's."""
    if not brand.show:
        return None
    if spec.logo is None:
        return Path(brand.logo) if brand.logo is not None else None
    return Path(spec.logo) if spec.logo else None


def needs_copy(spec: ClipSpec, brand: BrandSpec) -> bool:
    """Whether anything goes on top of the clip."""
    caps = spec.caps.get("lines") if isinstance(spec.caps, dict) else None
    return bool(clip_logo(spec, brand) or (brand.show and words(spec, brand)) or spec.voice or caps)


def _aspect(logo: Path) -> float:
    from .logos import png_size

    try:
        w, h = png_size(logo)
        return w / h if w > 0 and h > 0 else 899 / 643
    except (OSError, ValueError):
        return 899 / 643


def end_card_start(spec: ClipSpec) -> float:
    """Two bars (eight beats) before the end, which is on a bar line; a clip that short gets it for its second half."""
    return max(spec.duration / 2, spec.duration - 8 * 60 / spec.bpm)


def _even(x: float) -> int:
    return max(2, 2 * round(x / 2))


def text_width(work: Path, size: float, ffmpeg: str = "ffmpeg") -> int | None:
    """How wide FFmpeg sets who.txt in font.otf, both in `work`; None when it can't say."""
    r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-f", "lavfi", "-i", "color=s=16x16:r=1:d=1",
                        "-vf", f"drawtext=fontfile=font.otf:textfile=who.txt:expansion=none:fontsize={size:.1f}:x='print(tw,16)'",
                        "-frames:v", "1", "-f", "null", "-"], cwd=work, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    m = re.search(r"\] (\d+(?:\.\d+)?)\s*$", r.stderr, re.MULTILINE)
    return round(float(m[1])) if m else None


def layout(spec: ClipSpec, brand: BrandSpec, w: int, h: int, text_w: int | None = None) -> dict:
    """Where the logo and the line go. Laid out at 1080x1920 and scaled; the review screen draws the same.
    The logo and the words are one block, as wide as the wider of the two; the other lines up in it (the line's align).
    text_w is the words' real width (text_width); without it, an estimate.
    Corners keep 64 px from the sides, 120 from the top, and out of the bottom sixth (brand file 13: Instagram's
    caption and buttons). A clip's own place puts the block's top left there, pulled back inside the frame.
    In a look that isn't full screen (looks.py), words on their own go where the look has its line, and a logo goes in
    that corner of the picture; captions without a place of their own have that spot first."""
    from .captions import font_info

    s, k = w / 1080, SIZES.get(brand.size, 1.0)
    mx, top, bottom = round(64 * s), round(120 * s), round(h / 6)
    logo = clip_logo(spec, brand)
    has_logo = logo is not None
    aspect = _aspect(logo) if has_logo else 899 / 643
    logo_w = _even(min(300, 215 * aspect) * s * k)   # the logo's corner space: 300 wide, 215 tall at 1080
    logo_h = round(logo_w / aspect) if has_logo else 0
    gap = round(32 * s * k) if has_logo else 0
    who = words(spec, brand)[:MAX_WORDS] if brand.show else ""
    look = line_style(brand.line)
    cw = 0.6 if look["font"] == "nippo" else font_info(look["font"])["wide"]   # Nippo as it always was
    size = 0.0
    bw = max(2, round(14 * s * k))
    box = (spec.box or front_box(spec.look, 16, 9)) if spec.look != "full" else None
    room = (CLEAR[2] - CLEAR[0]) * s - 2 * bw if box else w - 2 * mx
    if who:
        size = max(12 * s * k, min(40 * s * k, room / (cw * len(who))))   # long lines shrink to fit
        if box and (tw := text_w or cw * size * len(who)) > room:   # wider than its letters' average: exactly to the edges
            size, text_w = size * room / tw, round(room)
    line_h = round(size * 1.2) + 2 * bw if who else 0
    block_h = logo_h + gap + line_h if who else logo_h
    tw = (text_w if text_w is not None else round(cw * size * len(who))) if who else 0
    logo_bw = logo_w if has_logo else 0
    block_w = max(logo_bw, tw)

    def lined_up(width: int) -> int:
        return {"left": 0, "center": round((block_w - width) / 2), "right": block_w - width}[look["align"]]
    over = bw if who and look["back"] == "box" else 0   # the words' box reaches this far past them
    left, right = max(0, over - lined_up(tw)), max(0, over - (block_w - tw - lined_up(tw)))
    if spec.place is not None:
        x0 = round(min(1.0, max(0.0, spec.place[0])) * w)
        y0 = round(min(1.0, max(0.0, spec.place[1])) * h)
        above = over if not has_logo else 0   # words on their own: their box starts above them
        below = h - block_h + (bw if who else 0)   # block_h counts the box's top edge, which sits in the gap
        x0, y0 = max(left, min(x0, w - right - block_w)), max(above, min(y0, below))
    elif box:
        x0, y0 = _look_place(spec, brand, box, has_logo, block_w / s, (block_h - 2 * bw + over if who else logo_h) / s, over / s)
        x0, y0 = round(x0 * s), round(y0 * s)
    else:
        corner = brand.corner if brand.corner in ("tl", "tr", "bl", "br") else "tl"
        x0 = w - mx - block_w if corner[1] == "r" else mx
        y0 = h - bottom - block_h if corner[0] == "b" else top
    text_y = y0 + logo_h + gap
    return {"logo": logo, "aspect": aspect, "logo_x": x0 + lined_up(logo_bw), "logo_y": y0, "logo_w": logo_w, "logo_h": logo_h, "who": who,
            "size": size, "bw": bw, "look": look, "text_x": x0 + lined_up(tw), "text_y": text_y}


def _look_place(spec: ClipSpec, brand: BrandSpec, box: tuple, logo: bool, bw: float, bh: float, over: float) -> tuple[float, float]:
    """The top left of the logo-and-words block, bw x bh, in 1080 units, bh with the edge
    of the words' box in it; over: how far that box reaches past the words."""
    x, y, w, h = box
    has_caps = bool(spec.caps and spec.caps.get("lines") and not spec.caps.get("place"))
    spot, on_picture = words_bottom(box), words_bottom(box) > y
    if not logo:   # words on their own, in the middle
        if not has_caps:
            return 540 - bw / 2, spot - bh
        return 540 - bw / 2, (y if on_picture else y + h) + 36 + over
    corner = brand.corner if brand.corner in ("tl", "tr", "bl", "br") else "tl"
    left, right = max(CLEAR[0], x + 36) + over, min(CLEAR[2], x + w - 36) - over
    low = corner[0] == "b" and not (has_caps and on_picture)
    return (max(CLEAR[0] + over, right - bw) if corner[1] == "r" else min(left, CLEAR[2] - over - bw)), \
        (min(CLEAR[3], y + h) - 36 - bh if low else y + 36)


def _ff(hex_colour: str) -> str:
    return "0x" + hex_colour[1:]


def _line_filter(L: dict) -> str:
    """drawtext's colour and backdrop for the line (font.otf and who.txt sit beside FFmpeg)."""
    look, size = L["look"], L["size"]
    back = f"{_ff(look['backColor'])}@{look['backOpacity']:.2f}"
    extra = {"box": f":box=1:boxcolor={back}:boxborderw={L['bw']}",
             "outline": f":borderw={max(2, round(size * 0.09))}:bordercolor={back}",
             "shadow": f":shadowx={max(2, round(size * 0.08))}:shadowy={max(2, round(size * 0.08))}:shadowcolor={back}",
             "none": ""}[look["back"]]
    return (f"drawtext=fontfile=font.otf:textfile=who.txt:expansion=none:fontsize={size:.1f}"
            f":fontcolor={_ff(look['color'])}{extra}:x={L['text_x']}:y={L['text_y']}")


def brand_graph(spec: ClipSpec, brand: BrandSpec, w: int, h: int, captions: str = "", text_w: int | None = None) -> str:
    """The picture's filter graph; the logo, when there is one, is input 1."""
    L = layout(spec, brand, w, h, text_w)
    logo_w = L["logo_w"]
    end = brand.end_card and L["logo"] is not None
    big_w = _even(min(0.72 * w, 0.42 * h * L["aspect"]))   # a tall logo stays inside the frame
    t0 = end_card_start(spec)
    until = f":enable='lt(t,{t0:.3f})'" if end else ""
    parts, cur = [], "[0:v]"
    if L["logo"] is not None:
        parts.append(f"[1:v]format=rgba,split=2[lc][lb];[lc]scale={logo_w}:-1[l];[lb]scale={big_w}:-1[big]"
                     if end else f"[1:v]format=rgba,scale={logo_w}:-1[l]")
        parts.append(f"{cur}[l]overlay={L['logo_x']}:{L['logo_y']}{until}[a]")
        cur = "[a]"
    if L["who"]:
        parts.append(f"{cur}{_line_filter(L)}{until}[b]")
        cur = "[b]"
    if end:
        parts.append(f"{cur}drawbox=x=0:y=0:w=iw:h=ih:color=black@0.62:t=fill:enable='gte(t,{t0:.3f})'[c]")
        parts.append(f"[c][big]overlay=(W-w)/2:(H-h)/2:enable='gte(t,{t0:.3f})'[d]")
        cur = "[d]"
    if captions:   # an ASS file beside FFmpeg, its fonts in fonts\ (captions.py)
        parts.append(f"{cur}ass={captions}:fontsdir=fonts[e]")
        cur = "[e]"
    parts.append(f"{cur}format=yuv420p[v]")
    return ";".join(parts)


def make_branded(clean: Path, out: Path, spec: ClipSpec, brand: BrandSpec, settings: ExportSettings,
                 encoder: str, ffmpeg: str = "ffmpeg") -> tuple[int, str]:
    with tempfile.TemporaryDirectory(prefix="mixclip-brand-") as tmp:
        work = Path(tmp)   # the font and the text sit beside FFmpeg, so no Windows path has to survive its escaping
        from .captions import all_fonts

        shutil.copyfile(all_fonts()[line_style(brand.line)["font"]][1], work / "font.otf")
        (work / "who.txt").write_text(words(spec, brand)[:MAX_WORDS] if brand.show else "", encoding="utf-8")
        cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(Path(clean).resolve())]
        n = 1
        logo = clip_logo(spec, brand)
        if logo is not None:
            cmd += ["-i", str(logo.resolve())]
            n += 1
        L = layout(spec, brand, settings.width, settings.height)
        graph = brand_graph(spec, brand, settings.width, settings.height, _write_captions(spec, work),
                            text_width(work, L["size"], ffmpeg) if L["who"] else None)
        audio = ["-map", "0:a?", "-c:a", "copy"]
        v = spec.voice
        if v:
            if not Path(v["file"]).is_file():
                raise FileNotFoundError("the voice recording has gone from the set's voice folder")
            cmd += ["-i", str(Path(v["file"]).resolve())]
            graph += ";" + audio_graph("[0:a]", f"[{n}:a]", float(v["at"]), float(v["len"]), spec.bpm, spec.duration,
                                       v.get("back"))
            audio = ["-map", "[aout]", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
        cmd += ["-filter_complex", graph, "-map", "[v]", *audio, *_video_codec(encoder, settings.quality),
                "-t", f"{spec.duration:.3f}", "-movflags", "+faststart", str(Path(out).resolve())]
        r = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stderr


def _write_captions(spec: ClipSpec, work: Path) -> str:
    """The clip's captions as an ASS file (and its font) beside FFmpeg; "" when it has none."""
    if not spec.caps or not spec.caps.get("lines"):
        return ""
    from .captions import write_ass

    return write_ass(spec.caps, work, (spec.box or front_box(spec.look, 16, 9)) if spec.look != "full" else None)
