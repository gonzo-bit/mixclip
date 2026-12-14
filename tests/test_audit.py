"""Found in the 2026-12-14 audit, before the installer: each test failed first."""
import json
import threading
import time

import pytest

from mixclip.api import ReviewApi
from mixclip.captions import ass_document
from mixclip.serve import make_server
from mixclip.voice import audio_graph, duck_span
from test_api import call, clip, job, run_export, scan_api  # noqa: F401 - the job fixture
from test_captions import CAPS
from test_serve import _BusyApi, _serving, get


# ---- saving decisions ----

def test_a_window_that_never_saw_a_saved_list_cannot_wipe_the_one_another_window_made(job, tmp_path):
    # two windows opened on a set with no decisions yet: both know of no save (base: null)
    api = ReviewApi(job, tmp_path / "s.json")
    assert call(api, "PUT", "/api/review", {"v": 2, "saved": 100, "base": None, "m": {"a": {"state": "kept"}}})[0] == 200
    status, obj = call(api, "PUT", "/api/review", {"v": 2, "saved": 200, "base": None, "m": {"b": {"state": "kept"}}})
    assert status == 409 and obj.get("stale") is True
    assert set(json.loads(job.review_json.read_text())["m"]) == {"a"}


def test_clearing_voices_captions_and_lengths_keeps_a_backup_too(job, tmp_path):
    # nothing kept or skipped yet, but hours of words and voices on the clips
    api = ReviewApi(job, tmp_path / "s.json")
    call(api, "PUT", "/api/review", {"v": 2, "saved": 1, "m": {"drop@24.00": {"state": "new", "caps": {"lines": ["my words"]}}}})
    call(api, "PUT", "/api/review", {"v": 2, "saved": 2, "m": {}})
    backups = list(job.dir.glob("review.backup-*.json"))
    assert len(backups) == 1 and "my words" in backups[0].read_text()


def test_two_clears_in_the_same_second_keep_both_backups(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    for n in (1, 3):
        call(api, "PUT", "/api/review", {"v": 2, "saved": n, "m": {"drop@24.00": {"state": "kept", "who": f"list {n}"}}})
        call(api, "PUT", "/api/review", {"v": 2, "saved": n + 1, "m": {}})
    texts = [p.read_text() for p in job.dir.glob("review.backup-*.json")]
    assert len(texts) == 2 and any("list 1" in t for t in texts) and any("list 3" in t for t in texts)


# ---- what the export accepts ----

def test_one_very_long_clip_does_not_stop_the_whole_export(job, tmp_path):
    # a blend Shazam lost track of can be longer than 15 minutes
    status, got = run_export(ReviewApi(job, tmp_path / "s.json"), {"clips": [clip(start=10.0, end=1210.0, bars=600), clip()]})
    assert status == 202 and len(got["specs"]) == 2


def test_a_caption_line_that_starts_before_the_clip_is_shown_from_its_start(job, tmp_path):
    caps = {"lines": [{"text": "early words", "s": -0.4, "e": 1.2, "words": []}, {"text": "all gone", "s": -3, "e": -1, "words": []}]}
    _, got = run_export(ReviewApi(job, tmp_path / "s.json"), {"clips": [clip(caps=caps)]})
    assert [(l["text"], l["s"], l["e"]) for l in got["specs"][0].caps["lines"]] == [("early words", 0.0, 1.2)]


def test_the_music_comes_back_where_the_preview_showed_it(job, tmp_path):
    # the screen knows the real bar lines, which drift from the clip's average tempo
    assert duck_span(0.0, 3.0, 120.0, 8.0, back=4.6) == pytest.approx((0.0, 4.6))
    assert duck_span(0.0, 3.0, 120.0, 8.0, back=99) == pytest.approx((0.0, 8.0))     # never past the clip's end
    assert duck_span(0.0, 3.0, 120.0, 8.0, back=1.0) == pytest.approx((0.0, 4.0))    # before the voice is over: not believed
    assert "4.720-t" in audio_graph("[0:a]", "[1:a]", 0.0, 3.0, 120.0, 8.0, back=4.6)
    (job.dir / "voice").mkdir()
    (job.dir / "voice" / "voice-1.wav").write_bytes(b"x")
    v = {"file": "voice/voice-1.wav", "at": 1.0, "len": 2.0}
    _, got = run_export(ReviewApi(job, tmp_path / "s.json"), {"clips": [clip(voice={**v, "back": 4.6}), clip(voice={**v, "back": "x"})]})
    assert got["specs"][0].voice["back"] == 4.6 and "back" not in got["specs"][1].voice


def times(doc):
    return [(*e.split(",")[1:3], e.split("}")[-1]) for e in doc.splitlines() if e.startswith("Dialogue: 1,")]


def test_a_new_caption_line_takes_over_from_the_one_before_it():
    lines = [{"text": "second", "s": 2.0, "e": 4.0}, {"text": "first", "s": 1.0, "e": 3.0}]
    doc = ass_document({**CAPS, "lines": lines})
    assert times(doc) == [("0:00:01.00", "0:00:02.00", "first"), ("0:00:02.00", "0:00:04.00", "second")]


def test_word_by_word_stops_when_its_line_does():
    line = {"text": "one two three", "s": 1.0, "e": 2.0,
            "words": [{"w": "one", "s": 1.0, "e": 1.5}, {"w": "two", "s": 1.5, "e": 2.4}, {"w": "three", "s": 2.4, "e": 3.0}]}
    doc = ass_document({**CAPS, "lines": [line], "style": {**CAPS["style"], "mode": "word"}})
    assert [t[:2] for t in times(doc)] == [("0:00:01.00", "0:00:01.50"), ("0:00:01.50", "0:00:02.00")]


# ---- the people scan ----

def test_a_people_scan_that_failed_while_getting_ready_says_so(job, tmp_path):
    api, _ = scan_api(job, tmp_path)
    api.prep.update(job=str(job.dir), running=False)
    api.prep["steps"] = {"people": {"state": "failed", "error": "no graphics driver"}}
    p = call(api, "GET", "/api/people")[1]
    assert p["state"] == "failed" and p["error"] == "no graphics driver"


# ---- the laptop asleep ----

def test_the_laptop_sleeping_does_not_close_the_engine_under_an_open_window(tmp_path, monkeypatch):
    from mixclip import serve
    skip = [0.0]
    real = time.monotonic
    monkeypatch.setattr(serve.time, "monotonic", lambda: real() + skip[0])
    srv = make_server(tmp_path, {}, port=0, api=_BusyApi())
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    serve.quit_when_idle(srv, idle=600, every=0.05, grace=0.2)
    get(f"http://127.0.0.1:{srv.server_address[1]}/api/ping?w=a")
    time.sleep(0.2)
    skip[0] = 8 * 3600                               # the lid was shut all night: the clock ran, the window couldn't
    try:
        assert _serving(srv, t, 1.0), "its window is still open and pings again in a moment"
    finally:
        srv.shutdown(); srv.server_close()
