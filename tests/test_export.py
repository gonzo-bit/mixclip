import json
import subprocess
from pathlib import Path

import pytest

from mixclip.export import (
    ClipSpec,
    ExportSettings,
    audio_filter,
    clip_filename,
    crop_window,
    export_clips,
    measure_loudness,
    next_number,
    video_filter,
)


def spec(**kw):
    base = dict(start=1.0, end=4.0, crop_x=0.5, bpm=120.0, type="drop", set_time=2.0, bars=2)
    base.update(kw)
    return ClipSpec(**base)


# ---- the pieces ----

def test_the_9_16_window_of_a_4k_frame_is_full_height_and_even():
    x, w, h = crop_window(3840, 2160, 0.0)
    assert (x, h) == (0, 2160) and w % 2 == 0 and abs(w / h - 9 / 16) < 0.002


def test_the_crop_position_slides_the_window_left_to_right_as_the_screen_does():
    _, w, _ = crop_window(3840, 2160, 0.0)
    assert crop_window(3840, 2160, 1.0)[0] == 3840 - w
    x, _, _ = crop_window(3840, 2160, 0.5)
    assert abs(x - (3840 - w) / 2) <= 2 and x % 2 == 0


def test_the_video_is_cropped_then_scaled_to_the_export_size():
    vf = video_filter(spec(crop_x=0.0), 3840, 2160, ExportSettings())
    assert vf.startswith("trim=start=0.500,setpts=PTS-STARTPTS,crop=1216:2160:0:0,") and "scale=1080:1920" in vf and "lanczos" in vf


def test_the_fade_lasts_one_beat_at_the_clip_tempo():
    af = audio_filter(spec(bpm=120.0), ExportSettings(loudness=False))
    assert "afade=t=in:st=0:d=0.500" in af and "afade=t=out:st=2.500:d=0.500" in af


def test_fades_can_be_switched_off_for_one_clip():
    assert "afade" not in audio_filter(spec(fade=False), ExportSettings(loudness=False))


def test_loudness_uses_the_measured_values_from_the_first_pass():
    measured = {"input_i": "-20.1", "input_tp": "-6.0", "input_lra": "3.2", "input_thresh": "-30.4", "target_offset": "0.1"}
    af = audio_filter(spec(), ExportSettings(lufs=-14.0, true_peak=-1.5), measured)
    assert "loudnorm=I=-14.0:TP=-1.5" in af and "measured_I=-20.1" in af and "linear=true" in af
    assert af.index("loudnorm") < af.index("afade")  # fades come last, so they stay a clean beat long


def test_clip_files_are_numbered_and_say_what_and_where():
    assert clip_filename(3, spec(type="rewind", set_time=3744.4)) == "clip_03_stop_62-24.mp4"


def test_settings_ignore_unknown_keys_and_keep_values_in_range():
    s = ExportSettings.from_dict({"lufs": -40, "fade_beats": 9, "quality": "nonsense", "width": 720, "junk": 1})
    assert s.lufs == -24.0 and s.fade_beats == 4.0 and s.quality == "high" and (s.width, s.height) == (720, 1280)


# ---- a real export of a tiny video ----

@pytest.fixture(scope="module")
def tiny_set(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("src") / "tiny set.mp4"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y",
         "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30000/1001:duration=6",
         "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=6",
         "-ac", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)],
        check=True,
    )
    return out


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,duration,r_frame_rate,start_time",
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return {s["codec_type"]: s for s in json.loads(r.stdout)["streams"]}


def test_exports_a_vertical_clip_on_its_bars(tiny_set, tmp_path):
    settings = ExportSettings(width=216, height=384, encoder="cpu")
    events = []
    result = export_clips(tiny_set, [spec(start=1.0, end=4.0, crop_x=0.25)], settings, tmp_path, on_event=events.append)
    assert result.ok and len(result.clips) == 1
    clip = result.clips[0]
    assert clip.path.parent == result.folder and clip.path.name == "tiny set - Clip 01 - Drop.mp4" and not clip.problems
    s = probe(clip.path)
    assert (s["video"]["width"], s["video"]["height"]) == (216, 384)
    assert s["video"]["r_frame_rate"] == "30000/1001"  # the source's frame rate, kept
    assert abs(float(s["video"]["duration"]) - 3.0) <= 1 / 29.97 + 1e-3
    assert abs(float(s["audio"]["duration"]) - float(s["video"]["duration"])) < 0.05
    assert any(e["kind"] == "done" for e in events)


