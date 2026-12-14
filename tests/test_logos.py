"""The logo shelf: the logos a person uploads."""

import subprocess
from pathlib import Path

import pytest

from mixclip.logos import LogoShelf, png_size

DATA = Path(__file__).parent / "data"


def picture(tmp_path, w, h, ext="jpg") -> bytes:
    out = tmp_path / f"pic-{w}x{h}.{ext}"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=red:s={w}x{h}",
                    "-frames:v", "1", str(out)], check=True)
    return out.read_bytes()


def test_png_size_reads_the_picture_size():
    assert png_size(DATA / "logo.png") == (899, 643)
    assert png_size(DATA / "logo-square.png") == (400, 400)


def test_a_new_shelf_is_empty(tmp_path):
    assert LogoShelf(tmp_path / "logos").list() == [] and not (tmp_path / "logos").exists()


def test_an_upload_becomes_a_png_on_the_shelf(tmp_path):
    shelf = LogoShelf(tmp_path / "logos")
    got = shelf.add("Mood Wav", picture(tmp_path, 320, 120))
    assert (got["id"], got["name"], got["w"], got["h"]) == ("mood-wav", "Mood Wav", 320, 120)
    assert shelf.path("mood-wav").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert [l["id"] for l in LogoShelf(tmp_path / "logos").list()] == ["mood-wav"]   # kept on disk


def test_a_huge_picture_is_brought_down_to_1600_wide(tmp_path):
    got = LogoShelf(tmp_path / "logos").add("big", picture(tmp_path, 2400, 600, "png"))
    assert (got["w"], got["h"]) == (1600, 400)


def test_two_logos_with_the_same_name_get_their_own_ids(tmp_path):
    shelf = LogoShelf(tmp_path / "logos")
    a, b = shelf.add("NEON", picture(tmp_path, 50, 50)), shelf.add("NEON", picture(tmp_path, 50, 50))
    assert a["id"] == "neon" and b["id"] == "neon-2"


def test_something_that_isnt_a_picture_is_refused_in_plain_words(tmp_path):
    shelf = LogoShelf(tmp_path / "logos")
    with pytest.raises(ValueError, match="picture"):
        shelf.add("junk", b"this is not an image")
    assert shelf.list() == [] and not list((tmp_path / "logos").glob("*.png"))


def test_removing_a_logo_sets_its_file_aside_rather_than_deleting_it(tmp_path, house_shelf):
    shelf = LogoShelf(house_shelf(tmp_path / "logos"))
    assert shelf.remove("house") is True
    assert shelf.list() == [] and shelf.path("house") is None
    assert (tmp_path / "logos" / "removed" / "house.png").is_file()
    assert shelf.remove("nothing") is False


def test_a_strange_id_never_reaches_the_disk(tmp_path):
    shelf = LogoShelf(tmp_path / "logos")
    assert shelf.path("../settings") is None and shelf.path("") is None and shelf.path(None) is None
