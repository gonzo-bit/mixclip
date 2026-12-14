"""Blend guesses from the sound itself."""

import numpy as np
import pytest
import soundfile as sf

from mixclip.blends import Blend, find_blends
from mixclip.changes import heard_blends, sound_changes
from mixclip.grid import bars_from_grid

BARS = bars_from_grid(np.arange(0, 600, 0.5), np.arange(0, 600, 2.0))  # 120 BPM, 2 s bars, 10 minutes


def _track(seconds, sr, chord, bass_hz, bright, rng):
    t = np.arange(int(seconds * sr)) / sr
    x = sum(np.sin(2 * np.pi * f * t) for f in chord) * 0.08 + 0.35 * np.sin(2 * np.pi * bass_hz * t)
    noise = rng.standard_normal(len(t))
    if not bright:
        noise = np.convolve(noise, np.ones(8) / 8, mode="same")
    kick = (np.sin(2 * np.pi * 2 * t) > 0.95) * np.sin(2 * np.pi * 50 * t)   # four to the floor, roughly
    sway = 1 + 0.15 * np.sin(2 * np.pi * t / 7.3)                            # so no two bars are identical
    return (x + 0.12 * noise + 0.5 * kick) * sway


@pytest.fixture(scope="module")
def two_tracks(tmp_path_factory):
    """Two different tracks, 96 s each (48 bars at 120 BPM): A minor, dark, deep bass; then C# major, bright."""
    sr, rng = 22050, np.random.default_rng(7)
    a = _track(96, sr, (220.0, 261.63, 329.63), 55.0, False, rng)
    b = _track(96, sr, (277.18, 349.23, 415.30), 82.0, True, rng)
    path = tmp_path_factory.mktemp("set") / "audio.wav"
    sf.write(path, np.stack([np.concatenate([a, b])] * 2, axis=1).astype(np.float32) * 0.5, sr)
    return path


def test_the_sound_changing_from_one_track_to_the_next_is_found(two_tracks):
    bars = bars_from_grid(np.arange(0, 192, 0.5), np.arange(0, 192, 2.0))
    found = sound_changes(two_tracks, bars)
    assert any(abs(b - 48) <= 2 for b in found), found


def test_a_set_too_short_to_compare_has_no_guesses(two_tracks):
    assert sound_changes(two_tracks, BARS[:12]) == []


def _snips(*names):
    out = []
    for i, n in enumerate(names):
        artist, title = (n.split(" - ") if n else (None, None))
        out.append({"t": 30.0 * i, "artist": artist, "title": title})
    return out


def test_a_change_shazam_also_found_confirms_that_blend_and_adds_none():
    snips = _snips("A - One", "A - One", "A - One", "B - Two", "B - Two")
    shazam = find_blends(snips, BARS)
    out = heard_blends(shazam, [shazam[0].bar + 5], BARS, snips, avoid=[])
    assert len(out) == 1 and out[0].source == "both" and out[0].score > shazam[0].score


def test_a_change_where_shazam_hears_one_song_throughout_is_dropped():
    snips = _snips("A - One", "A - One", "A - One", "A - One", "A - One", "A - One")
    assert heard_blends([], [40], BARS, snips, avoid=[]) == []      # bar 40 = 80 s, inside "One" from 0 to 162 s


def test_a_change_on_a_drop_or_stop_is_left_to_that_moment():
    assert heard_blends([], [100], BARS, [], avoid=[205.0]) == []   # bar 100 = 200 s


def test_a_change_nobody_named_becomes_a_heard_blend_with_eight_bars_each_side():
    snips = _snips("A - One", "A - One", None, None, None, None, None, None, None, None, "B - Two", "B - Two")
    out = heard_blends([], [100], BARS, snips, avoid=[])
    assert len(out) == 1
    b = out[0]
    assert isinstance(b, Blend) and b.source == "sound" and b.bar == 100 and b.time == BARS[100].start
    assert (b.in_bar, b.out_bar) == (92, 108) and b.score < 0.4
    assert (b.from_song, b.to_song) == ("", "")


def test_heard_blends_come_out_in_time_order_with_shazams():
    snips = _snips("A - One", "A - One", "A - One", "B - Two", "B - Two")
    shazam = find_blends(snips, BARS)
    out = heard_blends(shazam, [200, 150], BARS, snips, avoid=[])
    assert [b.bar for b in out] == sorted(b.bar for b in out) and len(out) == 3


def test_the_breakdown_before_a_drop_is_part_of_that_drop():
    # a drop at bar 100 (200 s) after 16 bars without bass: the change where the bass left (bar 84) is no new track
    assert heard_blends([], [84], BARS, [], avoid=[(168.0, 200.0)]) == []


def test_a_steady_track_gets_no_forced_guess(tmp_path):
    from synth import make_track, pattern, write
    audio, beats, downbeats = make_track(140, pattern((48, True)))
    wav = write(tmp_path / "steady.wav", audio)
    assert sound_changes(wav, bars_from_grid(beats, downbeats)) == []
