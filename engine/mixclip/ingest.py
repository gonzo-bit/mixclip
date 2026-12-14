"""Step 1: pull the set's audio out once, as a 48 kHz stereo WAV in the job folder.

The source is only read. FFmpeg writes to a temporary name first and the file is renamed into place only when
FFmpeg succeeds, so a crash never leaves a half-written audio.wav that a later run would mistake for finished.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .job import Job

SAMPLE_RATE = 48000
# sound that starts later than the picture gets silence in front, so a time in the WAV is the same time in the video;
# a set over 6 hours passes a plain WAV's 4 GB limit and becomes RF64
ON_THE_CLOCK = ["-af", "aresample=async=1:first_pts=0"]
BIG_WAV = ["-rf64", "auto"]
FFMPEG_TIMEOUT_S = 2 * 60 * 60  # a 66-minute set takes well under this; the cap only stops a hang


def extract_audio(job: Job, to_seconds: float | None = None) -> Path:
    job.ensure()
    if job.is_done(job.audio_wav):
        return job.audio_wav

    tmp = job.audio_wav.with_name("audio.part.wav")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(job.source)]
    if to_seconds is not None:
        cmd += ["-t", f"{to_seconds:.3f}"]
    cmd += ["-vn", *ON_THE_CLOCK, "-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", *BIG_WAV, str(tmp)]

    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=FFMPEG_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("FFmpeg took too long pulling the audio out") from exc
    if proc.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"FFmpeg couldn't read the audio: {proc.stderr.strip()[-500:]}")

    tmp.replace(job.audio_wav)
    return job.audio_wav
