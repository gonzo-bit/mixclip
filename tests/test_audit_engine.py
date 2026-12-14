"""Found by the 2026-12-14 engine audit, before the installer: each test failed first."""
import json
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from mixclip import prepare, screen
from mixclip.api import ReviewApi, check_video
from mixclip.export import ClipSpec, ExportSettings, crop_window, export_clips
from mixclip.job import Job
from mixclip.logos import LogoShelf
from mixclip.sets import SetList
from test_api import call, clip, job, run_export, scan_api, wait_until  # noqa: F401 - the job fixture
from test_api_sets import FakePreparer, tiny_video, video_in  # noqa: F401 - the tiny_video fixture

CPU = ExportSettings(encoder="cpu", width=720, height=1280, loudness=False, quality="small")
SOUND = ["-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=4"]
X264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest"]


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def spec(**kw):
    return ClipSpec(**{**dict(start=0.5, end=2.5, crop_x=0.5, bpm=120.0, type="drop", set_time=1.5, bars=1), **kw})


def stream(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,pix_fmt,color_transfer,color_primaries", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)["streams"][0]


# ---- saving ----

def test_saves_landing_together_never_spoil_the_file(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    doc = {"v": 2, "m": {f"drop@{i}.00": {"state": "kept", "who": "x" * 60} for i in range(300)}}
    bad = []

    def save(n):
        status, obj = call(api, "PUT", "/api/review", {**doc, "saved": n})
        if status != 200:
            bad.append(obj)
    for round_ in range(15):
        ts = [threading.Thread(target=save, args=(round_ * 10 + k,)) for k in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        json.loads(job.review_json.read_text(encoding="utf-8"))
    assert not bad
    assert [p.name for p in job.dir.iterdir() if "tmp" in p.name] == []


@pytest.mark.parametrize("damage", [b'{"v": 2, "m": {"drop@24.00": {"state": "ke', b"\xff\xfe\x00broken"])
def test_a_damaged_decision_file_is_set_aside_not_overwritten(job, tmp_path, damage):
    job.review_json.write_bytes(damage)
    api = ReviewApi(job, tmp_path / "s.json")
    status, st = call(api, "GET", "/api/state")
    assert status == 200 and st["review"] is None and st["review_damaged"] is True
    assert call(api, "PUT", "/api/review", {"v": 2, "saved": 5, "base": None, "m": {"a": {"state": "kept"}}})[0] == 200
    aside = list(job.dir.glob("review.damaged-*.json"))
    assert len(aside) == 1 and aside[0].read_bytes() == damage
    assert call(api, "GET", "/api/state")[1]["review_damaged"] is False


def test_a_damaged_settings_file_still_opens_the_screen(job, tmp_path):
    (tmp_path / "s.json").write_bytes(b"\xff\xfe\x00broken")
    assert call(ReviewApi(job, tmp_path / "s.json"), "GET", "/api/state")[0] == 200


def test_changing_the_set_list_from_two_requests_at_once_loses_no_set(tmp_path):
    sets = SetList(tmp_path / "sets.json")
    ts = [threading.Thread(target=sets.add, args=(tmp_path / f"set {i}.mp4",)) for i in range(16)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(sets.all()) == 16


def test_a_damaged_set_list_is_kept_aside_before_a_new_one_is_written(tmp_path):
    (tmp_path / "sets.json").write_text('{"sets": [{"name": "my only list')
    sets = SetList(tmp_path / "sets.json")
    sets.add(tmp_path / "new.mp4")
    aside = list(tmp_path.glob("sets.damaged-*.json"))
    assert len(aside) == 1 and "my only list" in aside[0].read_text() and len(sets.all()) == 1


def test_a_damaged_logo_list_is_rebuilt_from_the_logos_themselves(tmp_path):
    ff("-f", "lavfi", "-i", "color=red:s=200x100:d=1", "-frames:v", "1", tmp_path / "a.png")
    shelf = LogoShelf(tmp_path / "logos")
    shelf.add("My Crew", (tmp_path / "a.png").read_bytes())
    (tmp_path / "logos" / "logos.json").write_text("")
    assert [(l["id"], l["w"], l["h"]) for l in shelf.list()] == [("my-crew", 200, 100)]
    shelf.add("Second", (tmp_path / "a.png").read_bytes())
    assert {l["id"] for l in shelf.list()} == {"my-crew", "second"}


# ---- getting a set ready ----

def _fake_tracker(monkeypatch, fails_on="cuda"):
    used = []

    class File2Beats:
        def __init__(self, checkpoint_path, device, dbn):
            self.device = device

        def __call__(self, wav):
            used.append(self.device)
            if self.device == fails_on:
                raise RuntimeError("CUDA error: no kernel image is available for execution on the device")
            return [0.5, 1.0], [0.5]
    cuda = types.SimpleNamespace(is_available=lambda: True, empty_cache=lambda: used.append("cleared"))
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=cuda))
    monkeypatch.setitem(sys.modules, "beat_this", types.ModuleType("beat_this"))
    monkeypatch.setitem(sys.modules, "beat_this.inference", types.SimpleNamespace(File2Beats=File2Beats))
    from mixclip import beats
    monkeypatch.setattr(beats, "_model", None)
    return beats, used


def test_the_processor_takes_over_when_the_graphics_card_cannot_find_the_beats(monkeypatch, tmp_path):
    beats, used = _fake_tracker(monkeypatch)
    b, d = beats.track_beats(tmp_path / "x.wav")
    assert list(b) == [0.5, 1.0] and used == ["cuda", "cleared", "cpu"]
    beats.track_beats(tmp_path / "x.wav")
    assert used[-1] == "cpu" and used.count("cuda") == 1        # it doesn't try the card again


def test_a_failure_on_the_processor_is_still_reported(monkeypatch, tmp_path):
    beats, _ = _fake_tracker(monkeypatch, fails_on="cpu")
    sys.modules["torch"].cuda.is_available = lambda: False
    with pytest.raises(RuntimeError):
        beats.track_beats(tmp_path / "x.wav")


def test_song_naming_gives_up_quickly_with_no_internet_and_saves_nothing(tmp_path):
    from mixclip.songid import identify
    sf.write(str(tmp_path / "a.wav"), np.zeros((8000 * 300, 1), dtype="float32"), 8000)
    calls = []

    def offline(_):
        calls.append(1)
        raise ConnectionError("no route")
    with pytest.raises(ConnectionError, match="internet"):
        identify(tmp_path / "a.wav", lookup=offline, pause=0)
    assert len(calls) == 3


def test_one_lost_answer_does_not_stop_the_song_naming(tmp_path):
    from mixclip.songid import identify
    sf.write(str(tmp_path / "a.wav"), np.zeros((8000 * 200, 1), dtype="float32"), 8000)
    n = []

    def flaky(_):
        n.append(1)
        if len(n) % 2:
            raise ConnectionError("blip")
        return {"track": {"title": "T", "subtitle": "A"}}
    rows = identify(tmp_path / "a.wav", lookup=flaky, pause=0)
    assert [r["title"] for r in rows][:4] == [None, "T", None, "T"]


def test_the_sets_sound_stays_on_the_videos_clock_when_it_starts_late(tmp_path):
    src = tmp_path / "late.mov"
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=6", "-itsoffset", "0.5", "-f", "lavfi", "-i",
       "aevalsrc='if(between(t,3,3.1),sin(2000*t),0)':s=48000:d=5", "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
       "-c:a", "pcm_s16le", src)
    for name, pull in (("a", lambda j: prepare.extract_audio_step(j, lambda f: None, lambda: False, {})),
                       ("b", lambda j: __import__("mixclip.ingest", fromlist=["x"]).extract_audio(j))):
        j = Job.for_source(src, tmp_path / name).ensure()
        pull(j)
        x, sr = sf.read(str(j.audio_wav))
        assert np.argmax(np.abs(x[:, 0]) > 0.1) / sr == pytest.approx(3.5, abs=0.02), name


def test_cover_frames_work_in_a_folder_with_a_percent_sign(tmp_path):
    folder = tmp_path / "100%dnb.mixclip"
    folder.mkdir()
    ff("-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=4", "-c:v", "libx264", folder / "review.mp4")
    screen._frames(folder / "review.mp4", [{"time": 1.0}], folder / "screen" / "frames")
    assert (folder / "screen" / "frames" / "01.jpg").is_file()


def test_a_second_set_added_while_one_gets_ready_waits_its_turn(tmp_path, tiny_video):
    prep = FakePreparer()
    api = ReviewApi(None, tmp_path / "s.json", sets_path=tmp_path / "sets.json", preparer=prep)
    a, b = video_in(tmp_path / "x", tiny_video, "A.mp4"), video_in(tmp_path / "x", tiny_video, "B.mp4")
    call(api, "POST", "/api/sets", {"video": str(a)})
    assert prep.started.wait(2)
    assert call(api, "POST", "/api/sets", {"video": str(b)})[0] == 200
    listed = {s["name"]: s for s in call(api, "GET", "/api/sets")[1]["sets"]}
    assert listed["A"]["preparing"] and listed["B"]["queued"] and not listed["A"]["queued"]
    prep.release.set()
    wait_until(lambda: len(prep.jobs) == 2 and not api.prepare_status()["running"], "the second set")
    assert prep.jobs[1].source == b and api.prepare_status()["ok"]


def test_stopping_the_first_set_also_empties_the_queue(tmp_path, tiny_video):
    prep = FakePreparer()
    api = ReviewApi(None, tmp_path / "s.json", sets_path=tmp_path / "sets.json", preparer=prep)
    for n in "AB":
        call(api, "POST", "/api/sets", {"video": str(video_in(tmp_path / "x", tiny_video, f"{n}.mp4"))})
    assert prep.started.wait(2)
    call(api, "POST", "/api/prepare/cancel")
    wait_until(lambda: not api.prepare_status()["running"], "the stop")
    time.sleep(0.1)
    assert len(prep.jobs) == 1


def test_a_scan_held_up_by_the_one_before_it_starts_when_that_one_ends(job, tmp_path):
    api, scanner = scan_api(job, tmp_path)
    assert api.start_people_scan() and scanner.started.wait(2)
    other = Job(tmp_path / "two.mp4", tmp_path / "two.mixclip").ensure()
    (other.dir / "review.mp4").write_bytes(b"x")
    api._open(other)                                    # the first set's scan is told to stop, and takes a moment
    api.start_people_scan()
    wait_until(lambda: scanner.calls == 2, "the second set's scan")
    assert api.people_status()["state"] == "scanning"
    scanner.release.set()


def test_no_ffmpeg_is_said_plainly(tmp_path, tiny_video, monkeypatch):
    from mixclip import api as api_mod
    from mixclip.voice import convert_voice

    def gone(*a, **k):
        raise FileNotFoundError(2, "The system cannot find the file specified")
    monkeypatch.setattr(api_mod, "duration_of", gone)
    assert "FFmpeg" in check_video(str(tiny_video), lambda p: 1e15)[1]
    with pytest.raises(ValueError, match="FFmpeg"):
        convert_voice(tiny_video, tmp_path / "v.wav", ffmpeg="no-such-ffmpeg-here")
    res = export_clips(tiny_video, [spec()], CPU, tmp_path / "out", ffprobe="no-such-ffprobe-here")
    assert "FFmpeg" in res.error


# ---- exports ----

def test_a_very_tall_video_is_cropped_not_stretched():
    assert crop_window(1080, 2340, 0.3) == (0, 1080, 1920)
    assert crop_window(1080, 1920, 1.0) == (0, 1080, 1920)


def circle(tmp_path, w, h, sar):
    src = tmp_path / f"{w}x{h}.mp4"
    ff("-f", "lavfi", "-i", f"nullsrc=s={w}x{h}:r=30:d=4,geq=lum='if(lt(hypot((X-{w / 2})*{sar},Y-{h / 2}),150),235,16)':cb=128:cr=128",
       *SOUND, "-vf", f"setsar={sar}", *X264, src)
    res = export_clips(src, [spec()], CPU, tmp_path / "out")
    assert res.ok, res.clips
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(res.clips[0].path), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True).stdout
    ys, xs = np.where(np.frombuffer(raw, np.uint8).reshape(1280, 720) > 128)
    return np.ptp(xs) / np.ptp(ys)


