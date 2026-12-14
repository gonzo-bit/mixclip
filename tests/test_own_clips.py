"""Clips made from scratch on the review screen: their file names, pictures and backups."""
import json
import shutil
import subprocess

import pytest

from mixclip.api import ReviewApi, _clip_spec
from mixclip.export import clip_filename, next_number
from mixclip.job import Job


def spec(**k):
    return _clip_spec({"start": 10, "end": 40, "crop_x": .5, "bpm": 120, "set_time": 20, "bars": 15, "type": "own", **k})


def test_an_own_clip_exports_under_its_own_name(tmp_path):
    name = clip_filename(3, spec(), "Night")
    assert name == "Night - Clip 03 - Pick.mp4"
    (tmp_path / name).touch()
    assert next_number(tmp_path, "Night") == 4


@pytest.fixture
def api(tmp_path):
    job = Job.for_source(tmp_path / "Night.mp4", tmp_path / "Night.mixclip").ensure()
    return ReviewApi(job, tmp_path / "settings.json")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg isn't installed")
def test_an_own_clip_gets_its_picture_from_the_review_copy(api):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=3:s=320x180", str(api.job.dir / "review.mp4")], check=True)
    f = api.set_file("own_1500.jpg")
    assert f is not None and f.is_file() and f.read_bytes()[:2] == b"\xff\xd8"
    for bad in ("own_99999000.jpg", "own_-1.jpg", "own_1.5.jpg", "own_..jpg"):
        got = api.set_file(bad)
        assert got is None or not got.is_file()


def test_clearing_own_clips_keeps_a_backup_too(api):
    api.put_review({"v": 2, "saved": 1, "own": [{"time": 60, "bpm": 120}], "m": {}})
    api.put_review({"v": 2, "saved": 2, "base": 1, "own": [], "m": {}})
    kept = list(api.job.dir.glob("review.backup-*.json"))
    assert len(kept) == 1 and json.loads(kept[0].read_text())["own"]
