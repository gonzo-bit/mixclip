from mixclip.drops import find_drops
from mixclip.features import bar_features
from mixclip.grid import bars_from_grid
from synth import make_track, pattern, write


def _drops(tmp_path, bpm, bass, kick=None):
    audio, beats, downbeats = make_track(bpm, bass, kick)
    bars = bars_from_grid(beats, downbeats)
    return find_drops(bars, bar_features(write(tmp_path / "t.wav", audio), bars))


def test_finds_the_drop_on_bar_33(tmp_path):
    # 16 bars groove, 16-bar breakdown, drop on bar 33 (index 32)
    drops = _drops(tmp_path, 140, pattern((16, True), (16, False), (24, True)))
    assert [d.bar for d in drops] == [32]


def test_suggests_8_bars_before_and_16_after(tmp_path):
    drop = _drops(tmp_path, 174, pattern((16, True), (16, False), (24, True)))[0]
    assert (drop.in_bar, drop.out_bar) == (24, 48)


def test_finds_a_drop_when_the_kick_keeps_going_through_the_breakdown(tmp_path):
    bass = pattern((16, True), (8, False), (16, True))
    kick = [True] * 40
    assert [d.bar for d in _drops(tmp_path, 132, bass, kick)] == [24]


def test_a_fake_drop_scores_below_the_real_one(tmp_path):
    # breakdown, bass back for ONE bar (the UKG fake-out), gone again, then the real drop
    bass = pattern((16, True), (8, False), (1, True), (3, False), (16, True))
    drops = {d.bar: d.score for d in _drops(tmp_path, 134, bass)}
    assert 28 in drops
    assert drops.get(24, 0.0) < drops[28]


def test_no_drop_in_a_steady_groove(tmp_path):
    assert _drops(tmp_path, 128, pattern((48, True))) == []


def test_two_drops_in_a_longer_run(tmp_path):
    bass = pattern((16, True), (16, False), (32, True), (16, False), (16, True))
    assert [d.bar for d in _drops(tmp_path, 140, bass)] == [32, 80]
