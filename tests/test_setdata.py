"""Song names, keys and the screen's data for a set: the steps that used to be loose scripts."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from mixclip.job import Job

SR = 22050


def tone_wav(path: Path, seconds: float, freqs=(261.63, 329.63, 392.0)) -> Path:
    """A held chord (C major by default), stereo, as a set's audio."""
    t = np.arange(int(seconds * SR)) / SR
    y = sum(np.sin(2 * np.pi * f * t) for f in freqs) / len(freqs) * 0.3
    sf.write(path, np.stack([y, y], axis=1).astype(np.float32), SR)
    return path


# ---- song names (Shazam) ----

def test_one_snippet_every_30_seconds_is_looked_up_and_kept_with_its_time(tmp_path):
    from mixclip.songid import identify

    wav = tone_wav(tmp_path / "a.wav", 75)
    looked = []

    def lookup(snippet_path):
        looked.append(sf.info(snippet_path).duration)
        n = len(looked)
        return {"track": {"title": f"Song {n}", "subtitle": "Artist"}} if n != 2 else {}
    rows = identify(wav, lookup=lookup, pause=0)
    assert [r["t"] for r in rows] == [0, 30, 60]
    assert looked == pytest.approx([12, 12, 12], abs=0.01)
    assert rows[0]["title"] == "Song 1" and rows[0]["artist"] == "Artist" and rows[1]["title"] is None


def test_song_naming_can_be_stopped(tmp_path):
    from mixclip.songid import identify

    wav = tone_wav(tmp_path / "a.wav", 75)
    assert identify(wav, lookup=lambda p: {}, pause=0, should_cancel=lambda: True) is None


def test_shazam_is_not_told_where_anyone_is():
    from mixclip.songid import request_body

    body = json.loads(request_body("abc", 12000))
    assert body["timezone"] == "UTC" and body["geolocation"] == {} and body["signature"] == {"uri": "abc", "samplems": 12000}


# ---- keys ----

def test_a_held_c_major_chord_reads_as_c_major_8b(tmp_path):
    from mixclip.keys import estimate_keys

    rows = estimate_keys(tone_wav(tmp_path / "c.wav", 62))
    assert [r["t"] for r in rows] == [0, 30]
    assert rows[0]["key"] == "C" and rows[0]["camelot"] == "8B"


def test_key_guessing_can_be_stopped(tmp_path):
    from mixclip.keys import estimate_keys

    assert estimate_keys(tone_wav(tmp_path / "c.wav", 62), should_cancel=lambda: True) is None


# ---- the screen's data ----

@pytest.fixture
def ready_job(tmp_path) -> Job:
    job = Job(source=tmp_path / "set.mp4", dir=tmp_path / "set.mixclip").ensure()
    tone_wav(job.audio_wav, 6)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=size=960x540:rate=30:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(job.dir / "review.mp4")], check=True)
    moments = [{"type": "drop", "time": 1.0, "bar": 1, "in_bar": 0, "out_bar": 2, "bpm": 120.0, "score": 0.9},
               {"type": "rewind", "time": 3.0, "bar": 3, "in_bar": 1, "out_bar": 4, "bpm": 120.0, "score": 0.5}]
    bars = [{"start": 2.0 * i, "end": 2.0 * i + 2} for i in range(3)]
    job.analysis_json.write_text(json.dumps({"bars": bars, "moments": moments}))
    (job.dir / "songid.json").write_text(json.dumps([{"t": 0, "artist": "A", "title": "One"}]))
    (job.dir / "key.json").write_text(json.dumps([{"t": 0, "key": "C", "camelot": "8B", "r": 0.9}]))
    return job


def test_the_screen_data_is_built_inside_the_sets_own_folder(ready_job):
    from mixclip.screen import build_screen

    out = build_screen(ready_job)
    assert out == ready_job.dir / "screen"
    moments = json.loads((out / "moments.json").read_text())["moments"]
    assert [m["frame"] for m in moments] == ["set/frames/01.jpg", "set/frames/02.jpg"]
    assert all((out / "frames" / f"{i:02d}.jpg").is_file() for i in (1, 2))
    assert json.loads((out / "bars.json").read_text())["starts"] == [0.0, 2.0, 4.0]
    peaks = json.loads((out / "peaks.json").read_text())
    assert peaks["duration"] == pytest.approx(6, abs=0.05) and len(peaks["low"]) == 24
    songs = json.loads((out / "songs.json").read_text())["songs"]
    assert songs[0]["title"] == "One" and songs[0]["key"] == "C"


def test_a_set_without_song_names_still_gets_its_screen(ready_job):
    from mixclip.screen import build_screen

    (ready_job.dir / "songid.json").unlink()
    (ready_job.dir / "key.json").unlink()
    out = build_screen(ready_job)
    assert json.loads((out / "songs.json").read_text())["songs"] == []
    assert (out / "moments.json").is_file()


def test_old_cover_frames_from_an_earlier_build_are_cleared(ready_job):
    from mixclip.screen import build_screen

    (ready_job.dir / "screen" / "frames").mkdir(parents=True)
    (ready_job.dir / "screen" / "frames" / "07.jpg").write_bytes(b"old")
    build_screen(ready_job)
    assert sorted(p.name for p in (ready_job.dir / "screen" / "frames").iterdir()) == ["01.jpg", "02.jpg"]
