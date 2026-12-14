import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mixclip.job import Job
from mixclip.people import arms_up, letterbox, people_from_outputs, scan_people, MODEL_PATH

R = 640 / 960  # a 960x540 frame shrinks by this to fit the model's 640x640 square


def person(cx, top, h, score=0.8, wrist_dy=+0.3, head=True):
    """One detection as the model returns it, in model pixels: a box and 17 COCO keypoints (x, y, confidence).
    cx, top and h are in frame pixels; wrist_dy is how far below the shoulders the wrists are, in box heights."""
    box = np.array([cx - h / 4, top, cx + h / 4, top + h, score]) * np.array([R, R, R, R, 1])
    kp = np.zeros((17, 3))
    kp[:, 0], kp[:, 1], kp[:, 2] = cx, top + h / 2, 0.1           # low confidence unless set below
    for i in range(5):                                              # nose, eyes, ears
        kp[i] = (cx + (i - 2) * 4, top + 0.1 * h, 0.9 if head else 0.05)
    kp[5], kp[6] = (cx - 20, top + 0.25 * h, 0.95), (cx + 20, top + 0.25 * h, 0.95)
    kp[9], kp[10] = (cx - 25, top + (0.25 + wrist_dy) * h, 0.9), (cx + 25, top + (0.25 + wrist_dy) * h, 0.9)
    kp[:, :2] *= R
    return box, kp


def outputs(*people):
    dets = np.stack([p[0] for p in people])[None].astype(np.float32)
    kps = np.stack([p[1] for p in people])[None].astype(np.float32)
    return dets, kps


# ---- reading the model ----

def test_a_wide_frame_is_shrunk_to_fit_and_padded_grey_below():
    img = np.full((540, 960, 3), 200, np.uint8)
    x, ratio = letterbox(img, 640)
    assert x.shape == (1, 3, 640, 640) and x.dtype == np.float32 and ratio == pytest.approx(R)
    assert x[0, 0, 359, 10] == 200 and x[0, 0, 361, 10] == 114


def test_people_come_back_in_frame_fractions_centred_on_head_and_shoulders():
    (p,) = people_from_outputs(*outputs(person(cx=480, top=100, h=300)), R, 960, 540)
    x1, y1, x2, y2, score, kx, up = p
    assert kx == pytest.approx(0.5, abs=0.01) and y1 == pytest.approx(100 / 540, abs=0.01)
    assert y2 - y1 == pytest.approx(300 / 540, abs=0.01) and score == pytest.approx(0.8) and up == 0


def test_weak_detections_are_dropped():
    assert people_from_outputs(*outputs(person(480, 100, 300, score=0.3)), R, 960, 540) == []


def test_one_person_found_twice_is_kept_once_with_the_stronger_detection():
    a = person(cx=300, top=100, h=300, score=0.6)
    b = person(cx=302, top=90, h=500, score=0.9)    # same head and shoulders, a far bigger box
    c = person(cx=700, top=100, h=300, score=0.7)   # someone else
    got = people_from_outputs(*outputs(a, b, c), R, 960, 540)
    assert sorted(round(p[4], 1) for p in got) == [0.7, 0.9]


def test_a_wrist_above_the_head_is_a_hand_up():
    box, kp = person(480, 100, 300, wrist_dy=-0.3)
    assert arms_up(kp / R, (box[3] - box[1]) / R)


def test_hands_at_the_headphones_are_not_a_hand_up():
    box, kp = person(480, 100, 300, wrist_dy=-0.1)   # above the shoulders, below the nose
    assert not arms_up(kp / R, (box[3] - box[1]) / R)


def test_with_the_back_to_the_camera_a_wrist_well_above_the_shoulders_counts():
    box, kp = person(480, 100, 300, wrist_dy=-0.2, head=False)
    assert arms_up(kp / R, (box[3] - box[1]) / R)


# ---- the scan over a whole video ----

