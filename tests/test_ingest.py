import subprocess
from pathlib import Path

import pytest
import soundfile as sf

from mixclip.ingest import extract_audio
from mixclip.job import Job


@pytest.fixture(scope="module")
def tiny_video(tmp_path_factory) -> Path:
    """A 3-second test video with a 440 Hz tone, made with FFmpeg."""
    out = tmp_path_factory.mktemp("src") / "tiny set.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y",
         "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=3",
         "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)],
        check=True,
    )
    return out


def test_extracts_48k_stereo_wav_of_the_whole_source(tiny_video, tmp_path):
    job = Job.for_source(tiny_video, tmp_path / "job")
    wav = extract_audio(job)
    info = sf.info(wav)
    assert wav == job.audio_wav
    assert info.samplerate == 48000 and info.channels == 2
    assert info.duration == pytest.approx(3.0, abs=0.1)


def test_can_stop_early_for_a_partly_downloaded_source(tiny_video, tmp_path):
    job = Job.for_source(tiny_video, tmp_path / "job")
    info = sf.info(extract_audio(job, to_seconds=1.5))
    assert info.duration == pytest.approx(1.5, abs=0.05)


def test_second_run_skips_the_finished_step(tiny_video, tmp_path):
    job = Job.for_source(tiny_video, tmp_path / "job")
    first = extract_audio(job).stat().st_mtime_ns
    second = extract_audio(job).stat().st_mtime_ns
    assert first == second


def test_no_half_written_file_is_left_when_ffmpeg_fails(tmp_path):
    bad = tmp_path / "not a video.mp4"
    bad.write_bytes(b"this is not a video")
    job = Job.for_source(bad, tmp_path / "job")
    with pytest.raises(RuntimeError):
        extract_audio(job)
    assert not job.audio_wav.exists()
    assert list(job.dir.glob("*.part*")) == []
