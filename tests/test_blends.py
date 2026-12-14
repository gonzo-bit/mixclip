"""The blend finder (experimental): where Shazam's answer changes from one song to the next, the DJ mixed them."""

import numpy as np

from mixclip.blends import find_blends
from mixclip.grid import bars_from_grid

BARS = bars_from_grid(np.arange(0, 600, 0.5), np.arange(0, 600, 2.0))  # 120 BPM, 2 s bars, 10 minutes


def _snips(*names):
    """One Shazam answer every 30 s; None = no match."""
    out = []
    for i, n in enumerate(names):
        artist, title = (n.split(" - ") if n else (None, None))
        out.append({"t": 30.0 * i, "artist": artist, "title": title})
    return out


def test_one_blend_where_the_song_changes():
    blends = find_blends(_snips("A - One", "A - One", "A - One", "B - Two", "B - Two"), BARS)
    assert len(blends) == 1
    b = blends[0]
    assert (b.from_song, b.to_song) == ("A - One", "B - Two")
    # the change happened between the last A snippet (60 s) and the end of the first B snippet (90 + 12 s)
    assert 60 <= b.time <= 102
    assert BARS[b.in_bar].start <= 60 and BARS[b.out_bar - 1].end >= 102


def test_the_moment_sits_on_a_bar_line():
    b = find_blends(_snips("A - One", "A - One", "B - Two", "B - Two"), BARS)[0]
    assert b.time == BARS[b.bar].start


def test_a_song_heard_once_is_not_trusted():
    # C - Three is a single match (a sample, a quick cut or a wrong answer): the blend is A -> B
    blends = find_blends(_snips("A - One", "A - One", "C - Three", "B - Two", "B - Two"), BARS)
    assert [(b.from_song, b.to_song) for b in blends] == [("A - One", "B - Two")]


def test_no_blend_into_a_song_heard_once():
    assert find_blends(_snips("A - One", "A - One", "B - Two"), BARS) == []


def test_unmatched_snippets_between_two_songs_widen_the_window():
    b = find_blends(_snips("A - One", "A - One", None, None, "B - Two", "B - Two"), BARS)[0]
    assert BARS[b.in_bar].start <= 30 and BARS[b.out_bar - 1].end >= 132


def test_the_same_song_on_both_sides_is_not_a_blend():
    assert find_blends(_snips("A - One", "A - One", None, "A - One", "A - One"), BARS) == []


def test_blends_are_marked_experimental():
    b = find_blends(_snips("A - One", "A - One", "B - Two", "B - Two"), BARS)[0]
    assert 0 < b.score <= 0.5
