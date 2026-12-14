import numpy as np
import pytest

from mixclip.grid import bars_from_grid, normalize_tempo


def grid(bpm: float, n_bars: int, start: float = 1.0):
    """A perfect 4/4 grid: (beats, downbeats) in seconds."""
    beat = 60.0 / bpm
    beats = start + beat * np.arange(n_bars * 4 + 1)
    return beats, beats[::4]


def test_bars_span_downbeat_to_downbeat_with_their_tempo():
    beats, downbeats = grid(140, 8)
    bars = bars_from_grid(beats, downbeats)
    assert len(bars) == 8
    assert bars[0].start == pytest.approx(1.0)
    assert bars[0].end == pytest.approx(1.0 + 4 * 60 / 140)
    assert all(b.bpm == pytest.approx(140) for b in bars)


def test_house_at_128_is_left_alone():
    beats, downbeats = grid(128, 32)
    b2, d2, flags = normalize_tempo(beats, downbeats)
    assert np.allclose(b2, beats) and np.allclose(d2, downbeats)
    assert not any(flags)


def test_dnb_read_at_half_speed_is_doubled_back_to_174():
    true_beats, true_downbeats = grid(174, 32)
    # A tracker hearing half time sees every other beat, and a "bar" of 4 of those = 2 real bars.
    half_beats, half_downbeats = true_beats[::2], true_beats[::8]
    b2, d2, flags = normalize_tempo(half_beats, half_downbeats)
    assert np.allclose(b2, true_beats, atol=1e-6)
    assert np.allclose(d2, true_downbeats, atol=1e-6)
    assert all(b.bpm == pytest.approx(174) for b in bars_from_grid(b2, d2))
    assert not any(flags)


def test_double_time_is_halved():
    true_beats, true_downbeats = grid(140, 32)
    double_beats = np.sort(np.concatenate([true_beats, (true_beats[:-1] + true_beats[1:]) / 2]))
    double_downbeats = true_beats[::2]  # a "bar" of 4 double-time beats = half a real bar
    b2, d2, flags = normalize_tempo(double_beats, double_downbeats)
    assert np.allclose(b2, true_beats, atol=1e-6)
    assert np.allclose(d2, true_downbeats, atol=1e-6)
    assert not any(flags)


def test_tempo_with_no_fix_in_range_is_flagged_not_changed():
    beats, downbeats = grid(100, 32)  # x2 = 200, /2 = 50: neither fits 120-180
    b2, d2, flags = normalize_tempo(beats, downbeats)
    assert np.allclose(b2, beats) and np.allclose(d2, downbeats)
    assert all(flags)


def test_only_the_half_time_section_is_fixed_in_a_mix():
    house_b, house_d = grid(128, 16, start=1.0)
    t = house_b[-1]
    dnb_true_b, dnb_true_d = grid(174, 32, start=t)
    beats = np.concatenate([house_b, dnb_true_b[::2][1:]])
    downbeats = np.concatenate([house_d, dnb_true_d[::2][1:]])
    b2, d2, _ = normalize_tempo(beats, downbeats)
    bpms = [round(b.bpm) for b in bars_from_grid(b2, d2)]
    assert bpms[:16] == [128] * 16
    assert bpms[16:] == [174] * 32


# ---- cleaning the tracker's grid: every bar four real beats ----
from mixclip.grid import clean_beats, regular_downbeats  # noqa: E402


def beats_per_bar(beats, downbeats):
    return [int(((beats >= s - 1e-6) & (beats < e - 1e-6)).sum()) for s, e in zip(downbeats[:-1], downbeats[1:])]


def test_stray_bar_starts_do_not_split_bars():
    beats, downbeats = grid(140, 32)
    stray = beats[[4 * k + 2 for k in (5, 6, 7, 20)]] + [beats[4 * 12 + 1]]  # the tracker's extra "bar starts"
    noisy = np.sort(np.concatenate([downbeats, stray]))
    assert np.allclose(regular_downbeats(beats, noisy), downbeats)


def test_missed_bar_starts_are_filled_in():
    beats, downbeats = grid(140, 32)
    noisy = np.delete(downbeats, [3, 4, 10, 25])
    assert np.allclose(regular_downbeats(beats, noisy), downbeats)


def test_a_real_shift_in_the_bar_lines_is_followed():
    # after a transition the tracker locks onto bar lines one beat later, and stays there
    beats, _ = grid(140, 32)
    detected = np.concatenate([beats[0:64:4], beats[65::4]])
    out = regular_downbeats(beats, detected)
    assert np.allclose(out[:16], beats[0:64:4])
    assert np.allclose(out[-8:], beats[65::4][-8:])
    counts = beats_per_bar(beats, out)
    assert sum(c != 4 for c in counts) == 1  # one odd bar at the switch, every other bar four beats


def test_a_clean_grid_is_left_alone():
    beats, downbeats = grid(174, 32)
    assert np.allclose(clean_beats(beats), beats)
    assert np.allclose(regular_downbeats(beats, downbeats), downbeats)


def test_an_extra_beat_is_removed():
    beats, _ = grid(140, 16)
    extra = np.sort(np.append(beats, beats[20] + 0.12))
    assert np.allclose(clean_beats(extra), beats)


def test_a_missed_beat_is_filled_in():
    beats, _ = grid(140, 16)
    assert np.allclose(clean_beats(np.delete(beats, [20, 41])), beats)


def test_a_tempo_change_is_not_treated_as_an_error():
    a = 1.0 + (60 / 128) * np.arange(64)
    b = a[-1] + (60 / 140) * np.arange(1, 65)
    beats = np.concatenate([a, b])
    assert np.allclose(clean_beats(beats), beats)


def test_a_long_stretch_with_no_beats_gets_beats_at_the_tempo():
    # a breakdown the tracker hears no beats in, and the beats after it land a little off the old count
    beats, _ = grid(140, 32)
    after = beats[70:] + 0.18
    holey = np.concatenate([beats[:40], after])
    out = clean_beats(holey)
    gaps = np.diff(out)
    assert gaps.max() / gaps.min() < 1.1
    assert len(out) == len(beats)


def test_a_swung_stretch_with_a_beat_on_every_hit_is_cleaned():
    # for 40 beats the tracker also marks the swung hit just before each beat (0.34 s + 0.10 s instead of 0.44 s)
    beats, _ = grid(140, 64)
    hits = beats[60:100] - 0.1
    noisy = np.sort(np.concatenate([beats, hits]))
    assert np.allclose(clean_beats(noisy), beats)