@pytest.mark.parametrize("w,h,sar", [(1080, 2340, 1), (1440, 1080, 1.3333)])
def test_a_circle_stays_round_whatever_the_videos_shape(tmp_path, w, h, sar):
    assert circle(tmp_path, w, h, sar) == pytest.approx(1.0, abs=0.02)


def test_an_hdr_recording_comes_out_as_ordinary_video(tmp_path):
    src = tmp_path / "hlg.mp4"
    hdr = "color_trc=arib-std-b67:color_primaries=bt2020:colorspace=bt2020nc"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", *SOUND, "-vf", f"format=yuv420p10le,setparams={hdr}:range=tv", "-c:v", "libx265",
       "-x265-params", "log-level=error", "-color_trc", "arib-std-b67", "-color_primaries", "bt2020", "-colorspace", "bt2020nc",
       "-c:a", "aac", "-shortest", src)
    res = export_clips(src, [spec()], CPU, tmp_path / "out")
    assert res.ok, res.clips
    s = stream(res.clips[0].path)
    assert (s["pix_fmt"], s["color_transfer"], s["color_primaries"]) == ("yuv420p", "bt709", "bt709")


def test_a_clip_whose_voice_recording_is_gone_says_so(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    v = {"file": "voice/voice-gone.wav", "at": 0, "len": 2}
    _, got = run_export(api, {"clips": [clip(voice=v), clip()]})
    assert "voice recording" in got["specs"][0].missing and not got["specs"][1].missing
    src = tmp_path / "s.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", *SOUND, *X264, src)
    res = export_clips(src, [spec(missing="its voice recording is gone")], CPU, tmp_path / "out")
    assert not res.ok and res.clips[0].problems == ["its voice recording is gone"] and len(res.clips) == 1


