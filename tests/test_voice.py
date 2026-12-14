import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from mixclip.brand import BrandSpec, make_branded
from mixclip.export import ClipSpec, ExportSettings, check_clip, export_clips
from mixclip.voice import convert_voice, duck_span

W, H = 216, 384
SETTINGS = ExportSettings(width=W, height=H, encoder="cpu")
BAR = 2.0   # 120 BPM


def spec(duration=8.0, **kw):
    return ClipSpec(start=0.0, end=duration, crop_x=0.5, bpm=120.0, type="drop", set_time=1.0, bars=4, **kw)


def test_the_music_comes_back_up_on_the_next_bar_after_the_voice():
    assert duck_span(0.0, 3.0, 120.0, 8.0) == pytest.approx((0.0, 4.0))
    assert duck_span(1.0, 2.5, 120.0, 8.0) == pytest.approx((1.0, 4.0))
    assert duck_span(0.0, 4.0, 120.0, 8.0) == pytest.approx((0.0, 4.0))   # ends on a bar line: back up right there
    assert duck_span(5.0, 6.0, 120.0, 8.0) == pytest.approx((5.0, 8.0))   # never past the clip's end


def test_any_recording_becomes_a_mono_48k_wav_and_its_length_is_known(tmp_path):
    src = tmp_path / "phone.m4a"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=700:sample_rate=44100:duration=2.5", "-ac", "2", "-c:a", "aac", str(src)], check=True)
    out = tmp_path / "voice.wav"
    seconds = convert_voice(src, out)
    info = sf.info(out)
    assert (info.samplerate, info.channels) == (48000, 1)
    assert seconds == pytest.approx(2.5, abs=0.06)


def test_a_file_that_is_not_sound_is_refused(tmp_path):
    src = tmp_path / "notes.m4a"
    src.write_bytes(b"not audio at all")
    with pytest.raises(ValueError):
        convert_voice(src, tmp_path / "voice.wav")


@pytest.fixture(scope="module")
def music_clip(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("clip") / "clip_01_drop_0-01.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=0x808080:s={W}x{H}:r=30:d=8",
                    "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=8",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


@pytest.fixture(scope="module")
def voice(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("voice") / "voice.wav"
    t = np.arange(int(2.5 * 48000)) / 48000
    sf.write(out, (0.3 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32), 48000)
    return out


def tone(path: Path, t0: float, t1: float, freq: float) -> float:
    """Level of one frequency in the clip's sound between two times."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.float32)[int(t0 * 48000):int(t1 * 48000)]
    spec_ = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / 48000)
    return float(spec_[(f > freq - 15) & (f < freq + 15)].max())


def test_the_voice_goes_over_the_start_with_the_music_low_until_the_next_bar(music_clip, voice, tmp_path):
    out = tmp_path / "voiced.mp4"
    s = spec(voice={"file": str(voice), "at": 0.0, "len": 2.5})
    code, err = make_branded(music_clip, out, s, BrandSpec(show=False), SETTINGS, "libx264")
    assert code == 0, err
    assert not check_clip(out, s, SETTINGS, 30.0)                                    # same length, sound kept
    assert tone(out, 0.5, 2.0, 1000) > 10 * tone(music_clip, 0.5, 2.0, 1000)        # the voice is there
    under, after = tone(out, 0.5, 2.0, 220), tone(out, 4.4, 7.5, 220)
    assert under < after / 2.5                                                      # music down under it
    assert tone(out, 2.7, 3.8, 1000) < tone(out, 0.5, 2.0, 1000) / 20               # voice over by 2.5 s
    assert tone(out, 2.7, 3.8, 220) < after / 2.5                                   # still low to the bar line (4 s)


def test_the_voice_can_sit_anywhere_in_the_clip(music_clip, voice, tmp_path):
    out = tmp_path / "voiced.mp4"
    s = spec(voice={"file": str(voice), "at": 4.0, "len": 2.5})
    code, err = make_branded(music_clip, out, s, BrandSpec(show=False), SETTINGS, "libx264")
    assert code == 0, err
    assert tone(out, 0.5, 3.5, 1000) < tone(out, 4.5, 6.0, 1000) / 20               # silent before 4 s
    assert tone(out, 0.5, 3.5, 220) > 2.5 * tone(out, 4.5, 6.0, 220)                # music full, then ducked


def test_a_clip_with_a_voice_gets_it_on_even_with_no_logo_or_words(music_clip, voice, tmp_path):
    s = spec(voice={"file": str(voice), "at": 0.0, "len": 2.5})
    src = tmp_path / "set.mp4"
    src.write_bytes(music_clip.read_bytes())
    res = export_clips(src, [s], ExportSettings(width=W, height=H, encoder="cpu", loudness=False), tmp_path / "out")
    assert [c.path.name for c in res.clips] == ["set - Clip 01 - Drop.mp4"], res
    assert tone(res.clips[0].path, 0.5, 2.0, 1000) > 10 * tone(music_clip, 0.5, 2.0, 1000)
    assert res.ok, [c.problems for c in res.clips]
