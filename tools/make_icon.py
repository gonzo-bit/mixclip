"""MixClip's app icon, drawn with numpy (no image library needed): a set's waveform running through a vertical 9:16
clip frame; the part inside the frame is the clip. Writes ui/icon-<size>.png, ui/icon.png (256) and ui/mixclip.ico.

    .venv\\Scripts\\python tools\\make_icon.py            the icon
    .venv\\Scripts\\python tools\\make_icon.py --sheet F  every concept at several sizes, side by side, to F (a PNG)
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import numpy as np

UI = Path(__file__).resolve().parents[1] / "ui"
BG_TOP, BG_BOT = (0x1d, 0x1a, 0x16), (0x0d, 0x0c, 0x0a)      # the screen's inset and canvas colours
ORANGE, DIM, INK = (0xff, 0x5a, 0x36), (0x4a, 0x42, 0x39), (0xf3, 0xec, 0xe1)
WAVE = [0.20, 0.34, 0.26, 0.46, 0.30, 0.62, 0.92, 0.74, 0.50, 0.36, 0.44, 0.28, 0.18]   # the drop near the middle
WAVE_SMALL = [0.30, 0.55, 0.95, 0.60, 0.35]


def rbox(px, py, cx, cy, hw, hh, r):
    """Signed distance to a rounded box (negative inside), in the same units as the coordinates."""
    qx, qy = np.abs(px - cx) - (hw - r), np.abs(py - cy) - (hh - r)
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


class Canvas:
    def __init__(self, n):
        self.n = n
        y, x = np.mgrid[0:n, 0:n]
        self.x, self.y = (x + 0.5) / n, (y + 0.5) / n
        self.rgb = np.zeros((n, n, 3)); self.a = np.zeros((n, n))

    def cover(self, d):          # distance in units -> pixel coverage, anti-aliased over one pixel
        return np.clip(0.5 - d * self.n, 0, 1)

    def paint(self, cov, colour):
        c = np.asarray(colour, float)[..., None, None].transpose(1, 2, 0) if np.ndim(colour) == 1 else colour
        self.rgb = self.rgb * (1 - cov[..., None]) + np.asarray(c, float) * cov[..., None]
        self.a = self.a * (1 - cov) + cov

    def png(self):
        img = np.dstack([np.clip(self.rgb, 0, 255), self.a[..., None] * 255]).round().astype(np.uint8)
        raw = b"".join(b"\x00" + row.tobytes() for row in img)
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.n, self.n, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def px(c, k):                    # at least k pixels, so thin lines survive at 16 px
    return max(k / c.n, 0)


def background(c):
    t = c.y[..., None]
    grad = np.asarray(BG_TOP) * (1 - t) + np.asarray(BG_BOT) * t
    c.paint(c.cover(rbox(c.x, c.y, 0.5, 0.5, 0.5, 0.5, 0.2)), grad)


def bars(c, wave, x0, x1, hmax, colour_in, colour_out, inside):
    n, step = len(wave), (x1 - x0) / len(wave)
    w = max(step * 0.56, px(c, 1))
    for i, h in enumerate(wave):
        cx = x0 + step * (i + 0.5)
        hh = max(h * hmax / 2, px(c, 1))
        d = rbox(c.x, c.y, cx, 0.5, w / 2, hh, min(w / 2, hh))
        c.paint(c.cover(d) * inside, colour_in)
        c.paint(c.cover(d) * (1 - inside), colour_out)


def concept_a(n):                # the frame cuts the wave: inside is orange, outside dim
    c = Canvas(n); background(c)
    small = n <= 32
    fw, fh = (0.40, 0.70) if small else (0.36, 0.64)
    stroke = max(0.05, px(c, 1.4)) if small else 0.042
    frame = rbox(c.x, c.y, 0.5, 0.5, fw / 2, fh / 2, 0.06)
    inside = c.cover(frame + stroke / 2)
    bars(c, WAVE_SMALL if small else WAVE, 0.12 if not small else 0.14, 0.88 if not small else 0.86, 0.56, ORANGE, DIM, inside)
    c.paint(c.cover(np.abs(frame) - stroke / 2), INK)
    return c


def concept_b(n):                # a solid orange clip with the wave cut out of it (the icon, chosen 2026-12-10)
    """Every edge sits on a whole pixel, and smaller sizes get fewer, wider bars, so each size is drawn for itself
    rather than shrunk."""
    c = Canvas(n); background(c)
    snap = lambda v: round(v * n) / n
    if n <= 24:   inside, outside, fw, fh = [0.45, 1.0, 0.6], 0, 0.50, 0.80
    elif n <= 48: inside, outside, fw, fh = [0.35, 0.7, 1.0, 0.75, 0.45], 0, 0.46, 0.76
    elif n <= 96: inside, outside, fw, fh = [0.32, 0.58, 1.0, 0.78, 0.5], 2, 0.42, 0.72
    else:         inside, outside, fw, fh = [0.36, 0.56, 0.84, 1.0, 0.72, 0.48, 0.30], 3, 0.40, 0.70
    x0, x1, y0, y1 = snap(0.5 - fw / 2), snap(0.5 + fw / 2), snap(0.5 - fh / 2), snap(0.5 + fh / 2)
    frame = rbox(c.x, c.y, (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2, (y1 - y0) / 2, max(0.06, 1.5 / n))
    c.paint(c.cover(frame), ORANGE)
    k = len(inside)
    pitch = max(round((x1 - x0) * n / (k + 0.6)), 2)              # whole pixels from one bar to the next
    bw = max(round(pitch * 0.52), 1)
    first = round((x0 + x1) / 2 * n - (pitch * (k - 1) + bw) / 2)  # left edge of the first bar, in pixels
    hmax = (y1 - y0) * 0.78
    def bar(px_left, h, colour):
        hh = max(round(h * hmax * n / 2), 1) / n
        cx = (px_left + bw / 2) / n
        c.paint(c.cover(rbox(c.x, c.y, cx, 0.5, bw / 2 / n, hh, min(bw / 2 / n, hh))), colour)
    for i, h in enumerate(inside):
        bar(first + i * pitch, h, BG_BOT)
    out = [0.42, 0.28, 0.18][:outside]
    gap = max(pitch - bw, 2)                                        # as far off the frame as the bars are apart
    for j, h in enumerate(out):
        bar(round(x0 * n) - gap - bw - j * pitch, h, DIM)
        bar(round(x1 * n) + gap + j * pitch, h, DIM)
    return c


def concept_c(n):                # the wave between in and out marks
    c = Canvas(n); background(c)
    small = n <= 32
    wave = WAVE_SMALL if small else WAVE[2:-2]
    bars(c, wave, 0.27, 0.73, 0.62, ORANGE, ORANGE, np.ones((n, n)))
    t = max(0.045, px(c, 1.4))
    for side in (-1, 1):
        x = 0.5 + side * 0.31
        c.paint(c.cover(rbox(c.x, c.y, x, 0.5, t / 2, 0.30, t / 2)), INK)
        for y in (0.2 + t / 2, 0.8 - t / 2):
            c.paint(c.cover(rbox(c.x, c.y, x - side * 0.05, y, 0.05 + t / 2, t / 2, t / 2)), INK)
    return c


CONCEPTS = {"a": concept_a, "b": concept_b, "c": concept_c}
SIZES = (16, 20, 24, 32, 40, 48, 64, 72, 80, 96, 128, 256)   # Windows picks the nearest; none get stretched


def ico(pngs):
    """An .ico holding PNG images (Windows Vista and later read these)."""
    head = struct.pack("<HHH", 0, 1, len(pngs))
    off, entries, data = 6 + 16 * len(pngs), b"", b""
    for n, blob in pngs:
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(blob), off + len(data))
        data += blob
    return head + entries + data


def sheet(path):
    """Every concept at 256, 64, 32 and 16 on a light and a dark strip, for choosing."""
    sizes, gap = (256, 64, 32, 16), 24
    width = sum(sizes) + gap * (len(sizes) + 1)
    rows = []
    for make in CONCEPTS.values():
        for bgc in ((0xf3, 0xf3, 0xf3), (0x20, 0x20, 0x20)):
            row = np.zeros((256 + 2 * gap, width, 3)); row[:] = bgc
            x = gap
            for s in sizes:
                c = make(s)
                y = gap + (256 - s) // 2
                a = c.a[..., None]
                row[y:y + s, x:x + s] = c.rgb * a + row[y:y + s, x:x + s] * (1 - a)
                x += s + gap
            rows.append(row)
    img = np.vstack(rows); out = Canvas(1)
    out.n = None
    h, w = img.shape[:2]
    raw = b"".join(b"\x00" + r.tobytes() for r in img.round().astype(np.uint8))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main(argv):
    if argv[:1] == ["--sheet"]:
        sheet(argv[1]); return 0
    make = CONCEPTS[argv[argv.index("--concept") + 1] if "--concept" in argv else "b"]
    pngs = [(n, make(n).png()) for n in SIZES]
    for n, blob in pngs:
        if n == 32:
            (UI / f"icon-{n}.png").write_bytes(blob)
    (UI / "icon.png").write_bytes(dict(pngs)[256])
    (UI / "mixclip.ico").write_bytes(ico(pngs))
    print("wrote", ", ".join(str(n) for n, _ in pngs), "px into", UI)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