def test_a_clip_that_is_not_where_it_should_be_is_never_called_checked(tmp_path, monkeypatch):
    from mixclip import export as ex
    src = tmp_path / "s.mp4"
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", *SOUND, *X264, src)
    monkeypatch.setattr(ex, "_run", lambda *a, **k: (0, "", False))         # FFmpeg says it worked...
    monkeypatch.setattr(ex, "check_clip", lambda *a, **k: [])               # ...and can read what it wrote
    res = export_clips(src, [spec()], CPU, tmp_path / "out")
    assert not res.ok and res.clips[0].problems


def test_a_long_name_in_a_deep_folder_is_shortened_to_what_windows_takes(tmp_path):
    src = tmp_path / ("A very long downloaded video name " * 3).strip()
    src = src.with_name(src.name + ".mp4")
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", *SOUND, *X264, src)
    deep = tmp_path / "d"
    while len(str(deep)) < 185:
        deep = deep / "deeper"
    res = export_clips(src, [spec(), spec()], CPU, deep)
    again = export_clips(src, [spec()], CPU, deep)
    assert res.ok and again.ok
    names = [c.path.name for c in res.clips + again.clips]
    assert all(len(str(deep / n)) + len(".top.part") < 255 for n in names)
    assert ["Clip 01" in names[0], "Clip 02" in names[1], "Clip 03" in names[2]] == [True] * 3


