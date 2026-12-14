"""Getting a set ready: every step from the video to the review screen, in order, skipping what's done."""
import os
import subprocess
import time
from pathlib import Path

import pytest

from mixclip.job import Job
from mixclip.prepare import STAGES, Step, prepare, review_copy, space_problem

SETTINGS = {"people": {"auto": True}, "songs": {"auto": True}}


@pytest.fixture
def job(tmp_path) -> Job:
    src = tmp_path / "set.mp4"
    src.write_bytes(b"video")
    os.utime(src, (1000, 1000))
    return Job.for_source(src).ensure()


def step(name, ran, out=None, inputs=(), optional=False, wanted=None, fail=False, cancel_at=None):
    def run(job, progress, cancel, settings):
        ran.append(name)
        progress(0.5)
        if fail:
            raise RuntimeError(f"{name} broke")
        if cancel_at == name:
            return False
        (job.dir / (out or f"{name}.out")).write_text("x")
        return True
    return Step(name, name.title(), lambda j: j.dir / (out or f"{name}.out"), lambda j: [j.dir / i for i in inputs],
                run, optional=optional, wanted=wanted or (lambda s: True))


def test_the_steps_run_stage_by_stage_and_say_how_they_went(job):
    ran, events = [], []
    stages = [[step("a", ran)], [step("b", ran, inputs=["a.out"]), step("c", ran, inputs=["a.out"])],
              [step("d", ran, inputs=["b.out", "c.out"])]]
    res = prepare(job, SETTINGS, events.append, stages=stages)
    assert res["ok"] and ran[0] == "a" and set(ran[1:3]) == {"b", "c"} and ran[3] == "d"
    assert res["steps"] == {"a": "done", "b": "done", "c": "done", "d": "done"}
    assert {"kind": "step", "name": "b", "state": "running", "fraction": 0.5} in [
        {k: e.get(k) for k in ("kind", "name", "state", "fraction")} for e in events]
    assert events[-1]["kind"] == "done" and events[-1]["ok"]


def test_a_finished_step_is_skipped_until_something_it_uses_is_newer(job):
    ran = []
    stages = [[step("a", ran)], [step("b", ran, inputs=["a.out"])]]
    prepare(job, SETTINGS, lambda e: None, stages=stages)
    ran.clear()
    res = prepare(job, SETTINGS, lambda e: None, stages=stages)
    assert ran == [] and res["steps"] == {"a": "skipped", "b": "skipped"}
    os.utime(job.dir / "b.out", (time.time() - 100, time.time() - 100))
    prepare(job, SETTINGS, lambda e: None, stages=stages)
    assert ran == ["b"]


def test_steps_switched_off_in_settings_are_left_out(job):
    ran = []
    stages = [[step("a", ran), step("songs", ran, wanted=lambda s: s["songs"]["auto"])]]
    res = prepare(job, {"people": {"auto": True}, "songs": {"auto": False}}, lambda e: None, stages=stages)
    assert ran == ["a"] and res["steps"]["songs"] == "off" and res["ok"]


def test_an_optional_step_can_fail_without_stopping_the_set(job):
    ran = []
    stages = [[step("a", ran), step("songs", ran, optional=True, fail=True)], [step("b", ran, inputs=["a.out"])]]
    res = prepare(job, SETTINGS, lambda e: None, stages=stages)
    assert res["ok"] and "b" in ran and res["steps"]["songs"] == "failed" and "songs broke" in res["warnings"][0]


def test_a_needed_step_that_fails_stops_the_rest_and_says_why(job):
    ran = []
    stages = [[step("a", ran, fail=True)], [step("b", ran)]]
    res = prepare(job, SETTINGS, lambda e: None, stages=stages)
    assert not res["ok"] and ran == ["a"] and "a broke" in res["error"] and res["steps"]["b"] == "waiting"


def test_stopping_part_way_leaves_the_rest_waiting(job):
    ran = []
    stages = [[step("a", ran, cancel_at="a")], [step("b", ran)]]
    res = prepare(job, SETTINGS, lambda e: None, should_cancel=lambda: False, stages=stages)
    assert res["cancelled"] and ran == ["a"] and res["steps"] == {"a": "stopped", "b": "waiting"}


def test_the_real_steps_come_in_a_sensible_order():
    order = [[s.name for s in stage] for stage in STAGES]
    assert order == [["audio"], ["review", "songs", "keys"], ["people"], ["moments"], ["screen"]]


def test_the_review_copy_is_540_high_with_sound_and_a_keyframe_every_second(tmp_path):
    src = tmp_path / "set.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-g", "300", "-c:a", "aac",
                    "-shortest", str(src)], check=True)
    job = Job.for_source(src).ensure()
    fractions = []
    assert review_copy(job, fractions.append, lambda: False, {}, encoders=["libx264"]) is True
    out = job.dir / "review.mp4"
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height", "-of", "csv=p=0",
                            str(out)], capture_output=True, text=True).stdout
    assert "video,960,540" in probe and "audio" in probe and fractions and not list(job.dir.glob("*.part*"))
    keys = subprocess.run(["ffprobe", "-v", "error", "-skip_frame", "nokey", "-select_streams", "v", "-show_entries",
                           "frame=pts_time", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.split()
    assert len(keys) >= 3


def test_there_must_be_room_for_the_sound_and_the_review_copy():
    hour = 3600
    assert space_problem(hour, free=10e9) is None
    msg = space_problem(hour, free=1e9)
    assert msg and "GB" in msg
