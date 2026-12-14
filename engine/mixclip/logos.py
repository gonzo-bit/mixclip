"""The logo shelf: the logos a clip can carry, uploaded on the Settings page. Kept in logos\\ in the data folder as
PNGs, listed in logos.json. A new shelf is empty. Removing one sets its file aside in removed\\, never deletes it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
from pathlib import Path
from . import files

LOGO_ID = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,39})")
MAX_W = 1600   # wide enough for a 4K end card's big logo


def png_size(path: Path) -> tuple[int, int]:
    """(width, height) from a PNG's header."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        raise ValueError("not a PNG")
    return struct.unpack(">II", head[16:24])


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:32].strip("-")
    return s or "logo"


class LogoShelf:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.index = self.folder / "logos.json"
        self.lock = threading.RLock()   # held over each read, change and write

    # ---- reading ----
    def _read(self) -> list[dict]:
        with self.lock:
            try:
                items = files.read_json(self.index)
                if items is None:
                    return []
            except ValueError:
                items = None
            if not isinstance(items, list):
                return self._rebuild()
        return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str) and LOGO_ID.fullmatch(i["id"])
                and (self.folder / f"{i['id']}.png").is_file()]

    def _rebuild(self) -> list[dict]:
        """The list is damaged: the pictures are all still here, so list them again, named after their files."""
        files.copy_aside(self.index, "damaged")
        items = []
        for p in sorted(self.folder.glob("*.png")):
            try:
                w, h = png_size(p)
            except (OSError, ValueError):
                continue
            if LOGO_ID.fullmatch(p.stem):
                items.append({"id": p.stem, "name": p.stem.replace("-", " ").title(), "w": w, "h": h})
        self._write(items)
        return items

    def _write(self, items: list[dict]) -> None:
        files.write_text(self.index, json.dumps(items, indent=1))

    def list(self) -> list[dict]:
        return self._read()

    def path(self, logo_id) -> Path | None:
        if not isinstance(logo_id, str) or not LOGO_ID.fullmatch(logo_id):
            return None
        return self.folder / f"{logo_id}.png" if any(i["id"] == logo_id for i in self._read()) else None

    # ---- changing ----
    def add(self, name: str, data: bytes, ffmpeg: str = "ffmpeg") -> dict:
        with self.lock:
            return self._add(name, data, ffmpeg)

    def _add(self, name: str, data: bytes, ffmpeg: str) -> dict:
        """Any picture FFmpeg can read (PNG, JPG, WebP, GIF...) -> a PNG on the shelf, see-through parts kept,
        no wider than MAX_W."""
        name = (name or "").strip()[:60] or "Logo"
        items = self._read()
        self.folder.mkdir(parents=True, exist_ok=True)
        base, n = _slug(name), 1
        logo_id = base
        while any(i["id"] == logo_id for i in items) or (self.folder / f"{logo_id}.png").exists():
            n += 1
            logo_id = f"{base}-{n}"
        with tempfile.TemporaryDirectory(prefix="mixclip-logo-") as tmp:
            src, out = Path(tmp) / "upload.bin", Path(tmp) / "logo.png"
            src.write_bytes(data)
            r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(src), "-frames:v", "1",
                                "-vf", f"scale='min({MAX_W},iw)':-2", "-pix_fmt", "rgba", str(out)],
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            if r.returncode != 0 or not out.is_file():
                raise ValueError("MixClip can't read that as a picture: use a PNG (see-through works best) or a JPG")
            w, h = png_size(out)
            shutil.move(str(out), self.folder / f"{logo_id}.png")
        item = {"id": logo_id, "name": name, "w": w, "h": h}
        self._write(items + [item])
        return item

    def remove(self, logo_id) -> bool:
        with self.lock:
            return self._remove(logo_id)

    def _remove(self, logo_id) -> bool:
        items = self._read()
        if not any(i["id"] == logo_id for i in items):
            return False
        aside = self.folder / "removed"
        aside.mkdir(parents=True, exist_ok=True)
        target = aside / f"{logo_id}.png"
        n = 1
        while target.exists():
            n += 1
            target = aside / f"{logo_id}-{n}.png"
        shutil.move(str(self.folder / f"{logo_id}.png"), target)
        self._write([i for i in items if i["id"] != logo_id])
        return True
