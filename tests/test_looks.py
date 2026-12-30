"""A clip's look: full screen, or the picture in front of a blurred copy of itself (or of plain black)."""
import json
import subprocess

import cv2
import numpy as np
import pytest

from mixclip.api import _clip_spec
from mixclip.brand import BrandSpec, layout
from mixclip.captions import CaptionStyle, ass_document, font_info
from mixclip.export import ClipSpec, ExportSettings, export_clips, video_filter
from mixclip.looks import CLEAR, LOOKS, front_box, wide_window, wider, words_bottom

CPU = dict(encoder="cpu", loudness=False, quality="small")


def spec(**kw):
    return ClipSpec(**{**dict(start=1.0, end=3.0, crop_x=0.5, bpm=120.0, type="drop", set_time=2.0, bars=1), **kw})


# ---- where the picture and the words go ----

def test_a_16_9_picture_sits_where_the_approved_examples_have_it():
    assert front_box("full", 3840, 2160) is None
    assert front_box("whole", 3840, 2160) == front_box("whole-black", 1920, 1080) == (0, 520, 1080, 608)
    assert front_box("wide", 3840, 2160) == front_box("wide-black", 3840, 2160) == (0, 270, 1080, 980)
    assert words_bottom(front_box("whole", 16, 9)) == 484 and words_bottom(front_box("wide", 16, 9)) == 1215


@pytest.mark.parametrize("w,h", [(1080, 1920), (886, 1920), (1440, 1080), (1080, 1080), (2560, 1080), (3840, 2160)])
def test_a_video_of_any_shape_keeps_its_proportions_and_stays_between_instagrams_name_and_caption(w, h):
    x, y, fw, fh = front_box("whole", w, h)
    assert abs(fw / fh - w / h) < 0.01 * w / h and abs(x + fw / 2 - 540) <= 1
    assert y >= 270 and y + fh <= 1250 and all(v % 2 == 0 for v in (x, y, fw, fh))
    cw, ch = wide_window(w, h)
    assert cw <= w and ch <= h and abs(cw / ch - 1080 / 980) < 0.01
    for look in ("whole", "wide"):
        assert 400 <= words_bottom(front_box(look, w, h)) <= 1215


def test_the_wider_picture_has_the_same_middle_as_the_9_16_frame():
    n, w = 1216, 2380
    for x in (0.35, 0.5, 0.65):
        assert wider(x, 3840, 2160) * (3840 - w) + w / 2 == pytest.approx(x * (3840 - n) + n / 2, abs=1)
    assert wider(0.0, 3840, 2160) == 0 and wider(1.0, 3840, 2160) == 1      # it stops at the picture's edges
    assert 0 <= wider(0.7, 1080, 1920) <= 1                                  # upright: nothing to move, no dividing by zero


# ---- the filter ----

def test_full_screen_is_exactly_what_it_was():
    was = ("trim=start=0.500,setpts=PTS-STARTPTS,crop=1216:2160:1312:0,scale=1080:1920:flags=lanczos,setsar=1,format=yuv420p")
    assert video_filter(spec(), 3840, 2160, ExportSettings()) == was == video_filter(spec(look="full"), 3840, 2160, ExportSettings())


def test_the_blur_is_the_clips_own_frame_with_the_same_moves():
    s = spec(pan=[[1.5, 0.4], [2.5, 0.6]], look="wide")
    vf = video_filter(s, 3840, 2160, ExportSettings())
    assert "crop=w=1216:h=2160:x=" in vf and "crop=w=2380:h=2160:x=" in vf and "gblur=sigma=9" in vf and "overlay=0:270" in vf
    assert vf.count("trim=") == 1
    black = video_filter(spec(look="whole-black"), 3840, 2160, ExportSettings())
    assert "gblur" not in black and "pad=1080:1920:0:520" in black


@pytest.mark.parametrize("look", LOOKS[1:])
def test_an_hdr_or_squashed_source_is_handled_in_every_look(look):
    vf = video_filter(spec(look=look), 1920, 1080, ExportSettings(), {"hdr": "smpte2084", "squash": True})
    assert vf.count("scale=1920:1080,setsar=1") == 1 and vf.count("tonemap=tonemap") == (1 if look.endswith("black") else 2)


# ---- real exports ----