@pytest.fixture(scope="module")
def tiny_review(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("job") / "review.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi",
                    "-i", "testsrc2=size=960x540:rate=30000/1001:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(out)], check=True)
    return out


def test_the_scan_looks_at_the_video_a_few_times_a_second_and_keeps_what_it_saw(tiny_review):
    seen = []

    def fake_model(img):
        seen.append(img.shape)
        return [[0.4, 0.1, 0.6, 0.9, 0.8, 0.5, 1]]

    got = scan_people(tiny_review, fake_model, fps=4)
    assert got["fps"] == 4 and 11 <= len(got["samples"]) <= 13 and set(seen) == {(540, 960, 3)}
    s = got["samples"][4]
    assert s["t"] == pytest.approx(1.0) and s["p"] == [[0.4, 0.1, 0.6, 0.9, 0.8, 0.5, 1]] and s["m"] > 0
    json.dumps(got)  # saved as plain JSON


def test_the_scan_can_be_stopped(tiny_review):
    got = scan_people(tiny_review, lambda img: [], fps=4, should_cancel=lambda: True)
    assert got is None


@pytest.mark.skipif(not MODEL_PATH.is_file(), reason="pose model not downloaded")
def test_the_real_model_finds_nobody_in_a_test_pattern_and_runs_on_a_real_frame(tiny_review):
    from mixclip.people import PoseModel

    model = PoseModel()
    frame = np.full((540, 960, 3), 30, np.uint8)
    assert model(frame) == []


def test_the_scan_is_saved_in_the_job_and_not_redone(tiny_review):
    from mixclip.people import scan_job

    job = Job(source=tiny_review, dir=tiny_review.parent)
    calls = []

    def model(img):
        calls.append(1)
        return []

    first = scan_job(job, model, fps=2)
    assert (job.dir / "people.json").is_file() and len(first["samples"]) >= 5
    n = len(calls)
    again = scan_job(job, model, fps=2)
    assert len(calls) == n and again == first


def test_a_scan_is_needed_only_when_there_is_a_review_copy_and_no_newer_scan(tmp_path):
    import os
    from mixclip.people import needs_scan

    job = Job(source=tmp_path / "set.mp4", dir=tmp_path)
    assert not needs_scan(job)                                   # no review copy yet
    (tmp_path / "review.mp4").write_bytes(b"x")
    assert needs_scan(job)
    (tmp_path / "people.json").write_text("{}")
    os.utime(tmp_path / "review.mp4", (1, 1))
    assert not needs_scan(job)
    os.utime(tmp_path / "review.mp4", None)
    os.utime(tmp_path / "people.json", (1, 1))
    assert needs_scan(job)                                       # the review copy was made again since


def test_a_stopped_scan_leaves_nothing_behind(tiny_review):
    from mixclip.people import scan_job

    job = Job(source=tiny_review, dir=tiny_review.parent)
    (job.dir / "people.json").unlink(missing_ok=True)   # the shared test video may have been scanned already
    assert scan_job(job, lambda img: [], fps=2, should_cancel=lambda: True) is None
    assert not list(job.dir.glob("people*.json"))


def test_analysing_a_set_scans_it_first_when_the_switch_is_on(tmp_path):
    from mixclip.__main__ import scan_if_wanted

    job = Job(source=tmp_path / "set.mp4", dir=tmp_path)
    settings, calls, said = tmp_path / "settings.json", [], []
    scanner = lambda j, **k: calls.append(j) or {"samples": [], "fps": 4}
    assert not scan_if_wanted(job, settings, scanner, said.append)          # no review copy: says so, no scan
    assert not calls and "review copy" in said[-1]
    (tmp_path / "review.mp4").write_bytes(b"x")
    assert scan_if_wanted(job, settings, scanner, said.append) and len(calls) == 1
    settings.write_text(json.dumps({"people": {"auto": False}}))
    assert not scan_if_wanted(job, settings, scanner, said.append) and len(calls) == 1