@pytest.mark.parametrize("auto", [True, False])
def test_exports_share_one_folder_with_only_clips_and_the_numbers_carry_on(tiny_set, tmp_path, auto):
    """One folder, no CSV; a repeat export takes the next numbers, so nothing is overwritten."""
    settings = ExportSettings(width=216, height=384, encoder="cpu", loudness=False, auto_name=auto)
    a = export_clips(tiny_set, [spec(), spec(start=2.0, end=4.0)], settings, tmp_path / "out")
    first = a.clips[0].path.read_bytes()
    b = export_clips(tiny_set, [spec()], settings, tmp_path / "out")
    assert a.ok and b.ok and a.folder == b.folder == tmp_path / "out"
    names = [c.path.name for c in a.clips + b.clips]
    numbers = [n.split(" - Clip ")[1][:2] if auto else n.split("_")[1] for n in names]
    assert numbers == ["01", "02", "03"] and a.clips[0].path.read_bytes() == first
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == sorted(names)


def test_the_next_number_follows_this_mixs_highest_whatever_else_is_there(tmp_path):
    assert next_number(tmp_path / "not there yet", "Night") == 1
    for name in ("Night - Clip 02 - Drop.mp4", "night - clip 07 - Blend - Raw.mp4", "Night 2 - Clip 30 - Drop.mp4",
                 "clip_12_drop_1-40_raw.mp4", "my own edit.mp4", "Night - Clip 99 - notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert next_number(tmp_path, "Night") == 8          # Windows ignores upper and lower case, so this does too
    assert next_number(tmp_path, "Night 2") == 31
    assert next_number(tmp_path, "") == 13
    assert next_number(tmp_path, "New [mix] (1)") == 1


def test_loudness_is_brought_to_the_target(tiny_set, tmp_path):
    settings = ExportSettings(width=216, height=384, encoder="cpu", lufs=-14.0, fade_beats=0)
    clip = export_clips(tiny_set, [spec(start=0.5, end=5.5)], settings, tmp_path).clips[0]
    r = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(clip.path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    integrated = float(r.stderr.rsplit("I:", 1)[1].split("LUFS")[0])
    assert abs(integrated - (-14.0)) < 1.5


def test_a_clip_past_the_end_of_the_source_is_flagged_not_kept_silently(tiny_set, tmp_path):
    settings = ExportSettings(width=216, height=384, encoder="cpu", loudness=False)
    result = export_clips(tiny_set, [spec(start=3.0, end=9.0)], settings, tmp_path)
    assert not result.ok and result.clips[0].problems


def test_cancel_stops_before_the_next_clip(tiny_set, tmp_path):
    settings = ExportSettings(width=216, height=384, encoder="cpu", loudness=False)
    state = {"n": 0}

    def cancel():
        state["n"] += 1
        return state["n"] > 1  # let the first clip start, then ask to stop

    result = export_clips(tiny_set, [spec(), spec(set_time=3.0)], settings, tmp_path, should_cancel=cancel)
    assert result.cancelled and len(result.clips) <= 1


def _has_nvenc() -> bool:
    try:
        r = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True)
        return "h264_nvenc" in r.stdout
    except OSError:
        return False


@pytest.mark.skipif(not _has_nvenc(), reason="no NVIDIA encoder on this machine")
def test_the_graphics_card_encoder_makes_a_clip_that_passes_the_checks(tiny_set, tmp_path):
    settings = ExportSettings(width=720, height=1280, encoder="gpu")
    result = export_clips(tiny_set, [spec()], settings, tmp_path)
    assert result.encoder == "h264_nvenc" and result.ok, result.clips[0].problems


def test_picture_and_sound_both_start_at_zero_and_end_on_time_when_the_cut_falls_between_frames(tiny_set, tmp_path):
    # 1.01 s is between two frames of a 29.97 fps source; loudness and fades must not make the sound run long
    settings = ExportSettings(width=216, height=384, encoder="cpu")
    clip = export_clips(tiny_set, [spec(start=1.01, end=4.43)], settings, tmp_path).clips[0]
    s = probe(clip.path)
    assert float(s["video"]["start_time"]) == 0 and float(s["audio"]["start_time"]) == 0
    assert abs(float(s["audio"]["duration"]) - 3.42) <= 1 / 29.97
    assert not clip.problems


# ---- moving frame (pan keyframes, from Follow the DJ or placed by hand) ----

def test_a_still_clip_keeps_a_fixed_crop():
    vf = video_filter(spec(pan=[[2.0, 0.3]]), 3840, 2160, ExportSettings())
    x, _, _ = crop_window(3840, 2160, 0.3)
    assert f"crop=1216:2160:{x}:0," in vf


def test_a_moving_clip_crops_with_a_position_that_changes_over_time():
    vf = video_filter(spec(start=1.0, end=4.0, pan=[[1.5, 0.0], [3.5, 1.0]]), 3840, 2160, ExportSettings())
    assert "crop=w=1216:h=2160:x='(iw-ow)*(" in vf and "lt(t," in vf


@pytest.fixture(scope="module")
def half_black_half_white(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("src") / "halves.mp4"
    graph = ("color=c=black:s=320x360:r=30:d=4[a];color=c=white:s=320x360:r=30:d=4[b];[a][b]hstack[out0];"
             "anullsrc=r=48000:cl=stereo,atrim=0:4[out1]")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", graph,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def brightness(path, at):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return sum(raw) / len(raw)


def test_the_exported_frame_really_travels_from_left_to_right(half_black_half_white, tmp_path):
    settings = ExportSettings(width=216, height=384, encoder="cpu", loudness=False)
    clip = export_clips(half_black_half_white, [spec(start=0.5, end=3.5, pan=[[1.0, 0.0], [3.0, 1.0]])],
                        settings, tmp_path).clips[0]
    assert not clip.problems
    first, middle, last = brightness(clip.path, 0.1), brightness(clip.path, 1.5), brightness(clip.path, 2.9)
    assert first < 40 and last > 210 and first < middle < last


def test_a_clip_whose_peaks_need_taming_keeps_its_last_moment_of_sound(tmp_path):
    # quiet music with sharp peaks: FFmpeg's loudness step then works in blocks and used to drop the last one
    src = tmp_path / "peaky.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x180:r=30:d=8", "-f", "lavfi", "-i",
                    "aevalsrc='0.03*sin(2*PI*220*t)+0.95*lt(mod(t,0.5),0.002)':s=48000:d=8", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", "-b:a", "192k", str(src)], check=True)
    clip = spec(start=1.0, end=1.0 + 5.31, bpm=0, fade=False, loud=True)
    for measured in (None, measure_loudness(src, clip, ExportSettings())):
        wav = tmp_path / "a.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0.5", "-t", "5.81", "-i", str(src), "-vn", "-af",
                        audio_filter(clip, ExportSettings(), measured), "-t", "5.31", str(wav)], check=True)
        assert abs(float(probe(wav)["audio"]["duration"]) - 5.31) < 0.002


