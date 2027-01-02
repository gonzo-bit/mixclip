"""MixClip, the installed way (the Desktop and Start menu icons run this with pythonw, so no black window).

Starts the engine quietly if it isn't running, then shows the screen in MixClip's own window (pywebview, on the
WebView2 runtime that comes with Windows 11). This process is the window: when it closes, it tells the engine, which
stops about 15 seconds after the last window has gone (never in the middle of an export, a set getting ready or a
people scan: those finish first). A second click on the icon brings the open window to the front. A video dropped on
the icon is added as a set. Anything the engine prints goes to
%LOCALAPPDATA%\\MixClip\\logs\\mixclip.log. If the window can't be made, the
screen opens as a Chrome (or Edge) app window instead, as before.

On a Mac it is the same window, on the system's own WebKit, and MixClip.app runs it (packaging/build-mac.sh). The Dock
brings an open window back, and without a window the screen opens in the usual browser.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import urllib.error
import uuid
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]                 # the mixclip folder
sys.path.insert(0, str(ROOT / "engine"))
from mixclip.paths import bring_over, data_dir, say_running             # noqa: E402

PORT = int(os.environ.get("MIXCLIP_PORT", "8795"))
URL, BASE = f"http://localhost:{PORT}/", f"http://127.0.0.1:{PORT}"   # 127.0.0.1 for checks: "localhost" may try IPv6
LOG = data_dir() / "logs" / "mixclip.log"
WEBDATA = data_dir() / "webdata"     # the window's own browser storage (mic pick, caption looks): kept between runs
CREATE_NO_WINDOW = 0x08000000
MAC = sys.platform == "darwin"


def local(req, timeout: float):
    """Ask this computer's own engine, directly. urllib's default goes through a proxy set in Windows, and "bypass for
    local addresses" there doesn't cover 127.0.0.1: the icon then never finds its engine and says it didn't start."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)
TITLE = "MixClip"
VIDEOS = "Videos (*.mp4;*.mov;*.mkv;*.m4v;*.webm;*.avi;*.mts;*.m2ts)"   # as api.py's VIDEO_EXT


def say(text: str, error: bool = False) -> None:
    if MAC:
        subprocess.run(["osascript", "-e", "on run a", "-e", 'display alert "MixClip" message (item 1 of a)', "-e", "end run", text],
                       capture_output=True)
        return
    ctypes.windll.user32.MessageBoxW(None, text, "MixClip", 0x10 if error else 0x40)


def running() -> bool:
    try:
        local(BASE + "/api/ping", timeout=2)
        return True
    except OSError:
        return False


def add_video(video: str) -> None:
    req = urllib.request.Request(BASE + "/api/sets", data=json.dumps({"video": video}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        local(req, timeout=30)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read())["error"]
        except Exception:
            msg = f"the engine said {e.code}"
        say(f"Couldn't add {Path(video).name}: {msg}.", error=True)
    except OSError as e:
        say(f"Couldn't add {Path(video).name}: {e}.", error=True)


def engine_env() -> dict:
    """The engine's output goes to a file: make it UTF-8, or a set named with an emoji or Á crashes it on Windows."""
    return {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def engine_command(video: str | None) -> list[str]:
    """The engine, on the same Python as this window (the source's .venv, or the one an installed copy brings)."""
    python = sys.executable if MAC else str(Path(sys.executable).with_name("python.exe"))
    return [python, "-X", "utf8", "-u", "-m", "mixclip", "review",
            *([video] if video else []), "--port", str(PORT), "--quit-when-idle"]


def start(video: str | None) -> bool:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    if LOG.exists() and LOG.stat().st_size > 2_000_000:     # keep the log small: start a new one
        LOG.replace(LOG.with_suffix(".old.log"))
    log = LOG.open("a", encoding="utf-8")
    log.write(f"\n--- started {time.strftime('%Y-%m-%d %H:%M:%S')}\n"); log.flush()
    # a hidden console (not none at all), so FFmpeg and the rest started by the engine don't open windows either
    proc = subprocess.Popen(engine_command(video), cwd=ROOT / "engine", env=engine_env(), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                            creationflags=0 if MAC else CREATE_NO_WINDOW)
    for _ in range(120):                                   # up to 30 s (a first start loads a lot)
        if running():
            return True
        if proc.poll() is not None:
            break
        time.sleep(0.25)
    log.close()
    tail = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-12:]
    say("MixClip's engine didn't start.\n\n" + "\n".join(tail) + f"\n\nThe whole log: {LOG}", error=True)
    return False


def browser() -> str | None:
    """An app window needs Chrome or Edge; the first one found."""
    roots = [os.environ.get(k) for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    for rel in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe"):
        for r in filter(None, roots):
            if (Path(r) / rel).is_file():
                return str(Path(r) / rel)
    return None


def chrome_window() -> None:
    if MAC:
        subprocess.run(["open", URL], check=False)
        return
    exe = browser()
    if exe:
        subprocess.Popen([exe, f"--app={URL}"])
    else:
        os.startfile(URL)                                   # no Chrome or Edge: a normal browser tab


def front_window() -> bool:
    """Bring an open MixClip window to the front (a second click on the icon); False if there is none."""
    if MAC:                                                 # the Dock does this for an app that is open
        return False
    from ctypes import wintypes
    user32, found = ctypes.windll.user32, []

    def each(hwnd, _):
        title, kind = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64); user32.GetClassNameW(hwnd, kind, 64)
        # exactly "MixClip", and MixClip's own window or its Chrome one (not, say, Explorer open on the mixclip folder)
        if title.value == TITLE and user32.IsWindowVisible(hwnd) and kind.value.startswith(("WindowsForms", "Chrome_WidgetWin")):
            found.append(hwnd); return False
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    if not found:
        return False
    hwnd = found[0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)                          # SW_RESTORE: un-minimise
    user32.SetForegroundWindow(hwnd)
    return True


def bye(wid: str) -> None:
    req = urllib.request.Request(BASE + "/api/bye", data=json.dumps({"w": wid}).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        local(req, timeout=3)
    except OSError:
        pass


class Bridge:
    """What the screen can't do by itself: only the window can learn a video's full path. `pick_video` is called by
    the screen (pywebview.api.pick_video); names starting with _ stay private to Python."""

    def __init__(self) -> None:
        self._window = None

    def pick_video(self, folder: str = "") -> str | None:
        import webview
        got = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=folder or "",
                                              file_types=(VIDEOS, "All files (*.*)"))
        return got[0] if got else None

def dropped(window, event: dict) -> None:
    """A file dropped on the window: hand the screen its full path (null if Windows didn't give one)."""
    files = (event.get("dataTransfer") or {}).get("files") or []
    if files:                                               # dragged text has none
        window.run_js(f"dropVideo({json.dumps(files[0].get('pywebviewFullPath'))})")


def listen_for_drops(window) -> None:
    def on_drop(event):
        dropped(window, event)

    def on_loaded():                                        # every time the page loads: a reload forgets its listeners
        window.dom.document.events.drop += on_drop
    window.events.loaded += on_loaded


def window_size(px_wide: int, px_high: int, dpi: int) -> tuple[int, int]:
    """The window's size when it isn't maximised: 90% of the screen, 1600 x 1000 at most."""
    scale = dpi / 96
    return (max(1000, min(1600, int(px_wide / scale * 0.9))), max(640, min(1000, int(px_high / scale * 0.9))))


def screen_size() -> tuple[int, int, int]:
    """The screen's width and height, and the dots per inch they are counted in."""
    if MAC:
        from AppKit import NSScreen
        size = NSScreen.mainScreen().visibleFrame().size    # in points, so a sharp screen needs no scaling
        return int(size.width), int(size.height), 96
    user32 = ctypes.windll.user32
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1), user32.GetDpiForSystem()


