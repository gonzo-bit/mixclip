import json

from mixclip.analyse import analyse, fmt_time
from mixclip.job import Job
from synth import make_track, pattern, write


def _job_with_audio(tmp_path, bpm, bass):
    src = tmp_path / "set.mp4"
    src.write_bytes(b"video")
    job = Job.for_source(src).ensure()
    audio, beats, downbeats = make_track(bpm, bass)
    write(job.audio_wav, audio)
    return job, (lambda wav: (beats, downbeats))


def test_times_read_as_minutes_and_seconds():
    assert fmt_time(5.4) == "0:05"
    assert fmt_time(768.9) == "12:48"
    assert fmt_time(3725.0) == "1:02:05"


def test_writes_analysis_and_a_readable_moment_list(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    result = analyse(job, beat_fn=beat_fn)

    saved = json.loads(job.analysis_json.read_text())
    assert saved["moments"] == result["moments"]
    assert [m["bar"] for m in saved["moments"]] == [32]
    assert saved["moments"][0]["type"] == "drop"
    assert len(saved["bars"]) == 56

    lines = (job.dir / "moments.txt").read_text().splitlines()
    drop_time = fmt_time(32 * 4 * 60 / 140)
    assert any(line.startswith(drop_time) and "bar 33" in line and "drop" in line and "140 BPM" in line for line in lines)


def test_beat_tracking_is_not_redone_when_its_result_is_saved(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    calls = []

    def counting(wav):
        calls.append(wav)
        return beat_fn(wav)

    analyse(job, beat_fn=counting)
    analyse(job, beat_fn=counting)
    assert len(calls) == 1


def test_a_mid_set_stop_becomes_a_rewind_moment(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((48, True)))
    import soundfile as sf
    audio, sr = sf.read(job.audio_wav)
    t = 24 * (240 / 140) + 0.5
    audio[int(t * sr) : int((t + 1.0) * sr)] = 0.0
    sf.write(job.audio_wav, audio, sr)
    moments = analyse(job, beat_fn=beat_fn)["moments"]
    assert [(m["type"], m["bar"]) for m in moments] == [("rewind", 24)]


def test_shazam_answers_in_the_job_add_blends_in_time_order(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    snips = [{"t": 0.0, "artist": "A", "title": "One"}, {"t": 30.0, "artist": "A", "title": "One"},
             {"t": 60.0, "artist": "B", "title": "Two"}, {"t": 90.0, "artist": "B", "title": "Two"}]
    (job.dir / "songid.json").write_text(json.dumps(snips))
    moments = analyse(job, beat_fn=beat_fn)["moments"]
    assert [m["type"] for m in moments] == ["blend", "drop"]
    assert moments[0]["from_song"] == "A - One"
    assert "blend" in (job.dir / "moments.txt").read_text()


def test_a_stop_where_the_song_changes_is_one_moment_a_cut(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((48, True)))
    import soundfile as sf
    audio, sr = sf.read(job.audio_wav)
    t = 24 * (240 / 140) + 0.5  # 41.6 s, inside the A -> B window (30 s to 72 s)
    audio[int(t * sr) : int((t + 1.0) * sr)] = 0.0
    sf.write(job.audio_wav, audio, sr)
    snips = [{"t": 0.0, "artist": "A", "title": "One"}, {"t": 30.0, "artist": "A", "title": "One"},
             {"t": 60.0, "artist": "B", "title": "Two"}, {"t": 90.0, "artist": "B", "title": "Two"}]
    (job.dir / "songid.json").write_text(json.dumps(snips))
    moments = analyse(job, beat_fn=beat_fn)["moments"]
    assert [m["type"] for m in moments] == ["rewind"]
    assert (moments[0]["from_song"], moments[0]["to_song"]) == ("A - One", "B - Two")


def test_every_bar_is_four_beats_even_when_the_tracker_marks_stray_bar_starts(tmp_path):
    import numpy as np

    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    beats, downbeats = beat_fn(None)
    stray = np.sort(np.concatenate([downbeats, beats[[4 * k + 2 for k in (3, 9, 10, 30)]]]))
    bars = analyse(job, beat_fn=lambda wav: (beats, stray))["bars"]
    lengths = [b["end"] - b["start"] for b in bars]
    assert max(lengths) - min(lengths) < 0.05  # 4 beats at 140 BPM, every one


def test_with_a_people_scan_hands_up_away_from_the_drop_become_a_crowd_moment_and_every_moment_gets_a_crowd_level(tmp_path):
    job, beat_fn = _job_with_audio(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    bar = 240 / 140
    drop_t, crowd_t = 32 * bar, 10 * bar   # hands up by the drop, and again early on, far from it

    def hands(t):
        return 3 if abs(t - crowd_t) < 4 or abs(t - drop_t - 3) < 4 else 0
    samples = [{"t": i / 4, "p": [[0.4, 0.5, 0.45, 0.7, 0.7, 0.42, 1]] * hands(i / 4), "m": 0.0} for i in range(int(56 * bar * 4))]
    (job.dir / "people.json").write_text(json.dumps({"version": 1, "fps": 4, "samples": samples}))

    moments = analyse(job, beat_fn=beat_fn)["moments"]
    assert [m["type"] for m in moments] == ["crowd", "drop"]
    crowd, drop = moments
    assert crowd["visual_only"] is True and abs(crowd["time"] - crowd_t) < 4
    assert drop["crowd"] >= 2.5 and crowd["crowd"] >= 2.5


def test_where_the_sound_moves_to_another_track_a_heard_blend_is_added(tmp_path):
    import numpy as np
    from test_changes import _track
    src = tmp_path / "set.mp4"
    src.write_bytes(b"video")
    job = Job.for_source(src).ensure()
    sr, rng = 22050, np.random.default_rng(7)
    audio = np.concatenate([_track(96, sr, (220.0, 261.63, 329.63), 55.0, False, rng),
                            _track(96, sr, (277.18, 349.23, 415.30), 82.0, True, rng)]) * 0.5
    write(job.audio_wav, audio.astype(np.float32), sr)
    beats, downbeats = np.arange(0, 192, 0.5), np.arange(0, 192, 2.0)
    moments = analyse(job, beat_fn=lambda wav: (beats, downbeats))["moments"]
    heard = [m for m in moments if m["type"] == "blend" and m["source"] == "sound"]
    assert any(abs(m["bar"] - 48) <= 2 for m in heard), moments
