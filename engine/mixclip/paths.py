"""Where things are: what comes with the app (beside this code), and what belongs to the person using it.

The person's own things live in %LOCALAPPDATA%\\MixClip, never in the app's folder, so a new version can replace the app
without touching them: settings.json, sets.json, logos\\, logs\\, webdata\\ (the window's browser storage), and two they
can fill in themselves:
  fonts\\          any .ttf or .otf put here joins the font lists
  spellings.txt    names the captions should spell one way, one a line: night wave = NIGHTWAVE
On a Mac they live in ~/Library/Application Support/MixClip.
MIXCLIP_DATA points somewhere else (the tests do). An installed copy also has bin\\ (FFmpeg) and models\\ in it.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAC_FFMPEG = ("/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin")   # Apple chip, Intel
RUNNING = "MixClipRunning"   # setup and uninstall look for this name, and ask for MixClip to be closed first


def data_dir() -> Path:
    own = os.environ.get("MIXCLIP_DATA")
    if sys.platform == "darwin" and not own:
        return Path.home() / "Library" / "Application Support" / "MixClip"
    return Path(own) if own else Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "MixClip"


def bring_over(root: Path = ROOT, data: Path | None = None) -> list[str]:
    """A copy run from its source used to keep everything in its own folder: copy what isn't in the data folder yet
    (and what personal\\ holds). Nothing is moved, replaced or deleted. Returns what was copied."""
    data = data or data_dir()
    data.mkdir(parents=True, exist_ok=True)
    done = []
    for src in (root / "settings.json", root / "sets.json", root / "logos", root / "webdata",
                root / "personal" / "fonts", root / "personal" / "spellings.txt"):
        to, part = data / src.name, data / f"{src.name}.{os.getpid()}.part"
        if to.exists() or not src.exists():
            continue
        try:
            if src.is_dir():
                shutil.copytree(src, part)
            else:
                shutil.copyfile(src, part)
            part.rename(to)            # whole or not at all
            done.append(src.name)
        except (OSError, shutil.Error):   # something in it is in use: the next start tries again
            shutil.rmtree(part, ignore_errors=True) if part.is_dir() else part.unlink(missing_ok=True)
    return done


def say_running() -> bool:
    """Holds the name setup looks for, until this process ends. Both the window and the engine do: the engine can
    outlive the window while it finishes an export. Only Windows has that setup; elsewhere there is nothing to hold."""
    if sys.platform != "win32":
        return False
    import ctypes

    return bool(ctypes.windll.kernel32.CreateMutexW(None, False, RUNNING))


def use_bundled(root: Path = ROOT) -> None:
    """An installed copy brings its own FFmpeg: found before any other."""
    folder, path = str(root / "bin"), os.environ.get("PATH", "")
    if any((root / "bin" / name).is_file() for name in ("ffmpeg.exe", "ffmpeg")) and path.split(os.pathsep)[0] != folder:
        os.environ["PATH"] = folder + os.pathsep + path


def use_mac_ffmpeg(folders: tuple[str, ...] = MAC_FFMPEG) -> None:
    """On a Mac, Homebrew's ffmpeg-full before its plain ffmpeg, which can't turn HDR into ordinary video (zscale) or
    draw words (drawtext, ass). Homebrew keeps it off the PATH, so it is put there for this process only."""
    if sys.platform != "darwin":
        return
    path = os.environ.get("PATH", "")
    for folder in folders:
        if (Path(folder) / "ffmpeg").is_file():
            if path.split(os.pathsep)[0] != folder:
                os.environ["PATH"] = folder + os.pathsep + path
            return


def bundled_model(name: str) -> str | None:
    """A model that came with the app, or None (a copy run from its source uses the ones it downloaded)."""
    p = ROOT / "models" / name
    return str(p) if p.exists() else None
