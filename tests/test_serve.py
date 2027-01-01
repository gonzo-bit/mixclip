import json
"""The review screen's local server: static UI files plus named media files with HTTP Range support, so the browser
can jump around inside a long review video."""
import threading
import urllib.error
import urllib.request

import pytest

from mixclip.serve import make_server

BODY = bytes(range(256)) * 4  # 1024 bytes


@pytest.fixture
def server(tmp_path):
    ui = tmp_path / "ui"; ui.mkdir()
    (ui / "index.html").write_text("<!DOCTYPE html><title>t</title>", encoding="utf-8")
    media = tmp_path / "review.mp4"; media.write_bytes(BODY)
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    srv = make_server(ui, {"review.mp4": media}, port=0)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown(); srv.server_close()


def get(url, rng=None):
    req = urllib.request.Request(url, headers={"Range": rng} if rng else {})
    try:
        r = urllib.request.urlopen(req, timeout=5)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_binds_to_localhost_only(tmp_path):
    srv = make_server(tmp_path, {}, port=0)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


def test_whole_media_file(server):
    status, headers, body = get(server + "/media/review.mp4")
    assert status == 200 and body == BODY
    assert headers["Accept-Ranges"] == "bytes"
    assert headers["Content-Type"] == "video/mp4"


def test_byte_range(server):
    status, headers, body = get(server + "/media/review.mp4", "bytes=2-5")
    assert status == 206 and body == BODY[2:6]
    assert headers["Content-Range"] == "bytes 2-5/1024"
    assert headers["Content-Length"] == "4"


def test_open_ended_range(server):
    status, headers, body = get(server + "/media/review.mp4", "bytes=1000-")
    assert status == 206 and body == BODY[1000:]
    assert headers["Content-Range"] == "bytes 1000-1023/1024"


def test_range_past_the_end(server):
    status, headers, _ = get(server + "/media/review.mp4", "bytes=5000-")
    assert status == 416
    assert headers["Content-Range"] == "bytes */1024"


def test_only_named_media(server):
    assert get(server + "/media/secret.txt")[0] == 404
    assert get(server + "/media/..%2Fsecret.txt")[0] == 404


def test_ui_files(server):
    status, _, body = get(server + "/index.html")
    assert status == 200 and b"<title>t</title>" in body


def test_screen_files_are_never_served_stale(server):
    # after an update the browser must fetch the new screen, not show yesterday's from its cache
    _, headers, _ = get(server + "/index.html")
    assert headers.get("Cache-Control") == "no-cache"


def test_a_second_screen_on_the_same_port_refuses_to_start(tmp_path):
    # Windows lets two servers share a port by default; a second launch must fail loudly, not run silently
    first = make_server(tmp_path, {}, port=0)
    try:
        with pytest.raises(OSError):
            make_server(tmp_path, {}, port=first.server_address[1]).server_close()
    finally:
        first.server_close()


def test_review_says_so_when_the_screen_is_already_running(tmp_path, capsys):
    from mixclip.__main__ import main

    first = make_server(tmp_path, {}, port=0)
    try:
        code = main(["review", str(tmp_path / "set.mp4"), "--port", str(first.server_address[1])])
    finally:
        first.server_close()
    assert code == 1
    assert "already running" in capsys.readouterr().out


class _EchoApi:
    def handle(self, method, path, body):
        return 200, {"method": method, "path": path, "body": body.decode() if body else ""}


