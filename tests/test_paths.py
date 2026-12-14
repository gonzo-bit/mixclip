"""Where MixClip keeps a person's own things, and what an installed copy brings with it (2026-12-14)."""
import os
import re
import shutil
from pathlib import Path

import pytest

from mixclip import beats, captions, paths, people
from mixclip.api import ReviewApi
from mixclip.brand import line_style
from mixclip.captions import CaptionStyle, all_fonts, fix_words, font_info, fonts_list

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = ROOT / "ui" / "fonts" / "captions"


# ---- the data folder ----

def test_the_data_folder_is_windows_own_place_for_it(monkeypatch):
    monkeypatch.delenv("MIXCLIP_DATA")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Somewhere\Local")
    assert paths.data_dir() == Path(r"C:\Somewhere\Local\MixClip")


def old_copy(root: Path) -> Path:
    for rel, text in {"settings.json": "{}", "sets.json": '{"sets": []}', "logos/a.png": "a", "webdata/x/y": "y",
                      "personal/fonts/nippo.otf": "font", "personal/spellings.txt": "mix clip = MixClip"}.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def test_the_first_start_copies_the_old_things_over_and_leaves_them_where_they_were(tmp_path):
    root, data = old_copy(tmp_path / "app"), tmp_path / "data"
    assert sorted(paths.bring_over(root, data)) == ["fonts", "logos", "sets.json", "settings.json", "spellings.txt", "webdata"]
    assert (data / "webdata" / "x" / "y").read_text() == "y" and (data / "fonts" / "nippo.otf").is_file()
    assert (root / "settings.json").is_file() and (root / "logos" / "a.png").is_file()
    (data / "settings.json").write_text('{"mine": 1}')
    assert paths.bring_over(root, data) == [] and (data / "settings.json").read_text() == '{"mine": 1}'


def test_a_copy_that_cant_finish_leaves_no_half_folder_and_is_tried_again(tmp_path, monkeypatch):
    root, data = old_copy(tmp_path / "app"), tmp_path / "data"
    real = shutil.copytree

    def locked(src, dst, *a, **kw):
        real(src, dst, *a, **kw)
        if Path(src).name == "webdata":
            raise shutil.Error([("a", "b", "in use")])
    monkeypatch.setattr(paths.shutil, "copytree", locked)
    assert "webdata" not in paths.bring_over(root, data) and not list(data.glob("webdata*"))
    monkeypatch.setattr(paths.shutil, "copytree", real)
    assert paths.bring_over(root, data) == ["webdata"]


def test_a_fresh_install_has_nothing_to_bring(tmp_path):
    assert paths.bring_over(tmp_path / "app", tmp_path / "data") == [] and (tmp_path / "data").is_dir()


# ---- what an installed copy has inside it ----

def test_video_tools_inside_the_app_are_used_first(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", r"C:\Windows")
    paths.use_bundled(tmp_path)
    assert os.environ["PATH"] == r"C:\Windows"
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "ffmpeg.exe").touch()
    paths.use_bundled(tmp_path)
    paths.use_bundled(tmp_path)
    assert os.environ["PATH"].split(os.pathsep) == [str(tmp_path / "bin"), r"C:\Windows"]


def test_models_inside_the_app_are_used_first(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "ROOT", tmp_path)
    assert beats.checkpoint() == "final0"
    (tmp_path / "models" / "faster-whisper-small").mkdir(parents=True)
    (tmp_path / "models" / "beat_this-final0.ckpt").touch()
    (tmp_path / "models" / "faster-whisper-small" / "model.bin").touch()
    assert beats.checkpoint() == str(tmp_path / "models" / "beat_this-final0.ckpt")
    assert captions.model_source() == str(tmp_path / "models" / "faster-whisper-small") and captions.model_ready()
    assert people.MODEL_PATH.parts[-3:] == ("models", "rtmo-m", "end2end.onnx")


# ---- fonts ----

def test_a_font_put_in_the_data_folder_joins_the_list_and_nippo_there_is_the_default(own_data_folder):
    assert CaptionStyle().font == line_style(None)["font"] == "russo"
    own = own_data_folder / "fonts"
    own.mkdir(parents=True)
    shutil.copyfile(SHIPPED / "ArchivoBlack-Regular.ttf", own / "My Font.TTF")
    shutil.copyfile(SHIPPED / "Anton-Regular.ttf", own / "nippo.otf")
    (own / "broken.ttf").write_bytes(b"not a font")
    (own / "notes.txt").write_text("x")
    keys = [f["key"] for f in fonts_list()]
    assert keys[:2] == ["my-font", "nippo"] and "broken" not in keys and "russo" in keys
    assert next(f for f in fonts_list() if f["key"] == "my-font")["url"] == "own-fonts/My%20Font.TTF"
    assert font_info("my-font")["name"] == "Archivo Black"
    assert CaptionStyle().font == line_style(None)["font"] == CaptionStyle.from_dict({"font": "gone"}).font == "nippo"
    api = ReviewApi(None, own_data_folder / "settings.json")
    assert api.font_file("My Font.TTF") == own / "My Font.TTF"
    for bad in ("notes.txt", "broken.ttf", "../settings.json", "x.ttf", ""):
        assert api.font_file(bad) is None


def test_every_font_in_the_app_may_be_passed_on():
    files = {p.name for p in SHIPPED.iterdir()}
    for _, file in captions.FONTS.values():
        licence = SHIPPED / f"OFL-{re.split('[-.]', file)[0]}.txt"
        assert file in files and "SIL OPEN FONT LICENSE" in licence.read_text(encoding="utf-8").upper()
        files -= {file, licence.name}
    assert not files                                             # and nothing else is in there
    assert all(f["key"] in all_fonts() for f in fonts_list())


# ---- names the speech model spells its own way ----

def test_a_persons_own_spellings_are_used(own_data_folder):
    said = [{"w": "Mix-Club,", "s": 0, "e": .5}, {"w": "night", "s": 1, "e": 1.2}, {"w": "wave.", "s": 1.2, "e": 2}]
    assert [w["w"] for w in fix_words(said)] == ["Mix-Club,", "night", "wave."]
    own_data_folder.mkdir(parents=True)
    (own_data_folder / "spellings.txt").write_text("# as heard = as written\nmix club = .mixclub\n\nNight Wave=NIGHT.WAVE\njunk\n", encoding="utf-8")
    assert fix_words(said) == [{"w": ".mixclub,", "s": 0, "e": .5}, {"w": "NIGHT.WAVE.", "s": 1, "e": 2}]


# ---- nobody's own things go out with it ----

@pytest.mark.parametrize("folder", ["engine/mixclip", "ui", "tools/launch.pyw"])
def test_nothing_personal_is_in_the_app(folder):
    at = ROOT / folder
    words = ROOT / "personal" / "words.txt"                      # the maker's own list, not shared: a fork can keep its own
    mine = [w for w in words.read_text(encoding="utf-8").splitlines() if w and w[0] != "#"] if words.is_file() else []
    own = re.compile("|".join([r"C:\\+Users", *mine]).encode(), re.IGNORECASE)
    files = [at] if at.is_file() else [p for p in at.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    assert not {(str(p.relative_to(ROOT)), m[0]) for p in files if p.suffix not in (".ttf", ".png", ".ico") for m in own.finditer(p.read_bytes())}
    assert not (ROOT / "ui" / "demo").exists()
