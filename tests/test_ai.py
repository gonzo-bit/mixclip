"""What an AI model can do through the connector, and what it can't."""
import io
import json
import shutil
import subprocess
import threading

import pytest

from mixclip.ai import AiClips, AiTools, Refused
from mixclip.api import ReviewApi
from mixclip.export import ExportedClip, ExportResult
from mixclip.follow import pan_at
from mixclip.mcp import TOOLS, Server, serve
from mixclip.sets import SetList

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg isn't installed")


class FakeExport:
    def __init__(self):
        self.calls = []

    def __call__(self, src, specs, settings, out_root, on_event=lambda e: None, **k):
        self.calls.append((src, specs, settings, out_root))
        res = ExportResult(folder=out_root)
        for n, s in enumerate(specs, 1):
            res.clips.append(ExportedClip(n, s, out_root / f"{n}.mp4"))
            on_event({"kind": "checked", "n": n, "name": f"{n}.mp4", "problems": []})
        return res


@pytest.fixture
def tools(tmp_path):
    video = tmp_path / "Night.mp4"
    video.write_bytes(b"x")
    job = SetList(tmp_path / "data" / "sets.json").add(video)
    screen = job.dir / "screen"
    screen.mkdir(parents=True)
    moments = [{"type": "drop", "time": 20.0, "bpm": 120, "score": 0.9, "crowd": 2}, {"type": "rewind", "time": 60.0, "bpm": 120, "score": 0.5}]
    for name, d in {"bars": {"starts": [i * 2.0 for i in range(100)]}, "peaks": {"duration": 200}, "moments": {"moments": moments},
                    "songs": {"songs": [{"start": 0, "end": 30, "artist": "A", "title": "B", "hits": 1}]}}.items():
        (screen / f"{name}.json").write_text(json.dumps(d))
    t = AiTools(tmp_path / "data", exporter=FakeExport())
    t.job = job
    return t


def make(t, **k):
    return t.make_clip("Night", **{"at": 42, "framing": 0.5, "bars_before": 2, "bars_after": 4, **k})["clip"]


def test_it_sees_the_sets_moments_and_what_the_person_decided(tools):
    tools.job.review_json.write_text(json.dumps({"v": 2, "m": {"drop@20.00": {"state": "kept"}}}))
    assert tools.list_sets()["sets"][0] == {"set": "Night", "ready": True, "original_video_found": True, "length": "3:20", "moments": 2, "ai_clips": 0}
    got = tools.list_moments("night")["moments"]
    assert [(m["type"], m["person_decided"]) for m in got] == [("drop", "kept"), ("stop", None)]
    assert got[0]["song_guess"] == "A - B (heard once)"
    assert [m["time"] for m in tools.list_moments("Night", type="stop")["moments"]] == [60.0]
    assert tools.list_moments("Night", end=30)["found"] == 1


def test_a_clip_starts_and_ends_on_bar_lines_and_waits_in_a_file_of_its_own(tools):
    tools.job.review_json.write_text('{"v": 2, "m": {}}')
    before = tools.job.review_json.read_bytes()
    c = make(tools, at=41.2, words="Every b2b  has one", note="why")
    assert (c["id"], c["moment"], c["start"], c["end"], c["words"], c["person_decided"]) == ("ai-1", 42.0, 38.0, 50.0, "Every b2b has one", "not yet")
    assert tools.job.review_json.read_bytes() == before
    saved = AiClips(tools.job).all()[0]
    assert saved["caps"]["lines"][0] == {"text": "Every b2b has one", "s": 0, "e": 12.0, "words": []} and saved["note"] == "why"
    api = ReviewApi(tools.job, tools.data / "settings.json")
    assert api.handle("GET", "/api/ai", b"")[1]["clips"] == [saved]


def test_shots_jump_on_the_cut_and_a_slow_move_eases(tools):
    make(tools, framing=[{"at": 3, "x": 0.9}, {"at": 0, "x": 0.2}, {"at": 6, "x": 0.1, "to": 0.5, "over": 2}])
    pan = AiClips(tools.job).all()[0]["pan"]
    assert [round(pan_at(pan, 38 + t), 2) for t in (0, 2.96, 3, 5.9, 6, 7, 9)] == [0.2, 0.2, 0.9, 0.9, 0.1, 0.3, 0.5]
    assert all(b[0] > a[0] for a, b in zip(pan, pan[1:]))
    assert make(tools, at=80, framing=[{"at": 0, "x": 0.4}, {"at": 2, "x": 0.4}])["framing"] == [{"at": 0.0, "x": 0.4}]


