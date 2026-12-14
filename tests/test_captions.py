import subprocess
from pathlib import Path

import pytest

from mixclip.brand import BrandSpec, make_branded
from mixclip.captions import (FONTS, CaptionStyle, ass_document, fix_words, font_info, group_lines, model_ready,
                              rows, transcribe)
from mixclip.export import ClipSpec, ExportSettings

W, H = 216, 384
SETTINGS = ExportSettings(width=W, height=H, encoder="cpu")


def words(*items):
    return [{"w": w, "s": s, "e": e} for w, s, e in items]


def test_every_font_is_there_and_measured():
    assert "russo" in FONTS and len(FONTS) >= 10
    for key, f in FONTS.items():
        info = font_info(key)
        assert info["name"], key
        assert 0.9 < info["lh"] < 1.9, (key, info)     # line height per em, what the render and the screen both use
        assert 0.3 < info["wide"] < 1.0, (key, info)   # average letter width per em


def test_lines_break_on_pauses_full_stops_and_length():
    ws = words(("Mixclub", 0.0, 0.3), ("live", 0.3, 0.5), ("at", 0.5, 0.6), ("Basement.", 0.6, 1.4),
               ("Watch", 2.1, 2.6), ("this", 2.6, 2.9), ("drop", 2.9, 3.2),
               ("it", 3.8, 3.9), ("goes", 3.9, 4.1), ("crazy", 4.1, 4.5))
    lines = group_lines(ws)
    assert [l["text"] for l in lines] == ["Mixclub live at Basement.", "Watch this drop", "it goes crazy"]
    assert lines[0]["s"] == 0.0 and lines[1]["s"] == 2.1
    assert lines[0]["e"] <= lines[1]["s"] and lines[-1]["e"] >= 4.5
    assert [w["w"] for w in lines[1]["words"]] == ["Watch", "this", "drop"]
    long = group_lines(words(*((f"word{i}", i * 0.3, i * 0.3 + 0.25) for i in range(20))))
    assert all(len(l["text"]) <= 32 for l in long)


def test_the_name_is_written_dot_mixclub(own_data_folder):
    own_data_folder.mkdir(parents=True)
    (own_data_folder / "spellings.txt").write_text("mix club = .mixclub")
    assert [w["w"] for w in fix_words(words(("Mix", 0, 0.2), ("Club", 0.2, 0.4), ("live", 0.4, 0.6)))] == [".mixclub", "live"]
    assert fix_words(words(("Mixclub.", 0, 0.4)))[0]["w"] == ".mixclub."
    assert fix_words(words(("Mix", 0, 0.2), ("Club", 0.2, 0.4)))[0]["e"] == 0.4


def test_a_style_only_takes_what_it_knows():
    s = CaptionStyle.from_dict({"font": "comic-sans", "color": "red", "size": 9000, "back": "glitter",
                                "mode": "word", "hi": "#ff5a1f", "backOpacity": 3})
    assert s.font == "russo" and s.color == "#F4EAE0" and s.size == 140 and s.back == "box"
    assert s.mode == "word" and s.hi == "#FF5A1F" and s.back_opacity == 1.0


def test_long_lines_wrap_to_the_frame():
    assert rows("Watch this drop", 40) == ["Watch this drop"]
    assert rows("Mixclub live at Basement all night long", 20) == ["Mixclub live at", "Basement all night", "long"]


CAPS = {"lines": [{"text": "Watch this drop", "s": 1.0, "e": 2.5,
                   "words": words(("Watch", 1.0, 1.4), ("this", 1.4, 1.8), ("drop", 1.8, 2.5))}],
        "style": {"font": "anton", "color": "#ffffff", "size": 80, "back": "box", "mode": "line"}, "place": None}


def test_line_by_line_is_one_caption_per_line_at_its_place():
    doc = ass_document({**CAPS, "place": [0.5, 0.25]})
    events = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert len(events) == 1
    assert events[0].startswith("Dialogue: 1,0:00:01.00,0:00:02.50,Cap")
    assert "\\pos(540,480)" in events[0] and events[0].endswith("Watch this drop")
    assert f"Style: Cap,{font_info('anton')['name']}," in doc


def test_word_by_word_shows_each_word_as_it_is_said_in_the_highlight_colour():
    doc = ass_document({**CAPS, "style": {**CAPS["style"], "mode": "word", "hi": "#FF5A1F", "back": "outline"}})
    events = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert [e.split(",")[1:3] for e in events] == [["0:00:01.00", "0:00:01.40"], ["0:00:01.40", "0:00:01.80"],
                                                   ["0:00:01.80", "0:00:02.50"]]
    first = events[0]
    assert "&H1F5AFF&" in first.split("Watch")[0]                         # the word being said: highlight (BGR)
    assert "\\alpha&HFF&" in first.split("Watch")[1]                     # the words still to come: not shown yet


