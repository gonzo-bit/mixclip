import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from mixclip import brand as brand_module
from mixclip.brand import BrandSpec, end_card_start, layout, make_branded, needs_copy
from mixclip.export import ClipSpec, ExportSettings, check_clip, export_clips

DATA = Path(__file__).parent / "data"
WIDE, SQUARE = DATA / "logo.png", DATA / "logo-square.png"   # white stand-ins: 899x643, 400x400


def B(**kw):
    """A set's look with the wide test logo unless told otherwise."""
    return BrandSpec(**{"logo": WIDE, **kw})

W, H = 216, 384   # a small 9:16 clip, a fifth of 1080x1920
SETTINGS = ExportSettings(width=W, height=H, encoder="cpu")


def spec(duration=4.0, bpm=120.0):
    return ClipSpec(start=0.0, end=duration, crop_x=0.5, bpm=bpm, type="drop", set_time=1.0, bars=2)


@pytest.fixture(scope="module")
def grey_clip(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("clip") / "clip_01_drop_0-01.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=0x808080:s={W}x{H}:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def region(path, at, x0, y0, x1, y1):
    """Mean brightness of a box (fractions of the frame) at time `at`."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    rows = [raw[y * W:(y + 1) * W] for y in range(int(y0 * H), int(y1 * H))]
    px = [b for r in rows for b in r[int(x0 * W):int(x1 * W)]]
    return sum(px) / len(px)


LOGO = (0.06, 0.065, 0.33, 0.16)   # where the corner logo sits
WHO = (0.06, 0.19, 0.5, 0.215)     # the who-and-where line under it
CENTRE = (0.3, 0.42, 0.7, 0.58)
BOTTOM = (0.1, 0.85, 0.9, 0.95)


def test_the_end_card_starts_two_bars_before_the_end_on_the_bar():
    assert end_card_start(spec(duration=16.0, bpm=120.0)) == pytest.approx(12.0)
    assert end_card_start(spec(duration=3.0, bpm=120.0)) == pytest.approx(1.5)   # short clip: the second half


def test_the_branded_copy_has_the_logo_top_left_and_the_who_line_under_it(grey_clip, tmp_path):
    out = tmp_path / "branded.mp4"
    code, err = make_branded(grey_clip, out, spec(), B(who="NOVA · THE ROOM · Basement"), SETTINGS, "libx264")
    assert code == 0, err
    assert not check_clip(out, spec(), SETTINGS, 30.0)            # same size and length, sound kept
    assert abs(region(out, 1, *LOGO) - region(grey_clip, 1, *LOGO)) > 15
    assert abs(region(out, 1, *WHO) - region(grey_clip, 1, *WHO)) > 15
    assert abs(region(out, 1, *BOTTOM) - region(grey_clip, 1, *BOTTOM)) < 3   # nothing under Instagram's buttons
    assert abs(region(out, 1, *CENTRE) - region(grey_clip, 1, *CENTRE)) < 3   # the DJ stays clear


def test_without_a_logo_only_the_who_line_goes_on(grey_clip, tmp_path):
    out = tmp_path / "neon.mp4"
    code, err = make_branded(grey_clip, out, spec(), BrandSpec(who="NEON · House Mix", logo=None), SETTINGS, "libx264")
    assert code == 0, err
    top = (0.06, 0.065, 0.5, 0.09)   # with no logo the line moves up to where the logo would be
    assert abs(region(out, 1, *top) - region(grey_clip, 1, *top)) > 15
    assert abs(region(out, 1, 0.06, 0.12, 0.33, 0.16) - region(grey_clip, 1, 0.06, 0.12, 0.33, 0.16)) < 3


def test_the_end_card_cuts_in_on_the_bar_darkens_the_footage_and_holds_the_big_logo(grey_clip, tmp_path):
    out = tmp_path / "end.mp4"
    code, err = make_branded(grey_clip, out, spec(), B(who="NOVA", end_card=True), SETTINGS, "libx264")
    assert code == 0, err
    start = end_card_start(spec())                                    # 2.0 s at 120 BPM in a 4 s clip
    before, after = start - 0.3, start + 0.3
    assert abs(region(out, before, *BOTTOM) - region(grey_clip, before, *BOTTOM)) < 3
    assert region(out, after, *BOTTOM) < region(grey_clip, after, *BOTTOM) - 30   # footage darkened
    assert abs(region(out, after, *CENTRE) - region(out, before, *CENTRE)) > 15   # big logo in the middle
    assert abs(region(out, after, *LOGO) - region(out, after, *BOTTOM)) < 6        # one hero: the corner logo is gone


def left(folder):
    return sorted(p.name for p in Path(folder).iterdir())


def test_an_edited_clip_is_one_file_with_its_edits_on(grey_clip, tmp_path):
    """One file per clip, not a plain one and a finished one."""
    plain = export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path / "plain").clips[0].path
    res = export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path / "out", brand=B(who="NOVA"))
    (clip,) = res.clips
    assert res.ok and not clip.raw and left(tmp_path / "out") == [clip.path.name] and clip.path.name == plain.name
    assert region(clip.path, 1.0, *LOGO) > region(plain, 1.0, *LOGO) + 5                 # the logo is on it


def test_the_raw_copy_is_the_same_clip_without_the_edits(grey_clip, tmp_path):
    plain = export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path / "plain").clips[0].path
    res = export_clips(grey_clip, [spec(duration=3.0)], replace(SETTINGS, raw_copy=True), tmp_path / "out",
                       brand=B(who="NOVA"))
    edited, raw = res.clips
    assert res.ok and not edited.raw and raw.raw and edited.n == raw.n == 1
    assert raw.path.name == edited.path.name.replace(".mp4", " - Raw.mp4")
    assert left(tmp_path / "out") == sorted([edited.path.name, raw.path.name])
    assert abs(region(raw.path, 1.0, *LOGO) - region(plain, 1.0, *LOGO)) < 2


def test_with_nothing_on_top_there_is_one_file_even_with_raw_copies_on(grey_clip, tmp_path):
    res = export_clips(grey_clip, [spec(duration=3.0)], replace(SETTINGS, raw_copy=True), tmp_path / "out")
    assert len(res.clips) == 1 and not res.clips[0].raw and len(left(tmp_path / "out")) == 1


@pytest.mark.parametrize("how", ["ffmpeg refuses", "a file is missing"])
def test_if_the_edits_fail_the_raw_clip_is_kept_and_it_says_so(grey_clip, tmp_path, monkeypatch, how):
    def broken(clean, out, *a, **k):
        if how == "a file is missing":
            raise FileNotFoundError("logo.png")
        Path(out).write_bytes(b"half")
        return 1, "boom"
    monkeypatch.setattr(brand_module, "make_branded", broken)
    res = export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path / "out", brand=B(who="NOVA"))
    (clip,) = res.clips
    assert not res.ok and clip.raw and "raw clip was kept" in clip.problems[0]
    assert left(tmp_path / "out") == [clip.path.name] and clip.path.name.endswith(" - Raw.mp4")


def test_stopping_before_the_edits_are_on_leaves_nothing_behind(grey_clip, tmp_path):
    stop = []
    res = export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path / "out", brand=B(who="NOVA"),
                       on_event=lambda e: stop.append(1) if e["kind"] == "progress" and e["fraction"] >= 1 else None,
                       should_cancel=lambda: bool(stop))
    assert res.cancelled and not res.clips and left(tmp_path / "out") == []
    assert len(export_clips(grey_clip, [spec(duration=3.0)], SETTINGS, tmp_path, brand=BrandSpec()).clips) == 1


def test_a_clip_needs_a_finished_copy_only_when_something_is_on_top():
    plain = spec()
    assert not needs_copy(plain, BrandSpec())                      # no logo, no words
    assert needs_copy(plain, BrandSpec(who="NOVA")) and needs_copy(plain, B())
    assert not needs_copy(ClipSpec(**{**plain.__dict__, "logo": ""}), B())        # this clip: no logo
    assert needs_copy(ClipSpec(**{**plain.__dict__, "logo": str(SQUARE)}), BrandSpec())   # its own logo
    assert not needs_copy(ClipSpec(**{**plain.__dict__, "who": ""}), BrandSpec(who="NOVA"))
    assert needs_copy(ClipSpec(**{**plain.__dict__, "caps": {"lines": [{"text": "hi", "s": 0, "e": 1}]}}), BrandSpec())
    assert needs_copy(ClipSpec(**{**plain.__dict__, "voice": {"file": "v.wav", "at": 0, "len": 1}}), BrandSpec())


# ---- where the logo and the line go ----

TOP_RIGHT = (0.67, 0.065, 0.94, 0.16)
LOW_LEFT = (0.06, 0.62, 0.33, 0.78)          # just above the bottom sixth


def made(grey_clip, tmp_path, brand, **clip):
    out = tmp_path / "b.mp4"
    s = ClipSpec(start=0.0, end=4.0, crop_x=0.5, bpm=120.0, type="drop", set_time=1.0, bars=2, **clip)
    code, err = make_branded(grey_clip, out, s, brand, SETTINGS, "libx264")
    assert code == 0, err
    return lambda box: abs(region(out, 1, *box) - region(grey_clip, 1, *box))


def test_the_logo_and_line_can_go_top_right(grey_clip, tmp_path):
    diff = made(grey_clip, tmp_path, B(who="NOVA", corner="tr"))
    assert diff(TOP_RIGHT) > 15 and diff(LOGO) < 3


def test_a_bottom_corner_stays_above_the_bottom_sixth(grey_clip, tmp_path):
    diff = made(grey_clip, tmp_path, B(who="NOVA · THE ROOM", corner="bl"))
    assert diff(LOW_LEFT) > 15 and diff(LOGO) < 3 and diff((0.0, 5 / 6, 1.0, 1.0)) < 2


def test_large_is_bigger_and_small_is_smaller(grey_clip, tmp_path):
    beyond = (0.34, 0.07, 0.42, 0.14)       # just right of the medium logo
    assert made(grey_clip, tmp_path, B(who="", size="l"))(beyond) > 10
    assert made(grey_clip, tmp_path, B(who="", size="s"))((0.28, 0.07, 0.33, 0.14)) < 3


def test_a_clip_can_put_them_anywhere(grey_clip, tmp_path):
    diff = made(grey_clip, tmp_path, B(who="NOVA"), place=(0.35, 0.42))
    assert diff(CENTRE) > 10 and diff(LOGO) < 3


def test_a_place_off_the_frame_is_pulled_back_in(grey_clip, tmp_path):
    diff = made(grey_clip, tmp_path, B(who=""), place=(0.99, 0.99))
    assert diff((0.6, 0.8, 1.0, 1.0)) > 10


def test_a_clip_can_have_its_own_words_or_none(grey_clip, tmp_path):
    top_line = (0.06, 0.065, 0.5, 0.09)          # without a logo the line sits where the logo would
    assert made(grey_clip, tmp_path, BrandSpec(who="", logo=None), who="Back to back with burnz")(top_line) > 15
    assert made(grey_clip, tmp_path, BrandSpec(who="NOVA · THE ROOM", logo=None), who="")(top_line) < 2


# ---- any logo, per clip, and the line's own look ----

def test_a_logo_keeps_its_own_shape_inside_the_same_corner_space():
    wide = layout(spec(), B(), 1080, 1920)
    square = layout(spec(), BrandSpec(logo=SQUARE), 1080, 1920)
    assert (wide["logo_w"], wide["logo_h"]) == (300, 215)          # pixel for pixel
    assert (square["logo_w"], square["logo_h"]) == (216, 216)      # no taller than the wide one, never stretched


def test_a_clip_can_use_another_logo_or_none():
    s = spec()
    assert layout(ClipSpec(**{**s.__dict__, "logo": ""}), B(), 1080, 1920)["logo_h"] == 0
    assert layout(ClipSpec(**{**s.__dict__, "logo": str(SQUARE)}), B(), 1080, 1920)["logo_w"] == 216
    assert layout(ClipSpec(**{**s.__dict__, "logo": str(WIDE)}), BrandSpec(), 1080, 1920)["logo_w"] == 300


def test_a_square_logo_goes_on_square(grey_clip, tmp_path):
    diff = made(grey_clip, tmp_path, BrandSpec(logo=SQUARE))
    assert diff((0.07, 0.07, 0.25, 0.17)) > 15                     # the logo
    assert diff((0.28, 0.07, 0.33, 0.16)) < 3                      # where a wide one would reach


def colour(path, at, x0, y0, x1, y1):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    px = [raw[(y * W + x) * 3:(y * W + x) * 3 + 3] for y in range(int(y0 * H), int(y1 * H))
          for x in range(int(x0 * W), int(x1 * W))]
    return [sum(p[i] for p in px) / len(px) for i in range(3)]


def test_the_line_can_take_another_font_colour_and_backdrop(grey_clip, tmp_path):
    out = tmp_path / "line.mp4"
    look = {"font": "anton", "color": "#FF2020", "back": "none"}
    code, err = make_branded(grey_clip, out, spec(), BrandSpec(who="NOVA NOVA NOVA", line=look), SETTINGS, "libx264")
    assert code == 0, err
    r, g, b = colour(out, 1, 0.06, 0.06, 0.5, 0.1)
    assert r - g > 10                                              # red letters
    assert min(r, g, b) > 70                                       # and no dark box behind them
    boxed = tmp_path / "boxed.mp4"
    code, err = make_branded(grey_clip, boxed, spec(), BrandSpec(who="NOVA NOVA NOVA"), SETTINGS, "libx264")
    assert code == 0, err
    box = (0.07, 0.07, 0.3, 0.1)                                   # inside the default box
    assert region(boxed, 1, *box) < region(grey_clip, 1, *box) - 20   # dark box, cream letters (8 px tall here)


# ---- the words line up with the logo ----

def lined_up(tw, **kw):
    """(logo's middle, words' middle, layout) at 1080x1920 for words tw wide."""
    L = layout(spec(), B(who="NOVA", **kw), 1080, 1920, tw)
    return L["logo_x"] + L["logo_w"] / 2, L["text_x"] + tw / 2, L


@pytest.mark.parametrize("corner", ["tl", "tr", "bl", "br"])
@pytest.mark.parametrize("tw", [120, 626])
def test_the_words_are_centred_on_the_logo_in_every_corner(corner, tw):
    logo, text, L = lined_up(tw, corner=corner)
    assert abs(logo - text) <= 1
    left, right = min(L["logo_x"], L["text_x"]), max(L["logo_x"] + 300, L["text_x"] + tw)
    assert (right == 1080 - 64) if corner[1] == "r" else (left == 64)      # the pair keeps the corner's margin


@pytest.mark.parametrize("tw", [120, 626])
def test_the_words_can_line_up_left_or_right_instead(tw):
    L = lined_up(tw, line={"align": "left"})[2]
    assert L["logo_x"] == L["text_x"] == 64
    L = lined_up(tw, line={"align": "right"})[2]
    assert L["logo_x"] + 300 == L["text_x"] + tw == 64 + max(300, tw)


def test_words_without_a_logo_stay_in_the_corner():
    for corner, x in (("tl", 64), ("tr", 1080 - 64 - 200)):
        for align in ("left", "center", "right"):
            assert layout(spec(), BrandSpec(who="NOVA", corner=corner, line={"align": align}), 1080, 1920, 200)["text_x"] == x


def test_dragged_to_the_edge_the_words_and_their_box_stay_on_the_frame():
    for place in ((0.0, 0.0), (1.0, 1.0)):
        s = ClipSpec(**{**spec().__dict__, "place": place})
        for align in ("left", "center", "right"):
            L = layout(s, B(who="NOVA", line={"align": align}), 1080, 1920, 626)
            assert L["text_x"] - L["bw"] >= 0 and L["text_x"] + 626 + L["bw"] <= 1080
        for logo in (WIDE, None):
            L = layout(s, BrandSpec(who="NOVA", logo=logo), 1080, 1920, 626)
            bottom = L["text_y"] + round(L["size"] * 1.2) + L["bw"]
            assert L["text_y"] - L["bw"] >= 0 and bottom <= 1920
            assert place[1] == 0.0 or bottom == 1920          # right to the edge, where the screen shows it


@pytest.mark.parametrize("who", ["NOVA", "NOVA live at THE ROOM"])
def test_on_the_exported_frame_the_words_sit_in_the_middle_under_the_logo(grey_clip, tmp_path, who):
    out = tmp_path / "c.mp4"
    code, err = make_branded(grey_clip, out, spec(), BrandSpec(logo=SQUARE, who=who), SETTINGS, "libx264")
    assert code == 0, err

    def middle(y0, y1, hit):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "1", "-i", str(out), "-frames:v", "1", "-f", "rawvideo",
                              "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
        xs = [x for x in range(W) if any(hit(raw[y * W + x]) for y in range(y0, y1))]
        return (xs[0] + xs[-1]) / 2
    logo = middle(26, 62, lambda v: v > 180)          # the white square, in this fifth-size frame
    box = middle(76, 78, lambda v: v < 70)            # the dark box behind the words
    assert abs(logo - box) <= 1.5
