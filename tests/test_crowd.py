import pytest

from mixclip.crowd import crowd_level, find_crowd
from mixclip.grid import Bar

FPS = 4
BARS = [Bar(index=i, start=i * 2.0, end=i * 2.0 + 2.0, bpm=120.0) for i in range(200)]  # 400 s, a bar every 2 s


def hand(up):
    return [0.4, 0.5, 0.45, 0.7, 0.7, 0.42, int(up)]


def scan(hands_at, seconds=400):
    """hands_at(t) -> how many people have a hand up at time t (plus two people without)."""
    return {"fps": FPS, "samples": [{"t": i / FPS, "p": [hand(True)] * hands_at(i / FPS) + [hand(False)] * 2, "m": 0.01}
                                    for i in range(int(seconds * FPS))]}


def test_hands_going_up_for_a_while_make_a_crowd_moment_on_the_bar():
    got = find_crowd(scan(lambda t: 3 if 200 <= t < 208 else 0), BARS, others=[])
    assert len(got) == 1
    c = got[0]
    assert 198 <= c.time <= 208 and c.time == BARS[c.bar].start and c.hands == pytest.approx(3, abs=0.6)
    assert c.in_bar == c.bar - 8 and c.out_bar == c.bar + 8 and 0 < c.score <= 1


def test_one_frame_of_hands_is_not_a_crowd_moment():
    assert find_crowd(scan(lambda t: 6 if t == 100 else 0), BARS, others=[]) == []


def test_a_crowd_peak_right_by_a_drop_is_left_to_the_drop():
    assert find_crowd(scan(lambda t: 3 if 200 <= t < 208 else 0), BARS, others=[196.0]) == []


def test_hands_up_twice_in_a_few_seconds_is_one_moment():
    got = find_crowd(scan(lambda t: 3 if 200 <= t < 206 or 214 <= t < 220 else 0), BARS, others=[])
    assert len(got) == 1


def test_far_apart_peaks_are_separate_moments_strongest_scored_highest():
    got = find_crowd(scan(lambda t: 2 if 100 <= t < 108 else 5 if 300 <= t < 308 else 0), BARS, others=[])
    assert [round(c.time / 100) for c in got] == [1, 3] and got[1].score > got[0].score


def test_the_crowd_level_of_a_clip_is_its_peak_of_hands_up():
    people = scan(lambda t: 4 if 50 <= t < 60 else 0)
    assert crowd_level(people, 40, 70) == pytest.approx(4, abs=0.1)
    assert crowd_level(people, 100, 140) == 0


def test_hands_up_after_the_music_has_ended_are_not_put_on_the_last_bar():
    # the bars stop at 400 s, the video runs on to 450 s (applause after the last track)
    got = find_crowd(scan(lambda t: 3 if 430 <= t < 438 else 0, seconds=450), BARS, others=[])
    assert got == []
