import os
import time
from pathlib import Path

from mixclip.job import Job


def _touch(p: Path, mtime: float | None = None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def test_default_job_folder_sits_next_to_the_source(tmp_path):
    src = _touch(tmp_path / "sets" / "MOOD set.mp4")
    job = Job.for_source(src)
    assert job.dir == tmp_path / "sets" / "MOOD set.mixclip"


def test_job_folder_can_be_chosen(tmp_path):
    src = _touch(tmp_path / "a.mp4")
    job = Job.for_source(src, tmp_path / "elsewhere")
    assert job.dir == tmp_path / "elsewhere"


def test_job_knows_its_file_paths(tmp_path):
    job = Job.for_source(_touch(tmp_path / "a.mp4"))
    assert job.audio_wav == job.dir / "audio.wav"
    assert job.analysis_json == job.dir / "analysis.json"
    assert job.review_json == job.dir / "review.json"
    assert job.out_dir == job.dir / "out"


def test_ensure_creates_the_folder_but_never_touches_the_source(tmp_path):
    src = _touch(tmp_path / "a.mp4", mtime=1_000_000)
    job = Job.for_source(src)
    job.ensure()
    assert job.dir.is_dir()
    assert src.read_bytes() == b"x" and src.stat().st_mtime == 1_000_000


def test_a_step_is_done_when_its_file_is_newer_than_the_source(tmp_path):
    src = _touch(tmp_path / "a.mp4", mtime=time.time() - 100)
    job = Job.for_source(src)
    job.ensure()
    assert not job.is_done(job.audio_wav)
    _touch(job.audio_wav)
    assert job.is_done(job.audio_wav)


def test_a_step_is_redone_when_the_source_changed_after_it(tmp_path):
    src = _touch(tmp_path / "a.mp4")
    job = Job.for_source(src)
    _touch(job.audio_wav, mtime=time.time() - 100)
    assert not job.is_done(job.audio_wav)
