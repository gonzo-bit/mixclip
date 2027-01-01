import json
import threading
import time
from pathlib import Path

import pytest

from mixclip.api import DEFAULT_SETTINGS, ReviewApi, normalize_settings
from mixclip.export import ExportResult, ExportedClip
from mixclip.job import Job


@pytest.fixture
def job(tmp_path):
    src = tmp_path / "set.mp4"
    src.write_bytes(b"video")
    return Job.for_source(src).ensure()


def call(api, method, path, body=None):
    status, obj = api.handle(method, path, json.dumps(body).encode() if body is not None else b"")
    return status, obj


def clip(**kw):
    base = {"start": 10.0, "end": 52.0, "crop_x": 0.4, "bpm": 136.0, "type": "drop", "set_time": 24.0, "bars": 24,
            "fade": True, "loud": True}
    base.update(kw)
    return base


# ---- settings ----

def test_settings_start_from_the_defaults(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json")
    status, obj = call(api, "GET", "/api/state")
    assert status == 200 and obj["settings"] == DEFAULT_SETTINGS
    assert obj["set"]["export_folder"] == str(job.out_dir)


def test_settings_are_saved_and_survive_a_restart(job, tmp_path):
    path = tmp_path / "settings.json"
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["export"]["quality"] = "small"
    s["clips"]["before"] = 4
    assert call(ReviewApi(job, path), "PUT", "/api/settings", s)[0] == 200
    again = call(ReviewApi(job, path), "GET", "/api/state")[1]["settings"]
    assert again["export"]["quality"] == "small" and again["clips"]["before"] == 4


def test_bad_settings_are_brought_back_into_range_not_stored_as_given():
    s = normalize_settings({"export": {"lufs": 5, "quality": "ultra"}, "clips": {"before": 999, "after": -3},
                            "screen": {"show": {"drop": False, "nonsense": True}, "brand": "other"}, "evil": 1})
    assert s["export"]["lufs"] == -6.0 and s["export"]["quality"] == "high"
    assert s["clips"]["before"] == 32 and s["clips"]["after"] == 1
    assert s["screen"]["show"] == {"drop": False, "rewind": True, "blend": True, "crowd": True}
    assert "brand" not in s["screen"] and "evil" not in s        # whose set is gone: one MixClip, one look


def test_an_export_folder_must_be_a_full_path():
    assert normalize_settings({"export": {"folder": "relative\\path"}})["export"]["folder"] == ""
    assert normalize_settings({"export": {"folder": "C:\\Clips"}})["export"]["folder"] == "C:\\Clips"


# ---- decisions on disk ----

def test_decisions_are_saved_next_to_the_set(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json")
    review = {"v": 2, "saved": 1000, "m": {"drop@24.00": {"state": "kept", "inBars": 8, "outBars": 16, "cropX": 0.4}}}
    assert call(api, "PUT", "/api/review", review)[0] == 200
    assert json.loads(job.review_json.read_text())["m"]["drop@24.00"]["state"] == "kept"
    assert call(api, "GET", "/api/state")[1]["review"]["saved"] == 1000


def test_clearing_every_decision_keeps_a_backup_of_the_old_list(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json")
    call(api, "PUT", "/api/review", {"v": 2, "saved": 1, "m": {"drop@24.00": {"state": "kept"}}})
    call(api, "PUT", "/api/review", {"v": 2, "saved": 2, "m": {"drop@24.00": {"state": "new"}}})
    backups = list(job.dir.glob("review.backup-*.json"))
    assert len(backups) == 1 and "kept" in backups[0].read_text()


def test_a_review_that_is_not_a_decision_list_is_refused(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json")
    assert call(api, "PUT", "/api/review", {"hello": 1})[0] == 400
    assert not job.review_json.exists()


# ---- export ----

class FakeExporter:
    def __init__(self):
        self.calls, self.release = [], threading.Event()

    def __call__(self, src, specs, settings, out_root, on_event, should_cancel, brand=None):
        self.calls.append((src, specs, settings, out_root))
        folder = Path(out_root) / "run"
        folder.mkdir(parents=True, exist_ok=True)
        on_event({"kind": "clip", "n": 1, "total": len(specs), "name": "clip_01_drop_0-24.mp4"})
        while not self.release.wait(0.01):
            if should_cancel():
                on_event({"kind": "done", "ok": False, "cancelled": True, "folder": str(folder), "count": 0})
                return ExportResult(folder=folder, cancelled=True)
        res = ExportResult(folder=folder, encoder="h264_nvenc",
                           clips=[ExportedClip(1, specs[0], folder / "clip_01_drop_0-24.mp4", seconds=1.0)])
        on_event({"kind": "checked", "n": 1, "total": 1, "name": "clip_01_drop_0-24.mp4", "problems": [], "seconds": 1.0})
        on_event({"kind": "done", "ok": True, "cancelled": False, "folder": str(folder), "count": 1})
        return res


def wait_for(api, pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        st = call(api, "GET", "/api/export")[1]
        if pred(st):
            return st
        time.sleep(0.02)
    raise AssertionError(f"timed out; last status {st}")


def test_export_runs_in_the_background_and_reports_its_progress(job, tmp_path):
    fake = FakeExporter()
    api = ReviewApi(job, tmp_path / "settings.json", exporter=fake)
    status, obj = call(api, "POST", "/api/export", {"clips": [clip()]})
    assert status == 202
    st = wait_for(api, lambda s: s["running"] and s["n"] == 1)
    assert st["name"] == "clip_01_drop_0-24.mp4"
    assert call(api, "POST", "/api/export", {"clips": [clip()]})[0] == 409  # one export at a time
    fake.release.set()
    st = wait_for(api, lambda s: not s["running"] and s["finished"])
    assert st["ok"] and st["clips"][0]["name"] == "clip_01_drop_0-24.mp4"
    assert st["clips"][0]["n"] == 1 and st["clips"][0]["raw"] is False     # the Export page counts clips, not files
    src, specs, settings, out_root = fake.calls[0]
    assert src == job.source and out_root == job.out_dir and specs[0].crop_x == 0.4 and specs[0].bars == 24


def test_export_uses_the_chosen_folder_and_settings(job, tmp_path):
    fake = FakeExporter()
    fake.release.set()
    api = ReviewApi(job, tmp_path / "settings.json", exporter=fake)
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["export"]["folder"] = str(tmp_path / "clips")
    s["export"]["width"] = 720
    call(api, "PUT", "/api/settings", s)
    call(api, "POST", "/api/export", {"clips": [clip()]})
    wait_for(api, lambda st: st["finished"])
    _, _, settings, out_root = fake.calls[0]
    assert out_root == tmp_path / "clips" and settings.width == 720


def test_an_export_can_be_cancelled(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json", exporter=FakeExporter())
    call(api, "POST", "/api/export", {"clips": [clip()]})
    wait_for(api, lambda s: s["running"])
    assert call(api, "POST", "/api/export/cancel", {})[0] == 200
    st = wait_for(api, lambda s: s["finished"])
    assert st["cancelled"] and not st["ok"]


@pytest.mark.parametrize("bad", [
    {"clips": []},
    {"clips": [clip(start=50.0, end=10.0)]},
    {"clips": [clip(crop_x=3)]},
    {"clips": [clip(type="anything")]},
    {"clips": [clip(bpm="fast")]},
    {"nothing": 1},
])
def test_a_bad_export_request_is_refused(job, tmp_path, bad):
    fake = FakeExporter()
    api = ReviewApi(job, tmp_path / "settings.json", exporter=fake)
    assert call(api, "POST", "/api/export", bad)[0] == 400 and not fake.calls


def test_the_export_page_is_told_the_number_the_first_clip_will_get(job, tmp_path):
    api = ReviewApi(job, tmp_path / "settings.json", exporter=FakeExporter())
    assert call(api, "GET", "/api/export")[1]["next"] == {"named": 1, "plain": 1}
    job.out_dir.mkdir(parents=True, exist_ok=True)
    (job.out_dir / f"{job.source.stem} - Clip 04 - Drop.mp4").write_bytes(b"x")
    (job.out_dir / "clip_02_drop_0-24.mp4").write_bytes(b"x")
    assert call(api, "GET", "/api/export")[1]["next"] == {"named": 5, "plain": 3}


def test_open_folder_opens_the_last_export(job, tmp_path):
    opened = []
    fake = FakeExporter()
    fake.release.set()
    api = ReviewApi(job, tmp_path / "settings.json", exporter=fake, opener=opened.append)
    call(api, "POST", "/api/export", {"clips": [clip()]})
    wait_for(api, lambda s: s["finished"])
    assert call(api, "POST", "/api/open", {"what": "last"})[0] == 200
    assert opened == [job.out_dir / "run"]


def test_unknown_api_paths_are_not_found(job, tmp_path):
    assert call(ReviewApi(job, tmp_path / "s.json"), "GET", "/api/nope")[0] == 404


# ---- moving frame ----

def people_scan(job, kx_at):
    samples = [{"t": i / 4, "p": [[kx_at(i / 4) - 0.15, 0.2, kx_at(i / 4) + 0.15, 0.8, 0.8, kx_at(i / 4), 0]], "m": 0.0}
               for i in range(4 * 60)]
    (job.dir / "people.json").write_text(json.dumps({"version": 1, "fps": 4, "samples": samples}))


def test_follow_the_dj_answers_with_keyframes_for_the_clip(job, tmp_path):
    people_scan(job, lambda t: 0.3 if t < 30 else 0.7)
    status, obj = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/follow", {"start": 20.0, "end": 40.0})
    assert status == 200 and len(obj["pan"]) >= 2 and obj["pan"][0][0] == 20.0
    assert obj["pan"][0][1] < obj["pan"][-1][1]


def test_follow_the_dj_says_so_when_nobody_is_big_enough_to_follow(job, tmp_path):
    people_scan(job, lambda t: 0.5)
    (job.dir / "people.json").write_text(json.dumps({"version": 1, "fps": 4, "samples": [{"t": 1.0, "p": [], "m": 0}]}))
    status, obj = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/follow", {"start": 0.0, "end": 5.0})
    assert status == 200 and obj["pan"] == [] and "nobody" in obj["why"]


def test_follow_the_dj_needs_the_people_scan_first(job, tmp_path):
    status, obj = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/follow", {"start": 0.0, "end": 5.0})
    assert status == 409 and "people" in obj["error"]


def test_an_export_can_carry_the_clips_moves(job, tmp_path):
    got = []
    api = ReviewApi(job, tmp_path / "s.json", exporter=lambda src, specs, *a, **k: got.extend(specs) or ExportResult(folder=tmp_path))
    status, _ = call(api, "POST", "/api/export", {"clips": [clip(pan=[[12.0, 0.2], [30.0, 0.8]])]})
    for _ in range(50):
        if got:
            break
        time.sleep(0.02)
    assert status == 202 and got[0].pan == [[12.0, 0.2], [30.0, 0.8]]


@pytest.mark.parametrize("pan", [[[12.0, 1.5]], [[12.0]], "left", [[float("nan"), 0.5]], [[1.0, 0.5]] * 501])
def test_bad_moves_are_refused(job, tmp_path, pan):
    status, obj = call(ReviewApi(job, tmp_path / "s.json"), "POST", "/api/export", {"clips": [clip(pan=pan)]})
    assert status == 400


def test_the_follow_style_is_a_setting_calm_unless_set_to_close():
    assert normalize_settings({})["clips"]["follow"] == "calm"
    assert normalize_settings({"clips": {"follow": "close"}})["clips"]["follow"] == "close"
    assert normalize_settings({"clips": {"follow": "wild"}})["clips"]["follow"] == "calm"


# ---- the finished copy: the logo shelf, the set's logo and line (Part 2, reworked 2026-12-10) ----

def run_export(api, body):
    got = {}

    def fake(src, specs, settings, root, **k):
        got.update(k, settings=settings, specs=specs)
        return ExportResult(folder=root)
    api.exporter = fake
    status, _ = call(api, "POST", "/api/export", body)
    for _ in range(50):
        if got:
            break
        time.sleep(0.02)
    return status, got


DATA = Path(__file__).parent / "data"


@pytest.fixture
def shelf(tmp_path, house_shelf):
    return house_shelf(tmp_path / "logos")   # beside s.json, where ReviewApi looks


def api_with_logos(job, tmp_path):
    return ReviewApi(job, tmp_path / "s.json")


def test_a_set_never_puts_a_logo_on_its_clips_each_clip_picks_its_own(job, tmp_path, shelf):
    # no set-wide logo: each clip picks its own
    s = normalize_settings({"export": {"logo": "house"}, "screen": {"brand": "house"}})
    assert "logo" not in s["export"] and "branded" not in s["export"]
    api = api_with_logos(job, tmp_path)
    for doc in ({"logo": "house"}, {"brand": "house"}, {}):       # older saves that named one are ignored
        call(api, "PUT", "/api/review", {"v": 2, "saved": 1, "m": {}, **doc})
        status, got = run_export(api, {"clips": [clip()]})
        assert status == 202 and got["brand"].logo is None and got["specs"][0].logo is None


def test_the_sets_line_its_look_and_the_end_card_reach_the_export(job, tmp_path):
    api = api_with_logos(job, tmp_path)
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["export"].update(end_card=True)
    call(api, "PUT", "/api/settings", s)
    look = {"font": "anton", "color": "#ff0000", "back": "outline", "backColor": "#000000", "backOpacity": 0.5, "evil": 1}
    call(api, "PUT", "/api/review", {"v": 2, "saved": 1, "m": {}, "who": "NOVA · THE ROOM", "line": look,
                                     "job": str(job.dir)})
    _, got = run_export(api, {"clips": [clip()]})
    b = got["brand"]
    assert b.who == "NOVA · THE ROOM" and b.end_card is True
    assert b.line == {"font": "anton", "color": "#FF0000", "back": "outline", "backColor": "#000000", "backOpacity": 0.5,
                      "align": "center"}
    assert "job" not in json.loads(job.review_json.read_text())   # the page's set check isn't stored


def test_a_clip_can_pick_a_logo_from_the_shelf(job, tmp_path, shelf):
    api = api_with_logos(job, tmp_path)
    _, got = run_export(api, {"clips": [clip(logo="house"), clip(logo=""), clip(), clip(logo=5), clip(logo="gone")]})
    a, b, c, d, e = got["specs"]
    assert a.logo == str(api.logos.path("house"))
    assert b.logo is c.logo is d.logo is e.logo is None             # none, nothing, junk or no longer on the shelf


def test_the_line_look_falls_back_to_the_default_piece_by_piece():
    from mixclip.brand import line_style
    base = {"font": "russo", "color": "#F4EAE0", "back": "box", "backColor": "#07060A", "backOpacity": 0.88, "align": "center"}
    assert line_style({"align": "right"})["align"] == "right" and line_style({"align": "up"})["align"] == "center"
    assert line_style(None) == base
    assert line_style({"font": "comic", "color": "red", "back": "glow", "backOpacity": 7}) == {**base, "backOpacity": 1.0}


def test_the_shelf_is_listed_added_to_and_removed_from(job, tmp_path, shelf):
    import base64
    api = api_with_logos(job, tmp_path)
    assert [l["id"] for l in call(api, "GET", "/api/logos")[1]["logos"]] == ["house"]
    assert [l["id"] for l in call(api, "GET", "/api/state")[1]["logos"]] == ["house"]
    png = (DATA / "logo-square.png").read_bytes()
    status, got = call(api, "POST", "/api/logos", {"name": "NEON", "data": base64.b64encode(png).decode()})
    assert status == 200 and got["logo"]["id"] == "neon" and [l["id"] for l in got["logos"]] == ["house", "neon"]
    assert api.logo_file("neon.png") == api.logos.path("neon")
    assert api.logo_file("../s.json") is None and api.logo_file("removed/x.png") is None
    status, got = call(api, "POST", "/api/logos/remove", {"id": "neon"})
    assert status == 200 and [l["id"] for l in got["logos"]] == ["house"]
    assert call(api, "POST", "/api/logos", {"name": "x", "data": "!!"})[0] == 400
    status, got = call(api, "POST", "/api/logos", {"name": "x", "data": base64.b64encode(b"nope").decode()})
    assert status == 400 and "picture" in got["error"]


def test_the_logo_shelf_works_with_no_set_open(tmp_path):
    api = ReviewApi(None, tmp_path / "s.json")
    assert call(api, "GET", "/api/logos")[0] == 200


# ---- finding people automatically ----

class FakeScanner:
    """Stands in for people.scan_job: reports progress, waits to be released, honours a stop."""

    def __init__(self):
        self.calls, self.release, self.started = 0, threading.Event(), threading.Event()

    def __call__(self, job, on_progress=None, should_cancel=lambda: False):
        self.calls += 1
        on_progress(0.42)
        self.started.set()
        while not self.release.wait(0.01):
            if should_cancel():
                return None
        (job.dir / "people.json").write_text(json.dumps({"version": 1, "fps": 4, "samples": []}))
        return {"samples": []}


def wait_until(fn, what="condition"):
    for _ in range(300):
        if fn():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def scan_api(job, tmp_path, review_copy=True):
    if review_copy:
        (job.dir / "review.mp4").write_bytes(b"x")
    scanner = FakeScanner()
    return ReviewApi(job, tmp_path / "s.json", scanner=scanner), scanner


def test_finding_people_automatically_is_on_by_default_and_only_takes_true_or_false():
    assert normalize_settings({})["people"] == {"auto": True}
    assert normalize_settings({"people": {"auto": "yes"}})["people"] == {"auto": True}
    assert normalize_settings({"people": {"auto": False}})["people"] == {"auto": False}


def test_opening_the_screen_scans_a_set_with_no_scan_and_reports_progress(job, tmp_path):
    api, scanner = scan_api(job, tmp_path)
    assert call(api, "GET", "/api/people")[1]["state"] == "waiting"
    assert api.start_people_scan() is True
    scanner.started.wait(2)
    st = call(api, "GET", "/api/state")[1]["people"]
    assert st["state"] == "scanning" and st["fraction"] == pytest.approx(0.42)
    assert api.start_people_scan() is False                        # never two at once
    status, obj = call(api, "POST", "/api/follow", {"start": 0, "end": 10})
    assert status == 409 and "42%" in obj["error"]
    scanner.release.set()
    wait_until(lambda: call(api, "GET", "/api/people")[1]["state"] == "done", "done")
    assert scanner.calls == 1 and api.start_people_scan() is False   # nothing left to do


def test_no_scan_without_a_review_copy_or_with_the_switch_off(job, tmp_path):
    api, scanner = scan_api(job, tmp_path, review_copy=False)
    assert api.start_people_scan() is False and call(api, "GET", "/api/people")[1]["state"] == "no_review_copy"
    api, scanner = scan_api(job, tmp_path)
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["people"]["auto"] = False
    call(api, "PUT", "/api/settings", s)
    assert api.start_people_scan() is False and scanner.calls == 0
    assert call(api, "GET", "/api/people")[1]["state"] == "off"
    assert "Settings" in call(api, "POST", "/api/follow", {"start": 0, "end": 10})[1]["error"]


def test_switching_it_off_stops_the_scan_and_on_again_starts_it(job, tmp_path):
    api, scanner = scan_api(job, tmp_path)
    api.start_people_scan()
    scanner.started.wait(2)
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["people"]["auto"] = False
    call(api, "PUT", "/api/settings", s)
    wait_until(lambda: call(api, "GET", "/api/people")[1]["state"] == "off", "stopped")
    assert not (job.dir / "people.json").exists()
    scanner.started.clear()
    s["people"]["auto"] = True
    call(api, "PUT", "/api/settings", s)
    assert scanner.started.wait(2) and scanner.calls == 2


def test_a_failed_scan_says_why(job, tmp_path):
    def broken(job, **k):
        raise RuntimeError("the graphics card said no")
    (job.dir / "review.mp4").write_bytes(b"x")
    api = ReviewApi(job, tmp_path / "s.json", scanner=broken)
    api.start_people_scan()
    wait_until(lambda: call(api, "GET", "/api/people")[1]["state"] == "failed", "failed")
    assert "graphics card" in call(api, "GET", "/api/people")[1]["error"]


def test_a_clip_carries_its_own_words_and_place_to_the_export(job, tmp_path):
    api = ReviewApi(job, tmp_path / "s.json")
    _, got = run_export(api, {"clips": [clip(who="  Back to back  ", place=[0.3, 0.4]), clip(who=None), clip(who=""),
                                        clip(place=[2, -1])]})
    a, b, c, d = got["specs"]
    assert (a.who, a.place) == ("Back to back", (0.3, 0.4))
    assert b.who is None and b.place is None and c.who == ""
    assert d.place == (1.0, 0.0)                                  # kept inside the frame


def test_corner_and_size_are_settings_and_reach_the_branded_copy(job, tmp_path):
    assert normalize_settings({})["export"]["brand_corner"] == "tl" and normalize_settings({})["export"]["brand_size"] == "m"
    bad = normalize_settings({"export": {"brand_corner": "middle", "brand_size": "huge"}})["export"]
    assert (bad["brand_corner"], bad["brand_size"]) == ("tl", "m")
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    s["export"].update(brand_corner="br", brand_size="l")
    api = ReviewApi(job, tmp_path / "s.json")
    call(api, "PUT", "/api/settings", s)
    _, got = run_export(api, {"clips": [clip()]})
    assert (got["brand"].corner, got["brand"].size) == ("br", "l")


def test_the_api_says_when_it_is_working(job, tmp_path):
    # the installed engine stops by itself when no screen is open, but never in the middle of these
    api = ReviewApi(job, tmp_path / "s.json")
    assert api.busy() is False
    for part in ("status", "prep", "scan"):
        getattr(api, part)["running"] = True
        assert api.busy() is True
        getattr(api, part)["running"] = False
    assert api.busy() is False


def test_a_save_from_a_window_that_missed_a_newer_save_is_refused(job, tmp_path):
    # two windows on one set (the app window and a browser tab): the older one mustn't wipe the newer one's work
    api = ReviewApi(job, tmp_path / "s.json")
    assert call(api, "PUT", "/api/review", {"v": 2, "saved": 100, "base": 0, "m": {"a": {"state": "kept"}}})[0] == 200
    assert call(api, "PUT", "/api/review", {"v": 2, "saved": 200, "base": 100, "m": {"b": {"state": "kept"}}})[0] == 200
    status, obj = call(api, "PUT", "/api/review", {"v": 2, "saved": 300, "base": 100, "m": {"c": {"state": "kept"}}})
    assert status == 409 and obj.get("stale") is True and "another window" in obj["error"]
    on_disk = json.loads(job.review_json.read_text())
    assert set(on_disk["m"]) == {"b"} and "base" not in on_disk
    assert call(api, "PUT", "/api/review", {"v": 2, "saved": 400, "m": {"d": {}}})[0] == 200   # older pages send no base


# ---- the review copy's stamp (2027-01-01: the screen asks for the video under an address of its own) ----
def test_a_set_says_whether_it_has_a_review_copy_and_gives_it_a_stamp(job, tmp_path):
    api, _ = scan_api(job, tmp_path, review_copy=False)
    info = api.set_info()
    assert info["review_copy"] is False and info["review_stamp"] == ""
    (job.dir / "review.mp4").write_bytes(b"one")
    first = api.set_info()
    assert first["review_copy"] is True and first["review_stamp"]
    (job.dir / "review.mp4").write_bytes(b"another, longer")
    assert api.set_info()["review_stamp"] not in ("", first["review_stamp"])
