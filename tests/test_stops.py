"""The stop finder: the music cuts out mid-set (a rewind, a DJ stop, a cut to the next track) and comes back."""

import numpy as np

from mixclip.grid import bars_from_grid
from mixclip.stops import find_stops
from synth import SR, make_track, pattern, write

BPM = 140
BAR = 240 / BPM


def _stops(tmp_path, gaps, n_bars=48, drop_bars=()):
    """gaps: (start seconds, length seconds) cut to silence in a steady groove."""
    audio, beats, downbeats = make_track(BPM, pattern((n_bars, True)))
    for t, d in gaps:
        audio[int(t * SR) : int((t + d) * SR)] = 0.0
    bars = bars_from_grid(beats, downbeats)
    return find_stops(write(tmp_path / "t.wav", audio), bars, drop_bars=drop_bars)


def test_finds_a_one_second_stop_in_the_right_bar(tmp_path):
    t = 24 * BAR + 60 / BPM  # one beat into bar 25 (index 24)
    stops = _stops(tmp_path, [(t, 1.0)])
    assert [s.bar for s in stops] == [24]
    assert abs(stops[0].time - t) < 0.1
    assert abs(stops[0].length - 1.0) < 0.15


def test_suggests_8_bars_before_and_16_after(tmp_path):
    s = _stops(tmp_path, [(24 * BAR + 0.5, 1.0)])[0]
    assert (s.in_bar, s.out_bar) == (16, 40)


def test_ignores_short_gaps_that_are_part_of_the_track(tmp_path):
    # a 0.2 s hole at the end of every bar, the kind a producer writes into the groove
    gaps = [((b + 1) * BAR - 0.25, 0.2) for b in range(8, 40)]
    assert _stops(tmp_path, gaps) == []


def test_stutter_stops_a_bar_apart_are_one_moment(tmp_path):
    gaps = [(20 * BAR + 0.3 + k * BAR, 0.8) for k in range(3)]
    stops = _stops(tmp_path, gaps)
    assert [s.bar for s in stops] == [20]


def test_flickering_silence_counts_as_one_stop(tmp_path):
    # a scratchy stop: silence broken by tiny bursts of sound
    t0 = 24 * BAR + 0.5
    audio_gaps = [(t0 + k * 0.25, 0.2) for k in range(5)]
    stops = _stops(tmp_path, audio_gaps)
    assert [s.bar for s in stops] == [24]
    assert stops[0].length > 1.0


def test_the_silence_just_before_a_drop_belongs_to_the_drop(tmp_path):
    # 1 s of silence ending on the drop's downbeat (bar index 30) is the drop's own build, not its own moment
    assert _stops(tmp_path, [(30 * BAR - 1.0, 1.0)], drop_bars=[30]) == []
    assert [s.bar for s in _stops(tmp_path, [(30 * BAR - 1.0, 1.0)])] == [29]


def test_a_longer_deeper_stop_scores_higher(tmp_path):
    short = _stops(tmp_path, [(24 * BAR + 0.5, 0.6)])[0]
    long = _stops(tmp_path, [(24 * BAR + 0.5, 2.0)])[0]
    assert 0 < short.score < long.score <= 1


def test_no_stops_in_a_steady_groove(tmp_path):
    assert _stops(tmp_path, []) == []
