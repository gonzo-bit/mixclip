import numpy as np
import pytest

from mixclip.follow import CROP_W, follow_path, pan_at, to_crop_x

FPS = 4


def body(kx, h=0.6, score=0.8, up=0):
    return [kx - h / 4, 0.2, kx + h / 4, 0.2 + h, score, kx, up]


def samples(fn, seconds=12.0, start=100.0):
    """fn(i, t) -> the people in sample i (t seconds into the stretch)."""
    n = int(seconds * FPS)
    return {"fps": FPS, "samples": [{"t": start + i / FPS, "p": fn(i, i / FPS), "m": 0.01} for i in range(n)]}


def test_the_crop_position_puts_the_person_in_the_middle_of_the_9_16_frame():
    assert to_crop_x(0.5) == pytest.approx(0.5)
    assert to_crop_x(CROP_W / 2) == 0 and to_crop_x(1 - CROP_W / 2) == pytest.approx(1)
    assert to_crop_x(0.02) == 0 and to_crop_x(0.99) == 1


def test_a_dj_who_stays_put_gets_one_still_frame_on_them():
    rng = np.random.default_rng(1)
    data = samples(lambda i, t: [body(0.4 + rng.uniform(-0.01, 0.01))])
    path = follow_path(data, 100, 112)
    assert len(path) == 1 and path[0][0] == 100 and path[0][1] == pytest.approx(to_crop_x(0.4), abs=0.02)


def test_a_dj_who_moves_across_is_followed_with_a_few_smooth_moves():
    data = samples(lambda i, t: [body(0.3 if t < 6 else 0.7)])
    path = follow_path(data, 100, 112)
    xs = [x for _, x in path]
    assert 2 <= len(path) <= 6 and path[0][0] == 100 and path[-1][0] <= 112
    assert xs[0] == pytest.approx(to_crop_x(0.3), abs=0.03) and xs[-1] == pytest.approx(to_crop_x(0.7), abs=0.03)
    assert all(b >= a - 1e-9 for a, b in zip(xs, xs[1:]))           # never swings back the other way
    assert all(b[0] - a[0] >= 0.99 for a, b in zip(path, path[1:]))  # no keyframes crammed together


def test_far_away_people_in_a_crowd_shot_are_not_followed():
    data = samples(lambda i, t: [body(0.2, h=0.15), body(0.7, h=0.12)])
    assert follow_path(data, 100, 112) == []


def test_one_wrong_frame_does_not_move_the_camera():
    data = samples(lambda i, t: [body(0.9)] if i == 20 else [body(0.4)])
    path = follow_path(data, 100, 112)
    assert len(path) == 1 and path[0][1] == pytest.approx(to_crop_x(0.4), abs=0.02)


def test_it_stays_on_the_same_person_when_someone_else_is_briefly_bigger():
    data = samples(lambda i, t: [body(0.3, h=0.6), body(0.75, h=0.7 if 20 <= i < 24 else 0.5)])
    path = follow_path(data, 100, 112)
    assert len(path) == 1 and path[0][1] == pytest.approx(to_crop_x(0.3), abs=0.02)


def test_when_nobody_is_in_view_the_camera_holds_where_it_was():
    data = samples(lambda i, t: [body(0.6)] if t < 4 or t >= 8 else [])
    path = follow_path(data, 100, 112)
    assert len(path) == 1 and path[0][1] == pytest.approx(to_crop_x(0.6), abs=0.02)


def test_only_the_clip_window_is_used():
    data = samples(lambda i, t: [body(0.2 if t < 6 else 0.8)])
    assert follow_path(data, 107, 112)[0][1] == pytest.approx(to_crop_x(0.8), abs=0.02)


# ---- moving between keyframes: an editor's easy ease, no overshoot ----

def test_before_the_first_and_after_the_last_keyframe_the_frame_holds():
    pts = [[10.0, 0.2], [12.0, 0.8]]
    assert pan_at(pts, 5) == 0.2 and pan_at(pts, 20) == 0.8


def test_between_keyframes_it_eases_in_and_out_and_is_halfway_at_the_middle():
    pts = [[10.0, 0.2], [12.0, 0.8]]
    assert pan_at(pts, 11) == pytest.approx(0.5)
    assert pan_at(pts, 10.5) < 0.2 + 0.25 * 0.6        # starts slower than a straight line
    assert pan_at(pts, 11.5) > 0.2 + 0.75 * 0.6        # and settles gently
    xs = [pan_at(pts, t) for t in np.linspace(9, 13, 80)]
    assert min(xs) >= 0.2 and max(xs) <= 0.8            # never past either keyframe


def test_one_keyframe_is_a_still_frame():
    assert pan_at([[10.0, 0.35]], 3) == 0.35 and pan_at([[10.0, 0.35]], 30) == 0.35


def test_a_swaying_dj_with_people_coming_and_going_is_framed_calmly():
    # as at 0:38 on a real set: the DJ sways around the middle, the camera wobbles, people beside him come and go
    # (sometimes looking bigger than him) and for some looks he isn't found at all
    rng = np.random.default_rng(7)

    def look(i, t):
        ppl = []
        if rng.random() > 0.12:
            ppl.append(body(0.48 + 0.06 * np.sin(t / 2) + rng.uniform(-0.05, 0.05), h=rng.uniform(0.55, 0.95)))
        if rng.random() < 0.35:
            ppl.append(body(rng.choice([0.08, 0.12, 0.76, 0.88]), h=rng.uniform(0.45, 0.7)))
        return ppl

    data = samples(look, seconds=42)
    path = follow_path(data, 100, 142)
    assert len(path) <= 4
    assert all(abs(x - to_crop_x(0.48)) < 0.15 for _, x in path)


def test_close_following_moves_more_often_than_calm():
    # the DJ steps between two spots every three seconds
    data = samples(lambda i, t: [body(0.35 if int(t // 3) % 2 == 0 else 0.6)], seconds=40)
    calm, close = follow_path(data, 100, 140, style="calm"), follow_path(data, 100, 140, style="close")
    assert len(calm) == 1 and len(close) > 3