@pytest.mark.parametrize("bad", [
    {"at": -1}, {"at": 5000}, {"at": "2"}, {"at": True}, {"at": float("nan")}, {"bars_before": 90}, {"bars_before": 0, "bars_after": 0}, {"at": 2, "bars_before": 8},
    {"framing": 1.5}, {"framing": "left"}, {"framing": []}, {"framing": [{"x": 0.1}]}, {"framing": [{"at": 0, "x": 0.1}, {"at": 0, "x": 0.2}]},
    {"framing": [{"at": 99, "x": 0.1}]}, {"words": "x" * 161}, {"words": 5}, {"words": "a", "words_style": {"font": "../x"}}, {"words": "a", "words_style": {"backdrop": "glow"}},
])
def test_nonsense_is_refused_in_words_and_leaves_nothing_behind(tools, bad):
    with pytest.raises(Refused):
        make(tools, **bad)
    assert AiClips(tools.job).all() == []


def test_a_bar_takes_one_clip_and_the_persons_own_comes_first(tools):
    tools.job.review_json.write_text(json.dumps({"v": 2, "own": [{"time": 80.0, "bpm": 120}], "m": {}}))
    make(tools)
    with pytest.raises(Refused, match="ai-1"):
        make(tools)
    with pytest.raises(Refused, match="clip of their own"):
        make(tools, at=80)


def test_changing_a_clip_keeps_what_was_not_mentioned(tools):
    make(tools, words="one", note="n", framing=[{"at": 0, "x": 0.2}, {"at": 3, "x": 0.9}], words_style={"size": 80, "color": "#FF0000"})
    a = AiClips(tools.job).all()[0]
    c = tools.change_clip("Night", "ai-1", words="two")["clip"]
    b = AiClips(tools.job).all()[0]
    assert c["words"] == "two" and b["pan"] == a["pan"] and b["rev"] == 2 and b["note"] == "n" and b["caps"]["style"] == a["caps"]["style"]
    tools.change_clip("Night", "ai-1", bars_after=8, framing=0.7)
    d = AiClips(tools.job).all()[0]
    assert d["end"] == 58.0 and d["pan"] is None and d["cropX"] == 0.7 and d["caps"]["lines"][0]["e"] == 20.0 and d["time"] == a["time"]
    with pytest.raises(Refused, match="ai-1"):
        tools.change_clip("Night", "ai-9")


def test_it_is_told_what_the_person_decided_but_cannot_decide(tools):
    make(tools)
    tools.job.review_json.write_text(json.dumps({"v": 2, "own": [{"time": 42.0, "bpm": 120, "ai": "ai-1"}], "m": {"own@42.00": {"state": "kept"}}}))
    assert tools.list_clips("Night")["clips"][0]["person_decided"] == "kept"
    before = tools.job.review_json.read_bytes()
    assert "already kept" in tools.change_clip("Night", "ai-1", words="mine now")["note"]
    tools.job.review_json.write_text(json.dumps({"v": 2, "aiGone": ["ai-1"], "m": {}}))
    assert tools.list_clips("Night")["clips"][0]["person_decided"] == "removed" and before
    names = {t["name"] for t in TOOLS}
    assert not any(w in n for n in names for w in ("keep", "skip", "delete", "remove", "post", "upload", "setting"))


def test_a_clip_can_have_a_look_and_its_words_follow_it(tools):
    assert make(tools, words="hi")["look"] == "full" and AiClips(tools.job).all()[0]["caps"]["place"] == [0.5, 0.6]
    c = tools.change_clip("Night", "ai-1", look="whole", words="two")["clip"]
    saved = AiClips(tools.job).all()[0]
    assert c["look"] == saved["look"] == "whole" and saved["caps"]["place"] is None and saved["rev"] == 2
    tools.change_clip("Night", "ai-1", note="same look")                       # what isn't mentioned stays
    assert AiClips(tools.job).all()[0]["look"] == "whole"
    tools.change_clip("Night", "ai-1", words_style={"y": 0.3})
    assert AiClips(tools.job).all()[0]["caps"]["place"] == [0.5, 0.3]
    tools.change_clip("Night", "ai-1", look="full", words_style={})
    assert AiClips(tools.job).all()[0]["caps"]["place"] == [0.5, 0.6]
    make(tools, at=80, look="wide-black")
    tools.export("Night", ["ai-1", "ai-2"])
    assert [s.look for s in tools.exporter.calls[-1][1]] == ["full", "wide-black"]
    for bad in ("round", 3, ["whole"]):
        with pytest.raises(Refused, match="wide-black"):
            make(tools, at=120, look=bad)


