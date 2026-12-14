"""The screen's sets: adding a video, getting it ready in the background, opening one, each set's own files."""
import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from mixclip.api import DEFAULT_SETTINGS, ReviewApi, normalize_settings
from mixclip.job import Job


def call(api, method, path, body=None):
    return api.handle(method, path, json.dumps(body).encode() if body is not None else b"")


def wait_until(fn, what="condition"):
    for _ in range(400):
        if fn():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture(scope="module")
def tiny_video(tmp_path_factory) -> Path:
    src = tmp_path_factory.mktemp("v") / "clip.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src)], check=True)
    return src


def video_in(folder: Path, tiny_video: Path, name="Night One.mp4") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / name
    out.write_bytes(tiny_video.read_bytes())
    return out


class FakePreparer:
    """Stands in for prepare.prepare: reports two steps, waits to be released, then writes the screen data."""

    def __init__(self):
        self.jobs, self.release, self.started = [], threading.Event(), threading.Event()

    def __call__(self, job, settings, on_event, should_cancel):
        self.jobs.append(job)
        on_event({"kind": "step", "name": "audio", "label": "Taking out the sound", "state": "done", "fraction": 1.0, "error": ""})
        on_event({"kind": "step", "name": "review", "label": "Making the review copy", "state": "running", "fraction": 0.25, "error": ""})
        self.started.set()
        while not self.release.wait(0.01):
            if should_cancel():
                on_event({"kind": "done", "ok": False, "cancelled": True, "error": "", "warnings": []})
                return {"ok": False, "cancelled": True}
        (job.dir / "screen").mkdir(parents=True, exist_ok=True)
        (job.dir / "screen" / "moments.json").write_text('{"moments": []}')
        on_event({"kind": "done", "ok": True, "cancelled": False, "error": "", "warnings": []})
        return {"ok": True, "cancelled": False}


def sets_api(tmp_path, job=None):
    prep = FakePreparer()
    api = ReviewApi(job, tmp_path / "settings.json", sets_path=tmp_path / "sets.json", preparer=prep,
                    space=lambda folder: 500e9)
    return api, prep


def test_with_no_set_open_the_screen_is_told_so_and_set_routes_refuse(tmp_path):
    api, _ = sets_api(tmp_path)
    status, st = call(api, "GET", "/api/state")
    assert status == 200 and st["set"] is None and st["sets"] == []
    assert call(api, "PUT", "/api/review", {"v": 2, "m": {}})[0] == 409
    assert call(api, "POST", "/api/follow", {"start": 0, "end": 4})[0] == 409


def test_adding_a_video_opens_it_and_gets_it_ready_in_the_background(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    video = video_in(tmp_path / "sets", tiny_video)
    status, obj = call(api, "POST", "/api/sets", {"video": f'"{video}"'})     # Explorer's "Copy as path" adds quotes
    assert status == 200 and obj["set"]["name"] == "Night One"
    prep.started.wait(2)
    st = call(api, "GET", "/api/state")[1]
    assert st["set"]["job"] == str(tmp_path / "sets" / "Night One.mixclip") and st["set"]["ready"] is False
    p = st["prepare"]
    assert p["running"] and p["job"] == st["set"]["job"]
    assert p["steps"]["review"] == {"label": "Making the review copy", "state": "running", "fraction": 0.25, "error": ""}
    prep.release.set()
    wait_until(lambda: not call(api, "GET", "/api/prepare")[1]["running"], "prepared")
    st = call(api, "GET", "/api/state")[1]
    assert st["set"]["ready"] is True and st["prepare"]["ok"] is True
    assert [s["name"] for s in st["sets"]] == ["Night One"] and st["sets"][0]["ready"]


@pytest.mark.parametrize("bad, why", [("", "path"), ("relative/clip.mp4", "full path"), ("C:/nope/missing.mp4", "find"),
                                      ("NOTES", "video")])
def test_a_bad_path_is_refused_with_a_reason(tmp_path, bad, why):
    api, prep = sets_api(tmp_path)
    if bad == "NOTES":
        bad = str(tmp_path / "notes.txt")
        Path(bad).write_text("hi")
    status, obj = call(api, "POST", "/api/sets", {"video": bad})
    assert status == 400 and why in obj["error"] and not prep.jobs


def test_a_set_that_wont_fit_on_the_drive_is_refused(tmp_path, tiny_video):
    api = ReviewApi(None, tmp_path / "s.json", sets_path=tmp_path / "sets.json", preparer=FakePreparer(),
                    space=lambda folder: 0)
    status, obj = call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path, tiny_video))})
    assert status == 400 and "room" in obj["error"] and call(api, "GET", "/api/state")[1]["sets"] == []


