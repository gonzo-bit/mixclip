"""Command line:
  python -m mixclip add <video>         get a set ready to clip (every step, skipping what's done), and remember it
  python -m mixclip review [<video>]    the review screen at http://127.0.0.1:8795: the last set, or this video
                                        (added and got ready in the background if it's new)
  python -m mixclip analyse <video> [--job DIR] [--to SECONDS]
  python -m mixclip people <video> [--job DIR]   (who is in the picture, for Follow the DJ and crowd moments)
  python -m mixclip mcp                 the connector an AI model uses (started by the AI app, not by hand)"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from .analyse import analyse
from .ingest import extract_audio
from .job import Job
from .paths import ROOT, bring_over, data_dir, say_running, use_bundled, use_mac_ffmpeg


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mixclip")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyse", help="find the moments in a set")
    a.add_argument("video", type=Path)
    a.add_argument("--job", type=Path, default=None, help="job folder (default: next to the video)")
    a.add_argument("--to", type=float, default=None, help="only use the first N seconds")
    ad = sub.add_parser("add", help="get a set ready to clip and remember it")
    ad.add_argument("video", type=Path)
    r = sub.add_parser("review", help="open the review screen (the last set, or this video)")
    r.add_argument("video", type=Path, nargs="?")
    r.add_argument("--job", type=Path, default=None, help="job folder (default: next to the video)")
    r.add_argument("--port", type=int, default=8795)
    r.add_argument("--quit-when-idle", action="store_true",
                   help="stop by itself ~10 minutes after the screen closes (the installed app, which has no window)")
    pp = sub.add_parser("people", help="find the people in the review copy (Follow the DJ, crowd moments)")
    pp.add_argument("video", type=Path)
    pp.add_argument("--job", type=Path, default=None, help="job folder (default: next to the video)")
    sub.add_parser("mcp", help="the connector for AI models (started by the AI app)")
    args = p.parse_args(argv)
    say_running()
    use_mac_ffmpeg()
    use_bundled()
    bring_over()
    settings, sets = data_dir() / "settings.json", data_dir() / "sets.json"

    if args.cmd == "mcp":
        from .mcp import serve

        return serve(data_dir())
    if args.cmd == "add":
        return add(args.video, sets, settings)
    if args.cmd == "review":
        return review(args.video, args.port, job_dir=args.job, quit_idle=args.quit_when_idle)
    if args.cmd == "people":
        return people(Job.for_source(args.video, args.job))

    job = Job.for_source(args.video, args.job).ensure()
    t0 = time.time()
    print(f"Job folder: {job.dir}")
    extract_audio(job, to_seconds=args.to)
    print(f"Audio ready ({time.time() - t0:.0f} s)")
    scan_if_wanted(job, settings)
    result = analyse(job)
    print(f"Analysed {len(result['bars'])} bars in {time.time() - t0:.0f} s; {len(result['moments'])} moments:\n")
    sys.stdout.write((job.dir / "moments.txt").read_text())
    return 0


def add(video: Path, sets_path: Path, settings_path: Path, preparer=None, space=None) -> int:
    """Check the video, remember it, and run every step to get it ready, printing how each one goes."""
    import json
    import shutil

    from .api import check_video, normalize_settings
    from .prepare import prepare
    from .sets import SetList

    video, problem = check_video(str(video), space or (lambda folder: shutil.disk_usage(folder).free))
    if problem:
        print(f"Can't add it: {problem}.")
        return 1
    sets = SetList(sets_path)
    job = sets.add(video)
    sets.set_last(job)
    try:
        settings = normalize_settings(json.loads(Path(settings_path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        settings = normalize_settings({})
    print(f"Getting {video.stem} ready. Its files go in {job.dir}")
    shown: dict[str, int] = {}

    def event(e: dict) -> None:
        if e["kind"] == "step":
            tenth = int(e["fraction"] * 10) if e["state"] == "running" else -1
            key = f"{e['name']}:{e['state']}:{tenth}"
            if key in shown:
                return
            shown[key] = 1
            if e["state"] == "running":
                print(f"  {e['label']}... {tenth * 10}%", flush=True)
            else:
                print(f"  {e['label']}: {e['state']}{' (' + e['error'] + ')' if e.get('error') else ''}", flush=True)
        elif e["kind"] == "done":
            for w in e.get("warnings", []):
                print(f"  Note: {w}")
            print("Ready: open MixClip and pick it on the Sets page." if e["ok"] else
                  "Stopped." if e["cancelled"] else f"Couldn't finish: {e['error']}")

    res = (preparer or prepare)(job, settings, on_event=event, should_cancel=lambda: False)
    return 0 if res.get("ok") else 1


def scan_if_wanted(job: Job, settings_path: Path, scanner=None, say=print) -> bool:
    """With Find people automatically on, scan the set before its moments are found, so crowd moments are in."""
    import json

    from .api import normalize_settings
    from .people import needs_scan, scan_job

    try:
        auto = normalize_settings(json.loads(Path(settings_path).read_text(encoding="utf-8")))["people"]["auto"]
    except (OSError, ValueError):
        auto = True
    if not auto:
        return False
    if not (job.dir / "review.mp4").is_file():
        say("No review copy yet, so no people scan: Follow the DJ and crowd moments need one.")
        return False
    if not needs_scan(job):
        return False
    say("Finding the people in the set (Follow the DJ, crowd moments)...")
    shown = set()

    def progress(f: float) -> None:
        if int(f * 10) not in shown:
            shown.add(int(f * 10))
            say(f"  {int(f * 10) * 10}%")

    (scanner or scan_job)(job, on_progress=progress)
    return True


def people(job: Job) -> int:
    from .people import scan_job

    if not (job.dir / "review.mp4").is_file():
        print(f"No review copy in {job.dir}: make it first.")
        return 1
    t0 = time.time()
    shown = set()

    def progress(f: float) -> None:
        if int(f * 10) not in shown:
            shown.add(int(f * 10))
            print(f"  {int(f * 10) * 10}%", flush=True)

    data = scan_job(job, on_progress=progress)
    n = len(data["samples"])
    print(f"People found in {n} frames ({n / data['fps'] / 60:.0f} min of video) in {time.time() - t0:.0f} s")
    return 0


def review(video: Path | None, port: int, job_dir: Path | None = None, quit_idle: bool = False) -> int:
    from .api import ReviewApi
    from .serve import make_server, quit_when_idle

    api = ReviewApi(Job.for_source(video, job_dir) if video and job_dir else None, data_dir() / "settings.json",
                    sets_path=data_dir() / "sets.json")
    try:
        srv = make_server(ROOT / "ui", {}, port=port, api=api)
    except OSError:
        print(f"MixClip is already running (port {port} is in use): open http://localhost:{port} in your browser.")
        return 1
    if video and not job_dir:          # a video dropped on the launcher: add it (or open it, if it's known)
        status, obj = api.add_set({"video": str(video)})
        print(f"Opening {Path(video).stem}; anything it still needs is being made in the background (see Sets)."
              if status == 200 else f"Can't open {video}: {obj['error']}.")
    elif api.job is None:
        print("No set open yet: add one on the Sets page.")
    elif api.start_people_scan():
        print("Finding the people in this set in the background (Follow the DJ); Settings shows how far it is.")
    if quit_idle:
        quit_when_idle(srv, idle=float(os.environ.get("MIXCLIP_IDLE", 600)), every=5)   # seconds; shorter only for testing
    print(f"Review screen: http://127.0.0.1:{port}  (Ctrl+C to stop)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