def fill_screen(window) -> None:
    """Maximise once the window is up: pywebview 6.2.1 drops maximized=True on Windows."""
    if window.events.shown.wait(20):
        window.maximize()


def app_window() -> bool:
    """MixClip's own window; returns when it's closed. False if it couldn't be made (then Chrome is used)."""
    try:
        import webview
        if not MAC:
            from webview.platforms import winforms
    except Exception:                                       # noqa: BLE001: not there, or .NET won't load
        return False
    if not MAC:
        if winforms.renderer != "edgechromium":             # no WebView2 on this computer
            return False
        # its own taskbar button and icon, not Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MixClip.App")
    wid = "app-" + uuid.uuid4().hex[:12]
    webview.settings["ALLOW_DOWNLOADS"] = True              # DOWNLOAD A BACKUP asks where to save it
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    width, height = window_size(*screen_size())
    bridge = Bridge()
    bridge._window = window = webview.create_window(
        TITLE, f"{URL}?w={wid}", width=width, height=height, min_size=(1000, 640), maximized=True,
        background_color="#0D0C0A", text_select=True, js_api=bridge)
    listen_for_drops(window)
    if MAC:                                                 # Quit in the menu ends this process there and then: say bye before it
        window.events.closing += lambda: bye(wid)
    try:
        webview.start(fill_screen, window, private_mode=False, storage_path=str(WEBDATA), icon=str(ROOT / "ui" / ("icon.png" if MAC else "mixclip.ico")))
    except Exception:                                       # noqa: BLE001: no WebView2, or pywebview broke
        import traceback
        with LOG.open("a", encoding="utf-8") as log:
            log.write("The app window failed, opening Chrome instead:\n" + traceback.format_exc())
        return False
    finally:
        bye(wid)
    return True


def main(argv: list[str]) -> int:
    video = argv[0] if argv else None
    say_running()
    bring_over()
    if running():
        if video:
            add_video(video)
        if not os.environ.get("MIXCLIP_NOBROWSER") and front_window():
            return 0
    elif not start(None):
        return 1
    elif video:
        add_video(video)      # after the start, not as part of it: this way a problem with it is shown, not only logged
    if os.environ.get("MIXCLIP_NOBROWSER"):
        return 0
    if not app_window():
        chrome_window()
    return 0


def run(argv: list[str]) -> int:
    """main, but never silent: pythonw has nowhere to print an error, and the icon would seem to do nothing."""
    try:
        return main(argv)
    except Exception as e:                                  # noqa: BLE001
        say(f"MixClip couldn't start: {e}\n\nIts folder: {ROOT}", error=True)
        return 1


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