def test_a_clip_saved_before_there_were_looks_is_full_screen(tools):
    make(tools, words="hi")
    d = json.loads(AiClips(tools.job).path.read_text(encoding="utf-8"))
    d["clips"][0].pop("look")
    AiClips(tools.job).path.write_text(json.dumps(d), encoding="utf-8")
    assert tools.list_clips("Night")["clips"][0]["look"] == "full" and tools.export("Night", ["ai-1"])["files"]
    assert tools.exporter.calls[-1][1][0].look == "full" and tools.change_clip("Night", "ai-1", words="yo")["clip"]["look"] == "full"


def test_two_ais_at_once_lose_nothing(tools):
    ts = [threading.Thread(target=make, args=(tools,), kwargs={"at": 20 + 4 * i}) for i in range(12)]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted(c["id"] for c in AiClips(tools.job).all()) == sorted(f"ai-{i}" for i in range(1, 13)) and not (tools.job.dir / "ai.lock").exists()


def test_export_goes_to_a_folder_of_its_own_from_the_original(tools):
    make(tools, words="hi")
    r = tools.export("Night", ["ai-1"])
    src, specs, settings, root = tools.exporter.calls[0]
    assert src == tools.job.source and root == tools.job.out_dir / "AI clips" and specs[0].start == 38.0 and specs[0].caps and settings.width == 1080
    assert not r["running"] and r["files"][0]["id"] == "ai-1"
    for bad in ([], ["ai-2"], "ai-1", ["ai-1"] * 21):
        with pytest.raises(Refused):
            tools.export("Night", bad)


def test_only_sets_on_the_list_and_only_when_ready(tools):
    for name in ("Other", "../Night", str(tools.job.dir), None):
        with pytest.raises(Refused, match="Night"):
            tools.list_moments(name)
    shutil.rmtree(tools.job.dir)
    with pytest.raises(Refused, match="drive"):
        tools.list_moments("Night")
    assert tools.list_sets()["sets"][0]["ready"] is False


# ---- the conversation ----

def talk(tools, *msgs):
    out = io.BytesIO()
    raw = b"\n".join(m if isinstance(m, bytes) else json.dumps({"jsonrpc": "2.0", **m}).encode() for m in msgs) + b"\n"
    serve(tools.data, io.BytesIO(raw), out)
    return [json.loads(x) for x in out.getvalue().splitlines()]


def test_the_handshake_the_tool_list_and_a_call(tools):
    a = talk(tools, {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}, {"method": "notifications/initialized"},
             {"id": 2, "method": "tools/list"}, {"id": "x", "method": "tools/call", "params": {"name": "list_sets", "arguments": {}}}, {"id": 4, "method": "ping"})
    assert [m["id"] for m in a] == [1, 2, "x", 4] and a[0]["result"]["protocolVersion"] == "2025-03-26"
    assert len(a[1]["result"]["tools"]) == 9 and json.loads(a[2]["result"]["content"][0]["text"])["sets"][0]["set"] == "Night"


def test_mistakes_get_an_answer_and_the_connection_stays_up(tools):
    a = talk(tools, b"{broken", b"[]", {"id": 1, "method": "nope"}, {"id": 2, "method": "tools/call", "params": {"name": "format_disk"}},
             {"id": 3, "method": "tools/call", "params": {"name": "look", "arguments": {"set": "Night", "path": "C:/"}}},
             {"id": 4, "method": "tools/call", "params": {"name": "look", "arguments": {"set": "Night", "start": 1, "end": 2}}}, {"id": 5, "method": "ping"})
    assert [m.get("error", {}).get("code") for m in a[:3]] == [-32700, -32600, -32601]
    assert all(m["result"]["isError"] for m in a[3:6]) and "unknown: path; missing: start, end" in a[4]["result"]["content"][0]["text"] and a[6]["result"] == {}


def test_every_tool_has_a_way_to_run_and_a_strict_list_of_what_it_takes(tools):
    import inspect

    s = Server(tools)
    for t in TOOLS:
        takes = set(inspect.signature(s.calls[t["name"]]).parameters) - {"wait"}
        assert takes == set(t["inputSchema"]["properties"]), t["name"]


@needs_ffmpeg
def test_looking_and_previewing_give_a_picture(tools):
    from mixclip.export import export_clips

    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=70:s=960x540:r=30", "-f", "lavfi", "-i", "sine=d=70", "-preset", "ultrafast",
                    str(tools.job.dir / "review.mp4")], check=True)
    tools.exporter = export_clips
    data, jpg = tools.look("Night", 10, 14, 5)
    assert jpg[:2] == b"\xff\xd8" and len(data["frames_at"]) == 5 and data["camera_cuts"] == []
    make(tools, words="Hello there", framing=[{"at": 0, "x": 0.1}, {"at": 4, "x": 0.9}], look="whole")
    data, jpg = tools.preview_clip("Night", "ai-1", 4)
    assert jpg[:2] == b"\xff\xd8" and len(jpg) > 5000
