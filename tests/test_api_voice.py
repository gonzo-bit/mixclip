import base64
import subprocess

import pytest

from mixclip.api import ReviewApi
from mixclip.captions import model_ready
from test_api import call, clip, job, run_export  # noqa: F401 - the job fixture


def m4a(tmp_path, seconds=2.0):
    p = tmp_path / "phone.m4a"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=500:duration={seconds}", "-c:a", "aac", str(p)], check=True)
    return base64.b64encode(p.read_bytes()).decode()


def test_a_recording_is_kept_in_the_sets_folder_as_a_wav(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    status, got = call(api, "POST", "/api/voice", {"data": m4a(tmp_path), "name": "phone.m4a"})
    assert status == 200, got
    assert got["file"].startswith("voice/") and got["file"].endswith(".wav")
    assert (job.dir / got["file"]).is_file() and abs(got["len"] - 2.0) < 0.1
    assert [p.suffix for p in (job.dir / "voice").iterdir()] == [".wav"]       # the upload itself is not kept
    assert api.set_file(got["file"]) == job.dir / got["file"]                   # the screen can play it back


def test_two_recordings_never_overwrite_each_other(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    a = call(api, "POST", "/api/voice", {"data": m4a(tmp_path), "name": "a.m4a"})[1]["file"]
    b = call(api, "POST", "/api/voice", {"data": m4a(tmp_path), "name": "a.m4a"})[1]["file"]
    assert a != b


@pytest.mark.parametrize("body", [{}, {"data": "!!!"}, {"data": base64.b64encode(b"not audio").decode()}])
def test_something_that_is_not_a_recording_is_refused(job, tmp_path, body):
    status, got = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/voice", body)
    assert status == 400 and got["error"]


def test_only_voice_wavs_are_served_from_the_voice_folder(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    (job.dir / "voice").mkdir()
    (job.dir / "review.json").write_text("{}")
    assert api.set_file("voice/../review.json") is None
    assert api.set_file("voice/missing.wav") is None


def test_the_fonts_are_listed_for_the_screen(job, tmp_path):
    status, got = call(ReviewApi(job, tmp_path / "s.json"), "GET", "/api/fonts")
    assert status == 200 and got["fonts"][0]["key"] == "russo" and got["fonts"][0]["lh"] > 0.9


@pytest.mark.skipif(not model_ready(), reason="the speech model is not on this machine")
def test_a_recording_becomes_timed_words_and_lines(job, tmp_path, own_data_folder, speech):
    own_data_folder.mkdir(parents=True)
    (own_data_folder / "spellings.txt").write_text("mix club = .mixclub")
    api = ReviewApi(job, tmp_path / "s.json")
    f = call(api, "POST", "/api/voice", {"data": base64.b64encode(speech.read_bytes()).decode(), "name": "s.wav"})[1]["file"]
    status, got = call(api, "POST", "/api/transcribe", {"file": f})
    assert status == 200, got
    assert ".mixclub" in " ".join(w["w"] for w in got["words"])
    assert len(got["lines"]) >= 2 and got["lines"][0]["s"] < 0.5


def test_transcribing_needs_a_voice_file_of_this_set(job, tmp_path):
    status, _ = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/transcribe", {"file": "../review.json"})
    assert status == 400


def test_a_clip_carries_its_voice_and_captions_to_the_export(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    f = call(api, "POST", "/api/voice", {"data": m4a(tmp_path), "name": "a.m4a"})[1]["file"]
    caps = {"lines": [{"text": "Watch this drop", "s": 0.5, "e": 2.0, "words": []}],
            "style": {"font": "anton", "mode": "word"}, "place": [0.5, 0.3]}
    _, got = run_export(api, {"clips": [clip(voice={"file": f, "at": 1.5, "len": 2.0}, caps=caps), clip()]})
    a, b = got["specs"]
    assert a.voice == {"file": str(job.dir / f), "at": 1.5, "len": 2.0}
    assert a.caps["lines"][0]["text"] == "Watch this drop" and a.caps["style"]["font"] == "anton"
    assert b.voice is None and b.caps is None


@pytest.mark.parametrize("voice", [{"file": "voice/missing.wav", "at": 0, "len": 2}, {"file": "../set.mp4", "at": 0, "len": 2},
                                   {"file": "voice/x.wav", "at": -1, "len": 2}])
def test_a_bad_voice_is_dropped_not_exported(job, tmp_path, voice):
    _, got = run_export(ReviewApi(job, tmp_path / "s.json"), {"clips": [clip(voice=voice)]})
    assert got["specs"][0].voice is None


def test_captions_are_trimmed_to_sane_sizes(job, tmp_path):
    caps = {"lines": [{"text": "x" * 500, "s": 0, "e": 1}] + [{"text": "a", "s": i, "e": i + 1} for i in range(400)],
            "style": "nonsense", "place": "here"}
    _, got = run_export(ReviewApi(job, tmp_path / "s.json"), {"clips": [clip(caps=caps)]})
    c = got["specs"][0].caps
    assert len(c["lines"]) == 200 and len(c["lines"][0]["text"]) == 200 and c["style"] == {} and c["place"] is None


def test_a_recording_from_a_page_showing_another_set_is_refused(job, tmp_path):
    status, got = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/voice",
                       {"data": m4a(tmp_path), "job": str(tmp_path / "other.mixclip")})
    assert status == 409 and not (job.dir / "voice").exists()