def _send(url, method, body=b"{}", headers=None):
    h = {"Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=body if method != "GET" else None, method=method, headers=h)
    try:
        r = urllib.request.urlopen(req, timeout=5)
        return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


@pytest.fixture
def api_server(tmp_path):
    srv = make_server(tmp_path, {}, port=0, api=_EchoApi())
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def test_the_screen_can_talk_to_the_api(api_server):
    url, port = api_server
    status, body = _send(url + "/api/thing", "PUT", b'{"a":1}', {"Origin": f"http://localhost:{port}"})
    assert status == 200 and json.loads(body)["body"] == '{"a":1}'


def test_another_website_cannot_use_the_api(api_server):
    # a page on the internet open in the same browser must not be able to start exports or change settings
    url, _ = api_server
    assert _send(url + "/api/thing", "POST", headers={"Origin": "https://evil.example"})[0] == 403
    assert _send(url + "/api/thing", "POST", headers={"Content-Type": "text/plain"})[0] == 403


def test_the_api_answers_only_to_this_machines_address(api_server):
    url, port = api_server
    assert _send(url + "/api/thing", "GET", headers={"Host": f"evil.example:{port}"})[0] == 403


class _SetApi:
    """Stands in for ReviewApi's file lookups: the open set's review copy and screen data."""

    def __init__(self, folder):
        self.folder = folder

    def handle(self, method, path, body):
        return 200, {}

    def media_path(self, name):
        p = self.folder / name
        return p if name == "review.mp4" and p.is_file() else None

    def set_file(self, rel):
        p = self.folder / "screen" / rel
        return p if rel == "moments.json" and p.is_file() else None

    def logo_file(self, rel):
        p = self.folder / "logos" / rel
        return p if rel == "mine.png" and p.is_file() else None


def test_the_open_sets_data_and_video_come_from_its_own_folder(tmp_path):
    folder = tmp_path / "job"
    (folder / "screen").mkdir(parents=True)
    (folder / "screen" / "moments.json").write_text('{"moments": []}')
    (folder / "review.mp4").write_bytes(BODY)
    (folder / "logos").mkdir()
    (folder / "logos" / "mine.png").write_bytes(b"PNG")
    srv = make_server(tmp_path, {}, port=0, api=_SetApi(folder))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert get(url + "/set/moments.json")[2] == b'{"moments": []}'
        assert get(url + "/set/secret.json")[0] == 404
        assert get(url + "/logos/mine.png")[2] == b"PNG"          # the logo shelf, for the screen's preview
        assert get(url + "/logos/other.png")[0] == 404
        status, headers, body = get(url + "/media/review.mp4", "bytes=0-9")
        assert status == 206 and body == BODY[:10]
    finally:
        srv.shutdown()
        srv.server_close()


def test_a_voice_upload_may_be_bigger_than_other_requests(api_server):
    url, port = api_server
    big = b'{"data":"' + b"A" * 3_000_000 + b'"}'
    status, body = _send(url + "/api/voice", "POST", big, {"Origin": f"http://localhost:{port}"})
    assert status == 200 and len(json.loads(body)["body"]) == len(big)


def test_a_logo_upload_may_be_bigger_than_other_requests(api_server):
    url, port = api_server
    big = b'{"data":"' + b"A" * 3_000_000 + b'"}'
    status, body = _send(url + "/api/logos", "POST", big, {"Origin": f"http://localhost:{port}"})
    assert status == 200 and len(json.loads(body)["body"]) == len(big)


# ---- installed: the engine runs without a window and stops by itself once no screen is open ----

class _BusyApi:
    def __init__(self):
        self.working = False

    def busy(self):
        return self.working

    def handle(self, method, path, body):
        return 200, {}


def _serving(srv, thread, wait):
    thread.join(wait)
    return thread.is_alive()


def test_the_screen_keeps_the_engine_alive_and_it_stops_once_nobody_asks(tmp_path):
    from mixclip.serve import quit_when_idle
    srv = make_server(tmp_path, {}, port=0, api=_BusyApi())
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    quit_when_idle(srv, idle=0.6, every=0.05)
    for _ in range(4):                       # the page's ping keeps it going past the idle time
        assert get(url + "/api/ping")[0] == 204
        assert _serving(srv, t, 0.3)
    assert not _serving(srv, t, 3), "it should stop once the page stops asking"
    srv.server_close()


def test_the_engine_never_stops_while_it_is_working(tmp_path):
    from mixclip.serve import quit_when_idle
    api = _BusyApi(); api.working = True     # an export, a set getting ready or a people scan
    srv = make_server(tmp_path, {}, port=0, api=api)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    quit_when_idle(srv, idle=0.2, every=0.05)
    assert _serving(srv, t, 0.8)
    api.working = False
    assert not _serving(srv, t, 3)
    srv.server_close()


# ---- the installed app's window: closing the last one stops the engine soon, not 10 minutes later ----

def _engine(tmp_path, **kw):
    from mixclip.serve import quit_when_idle
    srv = make_server(tmp_path, {}, port=0, api=_BusyApi())
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    quit_when_idle(srv, every=0.05, **kw)
    return srv, t, f"http://127.0.0.1:{srv.server_address[1]}"


def _bye(url, w):
    return _send(url + "/api/bye", "POST", json.dumps({"w": w}).encode())[0]


def test_closing_the_last_window_stops_the_engine_soon(tmp_path):
    srv, t, url = _engine(tmp_path, idle=30, grace=0.4)
    assert get(url + "/api/ping?w=a")[0] == 204
    assert _serving(srv, t, 0.6), "an open window keeps it going"
    assert _bye(url, "a") == 204
    assert not _serving(srv, t, 3), "the last window closed: it should stop within moments"
    srv.server_close()


def test_another_open_window_keeps_the_engine_going(tmp_path):
    srv, t, url = _engine(tmp_path, idle=30, grace=0.3)
    get(url + "/api/ping?w=a"); get(url + "/api/ping?w=b")
    _bye(url, "a")
    assert _serving(srv, t, 1.0)
    _bye(url, "b")
    assert not _serving(srv, t, 3)
    srv.server_close()


def test_reloading_the_page_does_not_stop_the_engine(tmp_path):
    srv, t, url = _engine(tmp_path, idle=30, grace=0.6)
    get(url + "/api/ping?w=a")
    _bye(url, "a")                                     # the old page goes...
    assert get(url + "/api/ping?w=a")[0] == 204        # ...and the reloaded one says hello straight away
    assert _serving(srv, t, 1.2)
    srv.shutdown(); srv.server_close()


def test_before_any_window_says_hello_the_engine_waits_the_full_idle_time(tmp_path):
    srv, t, url = _engine(tmp_path, idle=30, grace=0.2)
    assert _serving(srv, t, 1.0), "the window may take a while to open"
    srv.shutdown(); srv.server_close()


def test_closing_the_window_mid_export_lets_the_export_finish(tmp_path):
    from mixclip.serve import quit_when_idle
    api = _BusyApi(); api.working = True
    srv = make_server(tmp_path, {}, port=0, api=api)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    quit_when_idle(srv, idle=30, every=0.05, grace=0.2)
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    get(url + "/api/ping?w=a"); _bye(url, "a")
    assert _serving(srv, t, 0.8)
    api.working = False
    assert not _serving(srv, t, 3)
    srv.server_close()


# ---- the review copy's address (2027-01-01: play was dead right after a first set got ready) ----
def test_the_video_is_served_under_an_address_with_a_stamp(server):
    status, headers, body = get(server + "/media/review.mp4?v=18f3a-400&r=2", "bytes=0-9")
    assert status == 206 and body == BODY[:10] and headers["Content-Type"] == "video/mp4"


def test_no_video_yet_is_never_kept_by_the_browser(tmp_path):
    srv = make_server(tmp_path, {}, port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        status, headers, _ = get(f"http://127.0.0.1:{srv.server_address[1]}/media/review.mp4", "bytes=0-")
        assert status == 404 and headers["Cache-Control"] == "no-store"
    finally:
        srv.shutdown(); srv.server_close()