def test_an_export_that_could_not_start_does_not_block_the_next_one(job, tmp_path, monkeypatch):
    api = ReviewApi(job, tmp_path / "s.json")

    def boom(*a):
        raise RuntimeError("boom")
    monkeypatch.setattr(api, "_brand", boom)
    assert call(api, "POST", "/api/export", {"clips": [clip()]})[0] == 500
    assert not api.busy()


# ---- the local server ----

def _server(tmp_path, api):
    from mixclip.serve import make_server
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("screen")
    srv = make_server(tmp_path / "ui", {}, port=0, api=api)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_a_website_posing_as_this_computer_gets_nothing(job, tmp_path):
    (job.dir / "review.mp4").write_bytes(b"film")
    srv, url = _server(tmp_path, ReviewApi(job, tmp_path / "s.json"))
    try:
        for path in ("/index.html", "/media/review.mp4", "/set/moments.json", "/logos/mixclub.png", "/api/ping?w=evil"):
            for method in ("GET", "HEAD"):
                req = urllib.request.Request(url + path, headers={"Host": "evil.example"}, method=method)
                with pytest.raises(urllib.error.HTTPError) as e:
                    urllib.request.urlopen(req, timeout=5)
                assert e.value.code == 403, path
        assert urllib.request.urlopen(url + "/media/review.mp4", timeout=5).read() == b"film"
    finally:
        srv.shutdown(); srv.server_close()


def test_a_big_decision_list_is_saved_and_a_silly_one_is_refused_plainly(job, tmp_path):
    srv, url = _server(tmp_path, ReviewApi(job, tmp_path / "s.json"))

    def put(path, body):
        return urllib.request.urlopen(urllib.request.Request(url + path, data=body, method="PUT",
                                                             headers={"Content-Type": "application/json"}), timeout=20)
    try:
        doc = {"v": 2, "saved": 1, "m": {f"drop@{i}": {"state": "kept", "who": "x" * 1000} for i in range(3000)}}
        assert put("/api/review", json.dumps(doc).encode()).status == 200
        with pytest.raises(urllib.error.HTTPError) as e:
            put("/api/settings", b" " * 1_500_000)
        assert e.value.code == 413
    finally:
        srv.shutdown(); srv.server_close()
