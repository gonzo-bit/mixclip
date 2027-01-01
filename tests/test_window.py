"""MixClip's own window: the Browse button and a video dropped on it."""
import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

webview = pytest.importorskip("webview")
from webview.util import parse_file_type  # noqa: E402

from mixclip.api import VIDEO_EXT  # noqa: E402

loader = importlib.machinery.SourceFileLoader("launch_window", str(Path(__file__).resolve().parents[1] / "tools" / "launch.pyw"))
launch = importlib.util.module_from_spec(importlib.util.spec_from_loader("launch_window", loader))
loader.exec_module(launch)


class FakeWindow:
    def __init__(self, picked=None):
        self.picked, self.asked, self.scripts = picked, {}, []

    def create_file_dialog(self, dialog_type, directory="", file_types=()):
        self.asked = {"type": dialog_type, "directory": directory, "file_types": file_types}
        return self.picked

    def run_js(self, script):
        self.scripts.append(script)


def dropped(*files):
    return {"type": "drop", "dataTransfer": {"files": list(files)}}


def test_browse_gives_the_screen_the_picked_videos_full_path():
    bridge = launch.Bridge()
    bridge._window = FakeWindow(("D:\\Sets\\Night Ý.mp4",))
    assert bridge.pick_video("D:\\Sets") == "D:\\Sets\\Night Ý.mp4"
    assert bridge._window.asked["type"] == webview.FileDialog.OPEN and bridge._window.asked["directory"] == "D:\\Sets"
    bridge._window = FakeWindow(None)
    assert bridge.pick_video() is None                      # closed without picking


def test_browse_offers_every_kind_of_video_mixclip_takes():
    bridge = launch.Bridge()
    bridge._window = FakeWindow()
    bridge.pick_video()
    _, kinds = parse_file_type(bridge._window.asked["file_types"][0])   # raises if the window library would refuse it
    assert set(kinds.split(";")) == {"*" + ext for ext in VIDEO_EXT}


def test_a_video_dropped_on_the_window_reaches_the_screen_with_its_full_path():
    window = FakeWindow()
    path = "D:\\Sets\\O'Brien \"live\" \u2028 Ý.mp4"
    launch.dropped(window, dropped({"name": "x.mp4", "pywebviewFullPath": path}, {"name": "y.mp4", "pywebviewFullPath": "D:\\y.mp4"}))
    (script,) = window.scripts
    assert script.startswith("dropVideo(") and json.loads(script[len("dropVideo("):-1]) == path
    assert script.isascii()                                 # nothing in a name can break out of the script


def test_a_drop_without_a_path_says_so_instead_of_doing_nothing():
    window = FakeWindow()
    launch.dropped(window, dropped({"name": "x.mp4"}))
    assert window.scripts == ["dropVideo(null)"]
    launch.dropped(window, dropped())                       # dragged text, not a file
    assert len(window.scripts) == 1


def test_the_windows_own_size_always_fits_the_screen():
    assert launch.window_size(2560, 1600, 168) == (1316, 822)     # the laptop at 175%: 1463 x 914 to the window library
    assert launch.window_size(3840, 2160, 96) == (1600, 1000)     # never larger than it needs
    assert launch.window_size(1366, 768, 96) == (1229, 691)
    assert launch.window_size(1024, 600, 96) == (1000, 640)       # the smallest the screen is laid out for


def test_the_window_is_maximised_once_it_is_up():
    """The window library drops maximized=True, which left a window wider than the laptop's screen."""
    done = []

    class Shown:
        def wait(self, timeout):
            done.append("shown"); return True

    class Window:
        events = type("E", (), {"shown": Shown()})

        def maximize(self):
            done.append("maximised")
    launch.fill_screen(Window())
    assert done == ["shown", "maximised"]


def test_a_video_dropped_on_the_closed_app_is_added_where_a_problem_can_be_shown(monkeypatch):
    said = []
    monkeypatch.setattr(launch, "running", lambda: False)
    monkeypatch.setattr(launch, "start", lambda video=None: said.append(("start", video)) or True)
    monkeypatch.setattr(launch, "add_video", lambda video: said.append(("add", video)))     # this one shows a message box
    monkeypatch.setattr(launch, "app_window", lambda: said.append(("window",)) or True)
    monkeypatch.delenv("MIXCLIP_NOBROWSER", raising=False)
    assert launch.main(["D:\\Sets\\night.mp4"]) == 0
    assert said == [("start", None), ("add", "D:\\Sets\\night.mp4"), ("window",)]


def test_a_start_that_fails_is_never_silent(monkeypatch):
    said = []

    def locked(*a):
        raise PermissionError(13, "Permission denied", "logs")
    monkeypatch.setattr(launch, "running", lambda: False)
    monkeypatch.setattr(launch, "start", locked)
    monkeypatch.setattr(launch, "say", lambda text, error=False: said.append((text, error)))
    assert launch.run([]) == 1
    assert len(said) == 1 and "Permission denied" in said[0][0] and said[0][1] is True


# ---- an installed copy ----

def test_the_engine_runs_on_the_same_python_as_the_icon(monkeypatch):
    monkeypatch.setattr(launch.sys, "executable", r"C:\Apps\MixClip\python\pythonw.exe")
    cmd = launch.engine_command("D:/night.mp4")
    assert cmd[0] == r"C:\Apps\MixClip\python\python.exe"
    assert cmd[1:] == ["-X", "utf8", "-u", "-m", "mixclip", "review", "D:/night.mp4", "--port", str(launch.PORT), "--quit-when-idle"]


def test_setup_can_see_that_mixclip_is_running():
    import ctypes
    from mixclip.paths import RUNNING, say_running
    assert say_running()
    k = ctypes.windll.kernel32
    k.OpenMutexW.restype = ctypes.c_void_p
    h = k.OpenMutexW(0x100000, False, RUNNING)
    assert h
    k.CloseHandle(ctypes.c_void_p(h))


def test_without_windows_own_web_view_the_chrome_window_is_used(monkeypatch):
    import webview
    from webview.platforms import winforms
    monkeypatch.setattr(winforms, "renderer", "mshtml")      # what pywebview falls back to: far too old for the screen
    monkeypatch.setattr(webview, "start", lambda *a, **k: pytest.fail("opened the old web view"))
    assert launch.app_window() is False


# ---- a computer with a proxy (2027-01-01 audit) ----
def test_the_icon_reaches_its_own_engine_directly_never_through_a_proxy(monkeypatch):
    import http.server
    import threading
    import urllib.request

    class Ping(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(204); self.end_headers()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Ping)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")      # a proxy that answers nothing, as set in Windows
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.setattr(urllib.request, "_opener", None)        # urllib keeps its first opener: make it look again
        monkeypatch.setattr(launch, "BASE", f"http://127.0.0.1:{srv.server_address[1]}")
        said = []
        monkeypatch.setattr(launch, "say", lambda text, error=False: said.append(text))
        assert launch.running() is True
        launch.add_video("D:\\Sets\\night.mp4"); launch.bye("w1")
        assert said == []
    finally:
        srv.shutdown(); srv.server_close()


def test_setup_says_what_to_close_when_no_window_is_open():
    # the connector an AI app starts, and an engine finishing an export, both count as MixClip running, with no window
    iss = (Path(__file__).resolve().parents[1] / "packaging" / "MixClip.iss").read_text(encoding="utf-8")
    for name in ("SetupAppRunningError", "UninstallAppRunningError"):
        said = next((ln for ln in iss.splitlines() if ln.startswith(name + "=")), "")
        assert "AI app" in said and "export" in said, name