def test_opening_another_set_switches_everything_to_it(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    prep.release.set()
    a, b = video_in(tmp_path, tiny_video, "A.mp4"), video_in(tmp_path, tiny_video, "B.mp4")
    call(api, "POST", "/api/sets", {"video": str(a)})
    wait_until(lambda: not api.prepare_status()["running"])
    call(api, "PUT", "/api/review", {"v": 2, "saved": 1, "m": {"drop@1": {"state": "kept"}}})
    call(api, "POST", "/api/sets", {"video": str(b)})
    wait_until(lambda: not api.prepare_status()["running"])
    st = call(api, "GET", "/api/state")[1]
    assert st["set"]["name"] == "B" and st["review"] is None                # B's own (empty) decisions
    status, _ = call(api, "POST", "/api/sets/open", {"job": str(tmp_path / "A.mixclip")})
    st = call(api, "GET", "/api/state")[1]
    assert status == 200 and st["set"]["name"] == "A" and st["review"]["m"] == {"drop@1": {"state": "kept"}}
    assert ReviewApi(None, tmp_path / "settings.json", sets_path=tmp_path / "sets.json").job.dir == tmp_path / "A.mixclip"


def test_a_set_cant_be_switched_during_an_export(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    prep.release.set()
    call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path, tiny_video, "A.mp4"))})
    wait_until(lambda: not api.prepare_status()["running"])
    api.status["running"] = True
    assert call(api, "POST", "/api/sets/open", {"job": str(tmp_path / "A.mixclip")})[0] == 409


def test_getting_a_set_ready_can_be_stopped_and_started_again(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path, tiny_video))})
    prep.started.wait(2)
    call(api, "POST", "/api/prepare/cancel")
    wait_until(lambda: not api.prepare_status()["running"], "stopped")
    assert api.prepare_status()["cancelled"] is True
    prep.release.set()
    status, _ = call(api, "POST", "/api/sets/prepare", {"job": str(tmp_path / "Night One.mixclip")})
    wait_until(lambda: api.prepare_status()["ok"], "ready")
    assert status == 202 and len(prep.jobs) == 2


def test_forgetting_a_set_leaves_its_files(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    prep.release.set()
    video = video_in(tmp_path, tiny_video)
    call(api, "POST", "/api/sets", {"video": str(video)})
    wait_until(lambda: not api.prepare_status()["running"])
    status, _ = call(api, "POST", "/api/sets/forget", {"job": str(tmp_path / "Night One.mixclip")})
    assert status == 200 and call(api, "GET", "/api/sets")[1]["sets"] == []
    assert video.is_file() and (tmp_path / "Night One.mixclip" / "screen" / "moments.json").is_file()


def test_the_open_sets_files_are_served_and_nothing_outside_them(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    prep.release.set()
    call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path, tiny_video))})
    wait_until(lambda: not api.prepare_status()["running"])
    job = api.job
    (job.dir / "review.mp4").write_bytes(b"r")
    (job.dir / "screen" / "frames").mkdir()
    (job.dir / "screen" / "frames" / "01.jpg").write_bytes(b"j")
    assert api.media_path("review.mp4") == job.dir / "review.mp4"
    assert api.media_path("audio.wav") is None
    assert api.set_file("frames/01.jpg") == job.dir / "screen" / "frames" / "01.jpg"
    assert api.set_file("moments.json") == job.dir / "screen" / "moments.json"
    for bad in ("../review.json", "..\\review.json", "frames/../../review.json", "C:/Windows/win.ini", "x.exe"):
        assert api.set_file(bad) is None


def test_naming_the_songs_is_a_switch_that_starts_on():
    assert normalize_settings({})["songs"] == {"auto": True}
    assert normalize_settings({"songs": {"auto": False}})["songs"] == {"auto": False}
    assert DEFAULT_SETTINGS["songs"] == {"auto": True}


def test_a_page_still_showing_another_set_cant_save_or_export_into_this_one(tmp_path, tiny_video):
    api, prep = sets_api(tmp_path)
    prep.release.set()
    call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path, tiny_video, "A.mp4"))})
    wait_until(lambda: not api.prepare_status()["running"])
    other, here = str(tmp_path / "B.mixclip"), str(tmp_path / "A.mixclip")
    clip = {"start": 0, "end": 1, "crop_x": 0.5, "bpm": 120, "type": "drop", "set_time": 0.5, "bars": 2}
    for method, path, body in (("PUT", "/api/review", {"v": 2, "m": {}}), ("POST", "/api/export", {"clips": [clip]}),
                               ("POST", "/api/follow", {"start": 0, "end": 1})):
        status, obj = call(api, method, path, {**body, "job": other})
        assert status == 409 and "reload" in obj["error"], path
    assert call(api, "PUT", "/api/review", {"v": 2, "m": {}, "job": here})[0] == 200
