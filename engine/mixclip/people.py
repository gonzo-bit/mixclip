"""Who is in the picture: one pass over the 540p review copy, a few frames a second, through a body-pose model.

Each sample keeps every person found as [x1, y1, x2, y2, score, kx, hands_up], all in fractions of the frame:
kx is the middle of their head and shoulders (what a camera operator frames on), hands_up is 1 when a wrist is above
their head. Plus "m", how much the picture changed since the last sample. Follow the DJ and the crowd finder both read
this, from the job's people.json.

The model is RTMO-m (OpenMMLab, Apache-2.0) as ONNX, run with onnxruntime on the graphics card through DirectML.
Its pre- and post-processing follow rtmlib (Tau-J, Apache-2.0): pad to a 640 square with grey 114, raw pixel values,
boxes and keypoints scaled back by the same ratio.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Callable

import numpy as np

MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "rtmo-m" / "end2end.onnx"
SIZE = 640
MIN_SCORE = 0.45
HEAD, SHOULDERS, WRISTS = [0, 1, 2, 3, 4], [5, 6], [9, 10]
KP_OK = 0.5          # a keypoint the model is sure enough about
SAME_PERSON = 0.05   # head-and-shoulders points this close (fraction of frame width) are one person found twice


def letterbox(img: np.ndarray, size: int = SIZE) -> tuple[np.ndarray, float]:
    import cv2

    h, w = img.shape[:2]
    ratio = min(size / h, size / w)
    nh, nw = int(h * ratio), int(w * ratio)
    pad = np.full((size, size, 3), 114, np.uint8)
    pad[:nh, :nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    return np.ascontiguousarray(pad.transpose(2, 0, 1)[None], dtype=np.float32), ratio


def arms_up(kp: np.ndarray, box_h: float) -> bool:
    """A wrist above the head. With the head out of view (back to the camera), a wrist well above the shoulders."""
    sh = [kp[i, 1] for i in SHOULDERS if kp[i, 2] >= KP_OK]
    wrists = [kp[i, 1] for i in WRISTS if kp[i, 2] >= 0.4]
    if not sh or not wrists:
        return False
    head = [kp[i, 1] for i in HEAD if kp[i, 2] >= KP_OK]
    line = min(head) if head else min(sh) - 0.1 * box_h
    return min(wrists) < line


def _anchor(kp: np.ndarray) -> np.ndarray | None:
    pts = [kp[i, :2] for i in HEAD + SHOULDERS if kp[i, 2] >= KP_OK]
    return np.mean(pts, axis=0) if pts else None


def people_from_outputs(dets: np.ndarray, kps: np.ndarray, ratio: float, w: int, h: int,
                        min_score: float = MIN_SCORE) -> list[list]:
    found = []
    for box, kp in zip(dets[0], kps[0]):
        if box[4] < min_score:
            continue
        b = box[:4] / ratio
        k = kp.copy()
        k[:, :2] /= ratio
        a = _anchor(k)
        kx = float(a[0]) if a is not None else float((b[0] + b[2]) / 2)
        found.append((float(box[4]), b, k, a, kx))
    found.sort(key=lambda f: -f[0])
    kept = []
    for f in found:
        if f[3] is not None and any(g[3] is not None and np.linalg.norm(f[3] - g[3]) < SAME_PERSON * w for g in kept):
            continue
        kept.append(f)
    out = []
    for score, b, k, _, kx in kept:
        x1, y1, x2, y2 = (float(np.clip(v, 0, lim)) for v, lim in zip(b, (w, h, w, h)))
        out.append([round(x1 / w, 3), round(y1 / h, 3), round(x2 / w, 3), round(y2 / h, 3), round(score, 3),
                    round(min(1.0, max(0.0, kx / w)), 3), int(arms_up(k, y2 - y1))])
    return out


class PoseModel:
    def __init__(self, path: Path = MODEL_PATH):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.log_severity_level = 3  # DirectML's "some nodes run on the processor" notice is expected
        card = [p for p in ("DmlExecutionProvider",) if p in ort.get_available_providers()]   # Windows only
        self.session = ort.InferenceSession(str(path), opts, providers=[*card, "CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name

    def __call__(self, img: np.ndarray) -> list[list]:
        x, ratio = letterbox(img)
        dets, kps = self.session.run(None, {self.input: x})
        return people_from_outputs(dets, kps, ratio, img.shape[1], img.shape[0])


def _size(video: Path) -> tuple[int, int]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                        "-of", "csv=p=0", str(video)], capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    w, h = r.stdout.strip().split(",")[:2]
    return int(w), int(h)


def scan_people(video: Path, model: Callable[[np.ndarray], list], fps: float = 4,
                on_progress: Callable[[float], None] | None = None,
                should_cancel: Callable[[], bool] | None = None, duration: float | None = None) -> dict | None:
    import cv2

    w, h = _size(video)
    proc = subprocess.Popen(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-an", "-vf", f"fps={fps}",
                             "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    samples, prev, n = [], None, 0
    try:
        while True:
            if should_cancel and should_cancel():
                return None
            raw = proc.stdout.read(w * h * 3)
            if len(raw) < w * h * 3:
                break
            img = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
            small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA)
            motion = 0.0 if prev is None else float(np.abs(small.astype(np.int16) - prev).mean() / 255)
            prev = small.astype(np.int16)
            samples.append({"t": round(n / fps, 3), "p": model(img), "m": round(motion, 4)})
            n += 1
            if on_progress and duration and n % 20 == 0:
                on_progress(min(1.0, n / fps / duration))
    finally:
        proc.stdout.close()
        proc.kill()
        proc.wait()
    return {"version": 1, "fps": fps, "width": w, "height": h, "samples": samples}


def people_json(job) -> Path:
    return job.dir / "people.json"


def load_people(job) -> dict | None:
    p = people_json(job)
    return json.loads(p.read_text()) if p.is_file() else None


def needs_scan(job) -> bool:
    """A review copy to scan, and no scan made from it yet (or one older than it)."""
    review, out = job.dir / "review.mp4", people_json(job)
    return review.is_file() and not (out.is_file() and out.stat().st_mtime >= review.stat().st_mtime)


def scan_job(job, model: Callable[[np.ndarray], list] | None = None, fps: float = 4,
             on_progress: Callable[[float], None] | None = None,
             should_cancel: Callable[[], bool] = lambda: False) -> dict | None:
    """The job's people.json, made once from its review copy; a newer review copy makes it again.
    Stopped part way (should_cancel): None, and nothing is written."""
    review, out = job.dir / "review.mp4", people_json(job)
    if not needs_scan(job):
        return json.loads(out.read_text())
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(review)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
    data = scan_people(review, model or PoseModel(), fps=fps, on_progress=on_progress, should_cancel=should_cancel,
                       duration=float(r.stdout))
    if data is None:
        return None
    tmp = out.with_suffix(".part.json")
    tmp.write_text(json.dumps(data, separators=(",", ":")))
    tmp.replace(out)
    return json.loads(out.read_text())
