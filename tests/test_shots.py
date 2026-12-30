"""Camera cuts, and a frame that follows people shot by shot."""
import shutil
import subprocess

import numpy as np
import pytest

from mixclip.follow import follow_path, pan_at, to_crop_x
from mixclip.shots import cut_frames, find_cuts
from test_follow import body, samples


def scene(seed, n):
    rng = np.random.default_rng(seed)
    pic = np.kron(rng.uniform(20, 220, (6, 8)), np.ones((9, 12)))
    return np.stack([np.clip(pic + rng.normal(0, 3, pic.shape), 0, 255) for _ in range(n)])


def test_a_cut_is_found_on_the_new_shots_first_frame():
    assert cut_frames(np.concatenate([scene(1, 40), scene(2, 40), scene(3, 30)]), 30) == [40, 80]


def test_a_strobe_and_a_white_flash_are_not_cuts():
    x = scene(1, 90)
    x[30] = 255
    x[50:52] = scene(9, 2)
    x[60:75] = x[60:75] * 0.4 + 20
    assert cut_frames(x, 30) == []


def test_noise_in_the_dark_is_not_a_cut():
    assert cut_frames(np.random.default_rng(3).normal(6, 1.5, (60, 54, 96)).clip(0, 255), 30) == []


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg isn't installed")
def test_cuts_are_told_in_set_time(tmp_path):
    v = tmp_path / "v.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=2:s=320x180:r=30", "-f", "lavfi", "-i", "mandelbrot=s=320x180:r=30",
                    "-filter_complex", "[1]trim=0:2,setpts=PTS-STARTPTS[b];[0][b]concat=n=2", str(v)], check=True)
    cuts = find_cuts(v, 1, 3.5)
    assert len(cuts) == 1 and cuts[0] == pytest.approx(2, abs=0.05)
    assert find_cuts(tmp_path / "none.mp4", 0, 2) == []


def test_the_frame_jumps_with_a_camera_cut_instead_of_sliding():
    data = samples(lambda i, t: [body(0.25 if t < 6 else 0.75)])
    path = follow_path(data, 100, 112, cuts=[106.0])
    assert pan_at(path, 105.9) == pytest.approx(to_crop_x(0.25), abs=0.03)
    assert pan_at(path, 106.0) == pytest.approx(to_crop_x(0.75), abs=0.03)
    assert path[0][0] == 100 and all(b[0] > a[0] for a, b in zip(path, path[1:]))


def test_a_crowd_shot_between_two_shots_of_the_dj_sits_in_the_middle():
    data = samples(lambda i, t: [body(0.25)] if t < 4 or t >= 8 else [body(0.9, h=0.1)])
    path = follow_path(data, 100, 112, cuts=[104.0, 108.0])
    assert [round(pan_at(path, t), 1) for t in (102, 106, 110)] == [round(to_crop_x(0.25), 1), 0.5, round(to_crop_x(0.25), 1)]


def test_a_cut_to_nearly_the_same_framing_stays_one_still_frame():
    data = samples(lambda i, t: [body(0.5 if t < 6 else 0.51)])
    assert len(follow_path(data, 100, 112, cuts=[106.0])) == 1


def test_nobody_in_any_shot_is_still_nothing_to_follow_and_cuts_outside_are_ignored():
    assert follow_path(samples(lambda i, t: []), 100, 112, cuts=[105.0]) == []
    data = samples(lambda i, t: [body(0.4)])
    assert follow_path(data, 100, 112, cuts=[50.0, 100.0, 112.0, 300.0]) == follow_path(data, 100, 112)
