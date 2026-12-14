"""python -m mixclip add <video>: getting a set ready from the terminal."""
import json
import subprocess

import pytest

from mixclip.__main__ import add


@pytest.fixture(scope="module")
def tiny_video(tmp_path_factory):
    src = tmp_path_factory.mktemp("v") / "Night One.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src)], check=True)
    return src


def fake_preparer(job, settings, on_event, should_cancel):
    on_event({"kind": "step", "name": "review", "label": "Making the review copy", "state": "running", "fraction": 0.5, "error": ""})
    on_event({"kind": "step", "name": "review", "label": "Making the review copy", "state": "done", "fraction": 1.0, "error": ""})
    on_event({"kind": "done", "ok": True, "cancelled": False, "error": "", "warnings": ["Naming the songs: offline"]})
    return {"ok": True}


def test_adding_a_set_gets_it_ready_and_remembers_it(tiny_video, tmp_path, capsys):
    sets = tmp_path / "sets.json"
    code = add(tiny_video, sets, tmp_path / "settings.json", preparer=fake_preparer, space=lambda f: 500e9)
    out = capsys.readouterr().out
    assert code == 0 and "Making the review copy" in out and "50%" in out and "offline" in out
    saved = json.loads(sets.read_text())
    assert saved["sets"][0]["name"] == "Night One" and saved["last"].endswith("Night One.mixclip")


def test_a_video_that_cant_be_used_is_refused_with_the_reason(tmp_path, capsys):
    sets = tmp_path / "sets.json"
    code = add(tmp_path / "missing.mp4", sets, tmp_path / "settings.json", preparer=fake_preparer, space=lambda f: 500e9)
    assert code == 1 and "can't find" in capsys.readouterr().out and not sets.exists()