@pytest.fixture(scope="module")
def striped(tmp_path_factory):
    """Left to right: red, green, blue, white. One 16:9 and one upright."""
    d, out = tmp_path_factory.mktemp("looks"), {}
    for name, (w, h) in {"land": (640, 360), "tall": (360, 640)}.items():
        q = w // 4
        bars = ",".join(f"drawbox=x={i * q}:y=0:w={q}:h={h}:color={c}:t=fill" for i, c in enumerate(("red", "lime", "blue", "white")))
        out[name] = d / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:r=30:d=4,format=rgb24,{bars}", "-f", "lavfi", "-i", "sine=d=4",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out[name])], check=True)
    return out


def frame(path, t=1.0):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(path), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, check=True)
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)[:, :, ::-1].astype(int)


def exported(src, out, width=1080, **kw):
    res = export_clips(src, [spec(**kw)], ExportSettings(width=width, height=width * 16 // 9, **CPU), out)
    assert res.ok, res.error or res.clips[0].problems
    return frame(res.clips[0].path)


@pytest.mark.parametrize("width", [1080, 720])
def test_the_whole_picture_over_blur(striped, tmp_path, width):
    im, s = exported(striped["land"], tmp_path, width, look="whole"), width / 1080
    at = lambda x, y: im[round(y * s), round(x * s)]
    assert at(60, 824)[0] > 200 and at(1020, 824).min() > 200                # both ends of the picture are there
    top, bottom = at(270, 300), at(270, 1600)                                # behind it, the middle: green to blue, darker
    assert np.abs(top - bottom).max() < 12 and 90 < top[1] < 175 and top[0] < 40
    assert at(540, 300)[1] > 40 and at(540, 300)[2] > 40                     # blurred: the edge between the two is soft
    assert np.abs(at(60, 540) - at(60, 1110)).max() < 12


def test_plain_black_behind_and_the_wider_picture(striped, tmp_path):
    im = exported(striped["land"], tmp_path / "a", look="wide-black")
    assert im[100, 500].max() < 8 and im[1500, 500].max() < 8 and im[262].max() < 12 and im[1256].max() < 12
    assert im[600, 40][0] > 200 and im[600, 40][1] < 40                     # 62% of the width, from 19%: a little red shows
    left = exported(striped["land"], tmp_path / "b", look="wide-black", crop_x=0.0)
    assert left[600, 350][0] > 200 and left[600, 1060][2] > 200 > left[600, 1060][0]


def test_an_upright_video_is_shown_whole_in_front_of_itself(striped, tmp_path):
    im = exported(striped["tall"], tmp_path, look="whole")
    assert im[760, 290][0] > 200 and im[760, 790].min() > 200               # the whole width of it, 551 px wide in the middle
    assert im[760, 60].max() < 175                                           # beside it, the darker copy


# ---- words, logo and captions in each look ----

def caps(text="one line", place=None, **style):
    return {"lines": [{"text": text, "s": 0, "e": 2, "words": []}], "style": {"back": "outline", "size": 60, **style}, "place": place}


def cap_box(doc, style):
    rows = doc.splitlines()[-1].count("\\N") + 1
    x, y = (float(v) for v in doc.split("\\pos(")[-1].split(")")[0].split(","))
    h = rows * style.size * font_info(style.font)["lh"]
    return y - h / 2, y + h / 2


def test_captions_with_no_place_of_their_own_go_to_the_looks_spot():
    st = CaptionStyle.from_dict({"size": 60, "back": "outline"})
    long = "When your b2b partner leaves you at the decks to go dance"
    assert ass_document(caps()) == ass_document(caps(), None) and "\\pos(540,1306)" in ass_document(caps())
    for look, bottom in (("whole", 484), ("wide", 1215), ("wide-black", 1215)):
        for text in ("one line", long):
            doc = ass_document(caps(text), front_box(look, 16, 9))
            y0, y1 = cap_box(doc, st)
            assert y1 == pytest.approx(bottom, abs=6) and y0 >= 269
    assert "\\pos(540,384)" in ass_document(caps(place=[0.5, 0.2]), front_box("whole", 16, 9))   # moved by hand: it stays there
    y0, _ = cap_box(ass_document(caps(" ".join([long] * 3)), front_box("whole", 16, 9)), st)
    assert y0 >= 269                                                          # a lot of words go over the picture, not under Instagram's name


def test_capitals_wrap_sooner_in_a_look_so_they_stay_between_instagrams_edges():
    shout = caps("WHEN YOUR PARTNER LEAVES YOU AT THE DECKS TO GO AND DANCE", font="abril")
    assert ass_document(shout, front_box("whole", 16, 9)).count("\\N") > ass_document(shout).count("\\N")


def placed(look, who="", logo=None, corner="tl", w=1080, **kw):
    s = spec(look=look, **kw)
    s.box = front_box(look, 16, 9)
    return layout(s, BrandSpec(who=who, logo=logo, corner=corner), w, w * 16 // 9)


def test_the_words_alone_sit_where_the_line_does_in_the_examples():
    for look, bottom in (("whole", 484), ("wide", 1215)):
        L = placed(look, "NIGHT ONE")
        tw = L["size"] * font_info(L["look"]["font"])["wide"] * 9
        assert L["text_y"] + L["size"] * 1.2 + L["bw"] == pytest.approx(bottom, abs=2)
        assert L["text_x"] + tw / 2 == pytest.approx(540, abs=12)
    small = placed("whole", "NIGHT ONE", w=720)
    assert small["text_y"] == pytest.approx(placed("whole", "NIGHT ONE")["text_y"] / 1.5, abs=2)


def test_the_words_give_way_to_captions_and_the_logo_goes_on_the_picture(tmp_path, house_shelf):
    logo = house_shelf(tmp_path / "shelf") / "house.png"
    assert placed("whole", "NIGHT ONE", caps=caps())["text_y"] > 1128        # under the picture
    assert placed("wide", "NIGHT ONE", caps=caps())["text_y"] < 400          # at its top
    for look, (_, y, _, h) in ((k, front_box(k, 16, 9)) for k in LOOKS[1:]):
        for corner in ("tl", "tr", "bl", "br"):
            for c in (None, caps()):
                L = placed(look, "NIGHT ONE", logo, corner, caps=c)
                assert L["logo_y"] >= y and L["text_y"] + 1.2 * L["size"] + L["bw"] <= y + h
                assert L["logo_x"] >= 65 and L["logo_x"] + L["logo_w"] <= 1015
                if c and look.startswith("wide"):
                    assert L["text_y"] < 800                                  # the captions have the bottom


@pytest.mark.parametrize("look", LOOKS[1:])
@pytest.mark.parametrize("measured", [None, 1900])
def test_a_long_line_of_words_stays_between_instagrams_edges(look, measured):
    s = spec(look=look)
    L = layout(s, BrandSpec(who="W" * 80), 1080, 1920, measured)             # wider letters than the estimate thinks
    tw = measured and min(measured, 1080) or L["size"] * font_info(L["look"]["font"])["wide"] * 80
    assert L["text_x"] - L["bw"] >= CLEAR[0]
    if measured is None:
        assert L["text_x"] + tw + L["bw"] <= CLEAR[2] + 1
    else:
        assert L["size"] < layout(s, BrandSpec(who="W" * 80), 1080, 1920)["size"]


def test_a_place_of_its_own_still_wins_and_full_screen_layout_is_unchanged():
    assert placed("whole", "HI", place=(0.1, 0.5))["text_y"] == placed("full", "HI", place=(0.1, 0.5))["text_y"] == 960
    assert placed("full", "HI")["text_y"] == 120


def test_a_real_clip_with_words_and_captions_has_them_in_place(striped, tmp_path):
    res = export_clips(striped["land"], [spec(look="whole-black", caps=caps(color="#FFFFFF", back="none"), who="UNDER")],
                       ExportSettings(width=1080, height=1920, **CPU), tmp_path, brand=BrandSpec())
    im = frame(res.clips[0].path)
    rows = np.where(im[:516].max(axis=(1, 2)) > 150)[0]
    assert 400 < rows.min() and rows.max() <= 484
    low = np.where(im[1140:].max(axis=(1, 2)) > 150)[0] + 1140
    assert low.min() > 1150 and low.max() < 1250


# ---- from the screen ----

def test_the_screen_sends_the_look_and_a_made_up_one_is_refused():
    c = {"start": 10, "end": 40, "crop_x": .5, "bpm": 120, "set_time": 20, "bars": 15, "type": "own"}
    assert _clip_spec(c).look == "full" == _clip_spec({**c, "look": None}).look
    assert [_clip_spec({**c, "look": k}).look for k in LOOKS] == list(LOOKS)
    for bad in ("sepia", 3, ["whole"]):
        with pytest.raises(ValueError):
            _clip_spec({**c, "look": bad})
