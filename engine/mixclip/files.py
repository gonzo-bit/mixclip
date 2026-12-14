"""Writing MixClip's own small files safely on Windows."""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path


def write_text(path: Path, text: str) -> None:
    """The whole file or nothing: written beside it under a name of its own, flushed to the disk, then moved into place.
    Two writes at once can't mix, and a power cut leaves the old file or the new one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path, tries: int = 40, wait: float = 0.05):
    """The file's contents, or None if there is no such file. ValueError if it is damaged. A file busy being replaced
    is tried again for up to 2 s, then raises: "couldn't read it" must never be taken for "it's empty"."""
    for i in range(tries):
        try:
            return json.loads(Path(path).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)


def copy_aside(path: Path, word: str) -> Path:
    """A dated copy beside the file (review.damaged-2026-12-14_153000.json), never over an earlier one."""
    path = Path(path)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out, n = path.with_name(f"{path.stem}.{word}-{stamp}{path.suffix}"), 1
    while out.exists():
        n += 1
        out = path.with_name(f"{path.stem}.{word}-{stamp}-{n}{path.suffix}")
    shutil.copyfile(path, out)
    return out


def replace(tmp: Path, path: Path, tries: int = 40, wait: float = 0.05) -> None:
    """Move a finished temp file into place. Windows refuses while another request has the old file open for reading
    (the screen polls the set list every 1.5 s while a set gets ready), so wait a moment and try again, up to 2 s."""
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)
