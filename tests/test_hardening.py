"""Edge cases found in the 2026-12-10 audit, before MixClip was installed for everyday use."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mixclip import export as ex
from mixclip.api import ReviewApi, _write_json, check_video
from mixclip.brand import BrandSpec, layout
from mixclip.export import ClipSpec, ExportSettings, _run, export_clips, probe_source
from mixclip.job import Job
from mixclip.sets import SetList

ROOT = Path(__file__).resolve().parents[1]


def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True)


def spec(**kw):
    base = dict(start=0.5, end=2.5, crop_x=0.5, bpm=120.0, type="drop", set_time=1.5, bars=1)
    base.update(kw)
    return ClipSpec(**base)


def video(path, sound=True, size="640x360", secs=4):
    path.parent.mkdir(parents=True, exist_ok=True)
    a = ["-f", "lavfi", "-i", f"sine=frequency=330:sample_rate=48000:duration={secs}", "-ac", "2", "-c:a", "aac"] if sound else []
    ff("-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={secs}", *a[:6], "-c:v", "libx264",
       "-pix_fmt", "yuv420p", *a[6:], "-shortest", str(path))
    return path


# ---- FFmpeg can't freeze a step, and Stop always works ----

def test_lots_of_error_text_from_ffmpeg_cannot_freeze_a_step():
    cmd = [sys.executable, "-c", "import sys; sys.stderr.write('x' * 400000 + '\\nlast line\\n'); sys.stderr.flush();"
                                 "print('out_time_us=1000000', flush=True)"]
    box = {}
    t = threading.Thread(target=lambda: box.update(r=_run(cmd, 1.0, lambda f: None, lambda: False)), daemon=True)
    t.start(); t.join(30)
    assert not t.is_alive(), "the step froze on FFmpeg's error text"
    code, err, cancelled = box["r"]
    assert code == 0 and not cancelled and err.strip().endswith("last line")


def test_stop_works_even_while_ffmpeg_says_nothing():
    t0 = time.time()
    code, err, cancelled = _run([sys.executable, "-c", "import time; time.sleep(60)"], 1.0, lambda f: None,
                                lambda: time.time() - t0 > 0.5)
    assert cancelled and time.time() - t0 < 8


# ---- names with accents and emoji ----

def test_a_set_with_accents_and_emoji_in_its_path_exports_with_loudness_on(tmp_path):
    src = video(tmp_path / "Á set 😍 & 100%" / "night Ýс 🙏.mp4")
    res = export_clips(src, [spec()], ExportSettings(encoder="cpu"), tmp_path / "out")
    assert res.error == "" and len(res.clips) == 1 and res.clips[0].problems == []


def test_the_installed_engine_can_print_any_set_name():
    loader = importlib.machinery.SourceFileLoader("launch", str(ROOT / "tools" / "launch.pyw"))
    spec_ = importlib.util.spec_from_loader("launch", loader); launch = importlib.util.module_from_spec(spec_)
    loader.exec_module(launch)
    r = subprocess.run([sys.executable, "-c", "print('Opening night Ýс 😍🙏')"], env=launch.engine_env(),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert r.returncode == 0, r.stderr


# ---- a phone video filmed upright ----

def test_a_phone_video_filmed_upright_is_seen_upright(tmp_path):
    flat = video(tmp_path / "flat.mp4", sound=False, size="320x180", secs=1)
    phone = tmp_path / "phone.mp4"
    ff("-display_rotation", "90", "-i", str(flat), "-c", "copy", str(phone))
    info = probe_source(phone)
    assert (info["width"], info["height"]) == (180, 320)


# ---- saving ----

def test_saving_waits_out_a_file_another_request_has_open(tmp_path, monkeypatch):
    real, calls = os.replace, {"n": 0}

    def busy_then_free(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError(5, "Access is denied")
        return real(a, b)
    monkeypatch.setattr(os, "replace", busy_then_free)
    _write_json(tmp_path / "review.json", {"a": 1})
    assert json.loads((tmp_path / "review.json").read_text()) == {"a": 1} and calls["n"] == 3


def test_an_unexpected_error_is_a_plain_message_not_a_dropped_connection(tmp_path, monkeypatch):
    src = tmp_path / "set.mp4"; src.write_bytes(b"v")
    api = ReviewApi(Job.for_source(src).ensure(), tmp_path / "s.json")
    def boom(data):
        raise RuntimeError("the disk said no")
    monkeypatch.setattr(api, "put_review", boom)
    status, obj = api.handle("PUT", "/api/review", b'{"v": 2, "m": {}}')
    assert status == 500 and "the disk said no" in obj["error"]


# ---- sets ----

def test_two_videos_with_the_same_name_in_one_folder_cant_share_a_set(tmp_path):
    a, b = tmp_path / "night.mp4", tmp_path / "night.mov"
    a.write_bytes(b"x"); b.write_bytes(b"y")
    sets = SetList(tmp_path / "sets.json")
    sets.add(a)
    assert sets.clash(b) == a and sets.clash(a) is None
    with pytest.raises(ValueError):
        sets.add(b)


def test_a_video_with_no_sound_is_turned_away_when_it_is_added(tmp_path):
    silent = video(tmp_path / "silent.mp4", sound=False, secs=1)
    got, why = check_video(str(silent), lambda p: 1e12)
    assert got is None and "no sound" in why


# ---- export: plain messages, no half files ----

def test_a_moved_video_says_so_plainly_and_leaves_no_empty_folder(tmp_path):
    res = export_clips(tmp_path / "gone.mp4", [spec()], ExportSettings(), tmp_path / "out")
    assert "can't find the set's video" in res.error.lower() and "unplugged" in res.error
    assert not (tmp_path / "out").exists() or not any((tmp_path / "out").iterdir())


def test_an_export_folder_that_isnt_there_says_so_plainly(tmp_path):
    src = video(tmp_path / "set.mp4", secs=3)
    blocker = tmp_path / "a file"; blocker.write_text("not a folder")
    res = export_clips(src, [spec()], ExportSettings(encoder="cpu"), blocker / "clips")
    assert "export folder" in res.error and str(blocker) in res.error


def test_a_failed_clip_leaves_no_half_written_file_behind(tmp_path, monkeypatch):
    src = video(tmp_path / "set.mp4", secs=3)
    res = export_clips(src, [spec(), spec(start=1.0, end=3.0)], ExportSettings(encoder="cpu"), tmp_path / "out")
    assert res.ok and not list(res.folder.glob("*.part*"))

    def half(cmd, duration, on_progress, should_cancel):
        Path(cmd[-1]).write_bytes(b"half a clip")
        return 1, "boom", False
    monkeypatch.setattr(ex, "_run", half)
    res2 = export_clips(src, [spec()], ExportSettings(encoder="cpu"), tmp_path / "out2")
    assert not list((tmp_path / "out2").iterdir()) and res2.clips[0].problems


# ---- the words on the frame ----

def test_the_longest_words_allowed_stay_inside_the_frame():
    for corner in ("tl", "tr"):
        L = layout(spec(who="x" * 80), BrandSpec(corner=corner), 1080, 1920)
        width = 0.6 * L["size"] * 80 + 2 * L["bw"]
        x = 1080 - 64 - width if corner == "tr" else float(L["text_x"])
        assert 0 <= x and x + width <= 1080
    assert len(layout(spec(who="y" * 200), BrandSpec(), 1080, 1920)["who"]) == 80


# ---- a video where MixClip can't keep the set's files (2027-01-01 audit) ----
def test_a_video_whose_folder_cant_take_the_sets_files_is_refused_in_plain_words(tmp_path):
    import subprocess
    video = tmp_path / "night.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(video)], check=True)
    (tmp_path / "night.mixclip").write_text("in the way", encoding="utf-8")   # stands in for a folder Windows won't let us write
    got, why = check_video(str(video), lambda p: 1e12)
    assert got is None and "can't write" in why and "copy the video" in why and "WinError" not in why
    (tmp_path / "night.mixclip").unlink()
    got, why = check_video(str(video), lambda p: 1e12)
    assert got == video and why == "" and not (tmp_path / "night.mixclip").exists()   # nothing left behind by the check
