"""Automatic clip names: the mix's name, the clip's number, what it is. A Settings switch, on by default."""
import subprocess

import pytest

from mixclip.api import normalize_settings
from mixclip.brand import BrandSpec
from mixclip.export import ClipSpec, ExportSettings, clip_filename, export_clips


def spec(**kw):
    base = dict(start=0.5, end=2.5, crop_x=0.5, bpm=120.0, type="drop", set_time=1.5, bars=1)
    base.update(kw)
    return ClipSpec(**base)


@pytest.mark.parametrize("kind,word", [("drop", "Drop"), ("rewind", "Stop"), ("blend", "Blend"), ("crowd", "Crowd")])
def test_a_clip_is_named_after_its_mix_its_number_and_what_it_is(kind, word):
    assert clip_filename(3, spec(type=kind), "NOVA at THE ROOM") == f"NOVA at THE ROOM - Clip 03 - {word}.mp4"


def test_without_a_mix_name_the_plain_names_stay():
    assert clip_filename(3, spec(type="rewind", set_time=3744.4)) == "clip_03_stop_62-24.mp4"


def test_a_mix_name_windows_would_refuse_still_makes_a_good_file_name():
    assert clip_filename(1, spec(), 'A/B: "live" <1>|?*\x07 . ') == "A B live 1 - Clip 01 - Drop.mp4"
    assert clip_filename(1, spec(), "???") == "clip_01_drop_0-01.mp4"        # nothing left of it: the plain name
    long = clip_filename(1, spec(), "x" * 300)
    assert len(long) <= 100 and long.endswith(" - Clip 01 - Drop.mp4")


def test_the_switch_is_on_unless_it_was_turned_off():
    assert normalize_settings({})["export"]["auto_name"] is True
    assert normalize_settings({"export": {"auto_name": False}})["export"]["auto_name"] is False
    assert normalize_settings({"export": {"auto_name": "no"}})["export"]["auto_name"] is True


def test_raw_copies_are_off_unless_asked_for():
    assert normalize_settings({})["export"]["raw_copy"] is False
    assert normalize_settings({"export": {"raw_copy": True}})["export"]["raw_copy"] is True


@pytest.mark.parametrize("on,first", [(True, "Night 100% Ý - Clip 01 - Drop"), (False, "clip_01_drop_0-01")])
def test_the_exported_files_carry_the_names(tmp_path, on, first):
    src = tmp_path / "Night 100% Ý.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
                    "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=3", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", str(src)], check=True)
    res = export_clips(src, [spec()], ExportSettings(encoder="cpu", auto_name=on, raw_copy=True), tmp_path / "out",
                       brand=BrandSpec(who="NOVA"))
    assert res.error == "" and all(not c.problems for c in res.clips), res
    names = sorted(p.name for p in res.folder.glob("*.mp4"))
    assert names == sorted([f"{first}.mp4", f"{first}{' - Raw' if on else '_raw'}.mp4"])