def test_a_bar_runs_the_full_width_behind_the_line():
    doc = ass_document({**CAPS, "style": {**CAPS["style"], "back": "bar"}})
    bar = [l for l in doc.splitlines() if l.startswith("Dialogue: 0,")]
    assert len(bar) == 1 and "m 0 0 l 1080 0" in bar[0]


@pytest.fixture(scope="module")
def grey_clip(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=0x808080:s={W}x{H}:r=30:d=4",
                    "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000:duration=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def region(path, at, x0, y0, x1, y1, minmax=False):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    px = [b for y in range(int(y0 * H), int(y1 * H)) for b in raw[y * W + int(x0 * W):y * W + int(x1 * W)]]
    return (min(px), max(px)) if minmax else sum(px) / len(px)


def spec(caps):
    return ClipSpec(start=0.0, end=4.0, crop_x=0.5, bpm=120.0, type="drop", set_time=1.0, bars=2, caps=caps)


LINE = (0.2, 0.22, 0.8, 0.28)   # around [0.5, 0.25]


def test_captions_are_burned_in_at_their_place_only_while_they_are_said(grey_clip, tmp_path):
    out = tmp_path / "cap.mp4"
    caps = {**CAPS, "place": [0.5, 0.25], "style": {**CAPS["style"], "back": "none"}}
    code, err = make_branded(grey_clip, out, spec(caps), BrandSpec(show=False), SETTINGS, "libx264")
    assert code == 0, err
    lo, hi = region(out, 1.6, *LINE, minmax=True)
    assert hi > 230                                             # white letters during the line
    assert region(out, 0.5, *LINE, minmax=True)[1] < 140        # nothing before it
    assert region(out, 3.2, *LINE, minmax=True)[1] < 140        # nor after
    assert region(out, 1.6, 0.1, 0.6, 0.9, 0.9, minmax=True)[1] < 140   # and nowhere else


def test_a_box_darkens_behind_the_words_and_a_bar_runs_edge_to_edge(grey_clip, tmp_path):
    for back, edge in (("box", False), ("bar", True)):
        out = tmp_path / f"{back}.mp4"
        caps = {**CAPS, "place": [0.5, 0.25], "style": {**CAPS["style"], "back": back, "backColor": "#000000",
                                                         "backOpacity": 1.0}}
        code, err = make_branded(grey_clip, out, spec(caps), BrandSpec(show=False), SETTINGS, "libx264")
        assert code == 0, err
        assert region(out, 1.6, 0.0, 0.24, 0.04, 0.26) < 40 if edge else region(out, 1.6, 0.0, 0.24, 0.04, 0.26) > 110


@pytest.mark.skipif(not model_ready(), reason="the speech model is not on this machine")
def test_speech_becomes_timed_words_on_this_computer(own_data_folder, speech):
    own_data_folder.mkdir(parents=True)
    (own_data_folder / "spellings.txt").write_text("mix club = .mixclub")
    ws = transcribe(speech)
    text = " ".join(w["w"] for w in ws).lower()
    assert ".mixclub" in text and "drop" in text and "crazy" in text
    drop = next(w for w in ws if "drop" in w["w"].lower())
    assert 2.5 < drop["s"] < 3.3 and drop["e"] > drop["s"]


def test_every_font_is_really_used_never_a_stand_in(tmp_path):
    from mixclip.captions import write_ass
    for key in FONTS:
        work = tmp_path / key
        work.mkdir()
        name = write_ass({"lines": [{"text": "watch this drop", "s": 0, "e": 1}], "style": {"font": key}}, work)
        r = subprocess.run(["ffmpeg", "-v", "verbose", "-y", "-f", "lavfi", "-i", "color=s=216x384:d=0.5",
                            "-vf", f"ass={name}:fontsdir=fonts", "-frames:v", "1", "-f", "null", "-"],
                           cwd=work, capture_output=True, text=True)
        picked = [l.split("->", 1)[1] for l in r.stderr.splitlines() if "fontselect" in l]
        assert picked and all(font_info(key)["ps"] in p for p in picked), (key, picked)


def test_captions_work_without_pyav(speech):
    # an installed MixClip leaves PyAV out (its FFmpeg is GPL, and MixClip only ever hands the speech model plain sound)
    import sys
    code = ("import sys\n"
            "class No:\n"
            "    def find_spec(self, name, *a):\n"
            "        if name == 'av': raise ModuleNotFoundError(\"No module named 'av'\", name='av')\n"
            "sys.meta_path.insert(0, No())\n"
            "from mixclip.captions import transcribe\n"
            "from pathlib import Path\n"
            "print(len(transcribe(Path(sys.argv[1]))))\n")
    r = subprocess.run([sys.executable, "-c", code, str(speech)], capture_output=True, text=True,
                       cwd=Path(__file__).resolve().parents[1] / "engine")
    assert r.returncode == 0, r.stderr[-400:]
    assert int(r.stdout) >= 5