def test_sound_that_starts_late_in_the_file_stays_in_step_with_the_picture(tmp_path):
    # the sound begins 0.12 s after the picture, with a click 3.00 s into the video: the export used to slide it up
    src = tmp_path / "late.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=gray:s=320x180:r=30:d=7", "-itsoffset", "0.12", "-f", "lavfi",
                    "-i", "aevalsrc='0.8*between(t,2.88,2.884)':s=48000:d=6.8", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
                    str(src)], check=True)
    for start in (0.0, 1.0):
        clip = spec(start=start, end=start + 5, fade=False, loud=False)
        res = export_clips(src, [clip], ExportSettings(encoder="cpu", width=216, height=384), tmp_path / f"o{start}")
        assert res.clips[0].problems == []
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(res.clips[0].path), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
                             capture_output=True, check=True).stdout
        x = [abs(int.from_bytes(raw[i:i + 2], "little", signed=True)) for i in range(0, len(raw) - 1, 2)]
        assert abs(x.index(max(x)) / 48000 - (3.0 - start)) < 0.012


def test_every_cut_reads_a_little_before_itself():
    # right after a jump the first bit of sound in some files can't be decoded: that bit is never part of the clip
    assert "atrim=start=0.500" in audio_filter(spec(start=9.0, end=12.0), ExportSettings())
    assert "trim=start=0.500" in video_filter(spec(start=9.0, end=12.0), 320, 180, ExportSettings())
    assert "atrim=start=0.200" in audio_filter(spec(start=0.2, end=3.0), ExportSettings())
