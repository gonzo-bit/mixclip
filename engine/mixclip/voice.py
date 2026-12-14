"""A clip's voiceover.

The voice is recorded on the review screen or picked from a file; either way it becomes a mono 48 kHz WAV in the
set's folder (voice\\). In the exported clip it sits where the clip says (`at`, seconds into the clip: over the start
by default), brought to a steady loudness, with the music turned down under it. The music comes back up on the first
bar line after the voice ends, so a drop that follows still lands at full level. The clean clip is never touched.
"""

from __future__ import annotations

import math
import subprocess
from pathlib import Path

import soundfile as sf

DUCK = 0.25          # the music under the voice: a quarter (about -12 dB)
RAMP = 0.12          # seconds to go down and come back up
VOICE_LUFS = -14.0   # the clip's own target, so the voice sits level with the music at full


def duck_span(at: float, length: float, bpm: float, clip_len: float, back: float | None = None) -> tuple[float, float]:
    """(from, to) in clip time: from the voice's start to the first bar line at or after its end. The screen sends that
    bar line (`back`): it knows the set's real bars, which drift from the clip's tempo. Without it, bar lines are
    counted every 4 beats from the clip's start."""
    bar = 240.0 / bpm if bpm > 0 else 2.0
    end = at + length
    if back is None or back < min(end, clip_len) - 0.05:
        back = math.ceil(end / bar - 1e-6) * bar
    return max(0.0, at), min(clip_len, back)


def convert_voice(src: Path, out: Path, ffmpeg: str = "ffmpeg") -> float:
    """Any recording (the browser's WebM, a phone's M4A, a WAV, an MP3) to a mono 48 kHz WAV; returns its length.
    Raises ValueError when FFmpeg finds no sound in it."""
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(src), "-vn",
                            "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", str(out)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise ValueError("MixClip needs FFmpeg to read recordings, and it isn't on this computer") from e
    if r.returncode != 0 or not out.is_file():
        out.unlink(missing_ok=True)
        raise ValueError("that file has no sound MixClip can read")
    seconds = sf.info(str(out)).duration
    if seconds < 0.2:
        out.unlink(missing_ok=True)
        raise ValueError("the recording is empty")
    return float(seconds)


def audio_graph(music: str, voice_in: str, at: float, length: float, bpm: float, clip_len: float,
                back: float | None = None) -> str:
    """FFmpeg filters: the clip's sound (`music`, e.g. [0:a]) ducked under the voice (`voice_in`), mixed to [aout]."""
    a, b = duck_span(at, length, bpm, clip_len, back)
    down = f"clip((t-{a - RAMP:.3f})/{RAMP},0,1)"
    up = f"clip(({b + RAMP:.3f}-t)/{RAMP},0,1)"
    gain = f"1-{1 - DUCK:.3f}*min({down},{up})"
    ms = max(0, round(at * 1000))
    return (f"{music}volume='{gain}':eval=frame[duck];"
            f"{voice_in}aformat=channel_layouts=mono,loudnorm=I={VOICE_LUFS:.1f}:TP=-2:LRA=11,aresample=48000,asetpts=N/SR/TB,"
            f"aformat=channel_layouts=stereo,adelay={ms}:all=1,apad[vo];"
            f"[duck][vo]amix=inputs=2:normalize=0:duration=first,alimiter=limit=0.84:level=false,"
            f"atrim=0:{clip_len:.3f}[aout]")
