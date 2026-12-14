"""The sets MixClip knows (mixclip\\sets.json, kept out of git): each video, its job folder, and the last one open.
Forgetting a set only takes it off this list; its video and job folder are never touched."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

from . import files
from .job import Job


class SetList:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()   # held over each read, change and write: two requests at once can't undo each other

    def _load(self, changing: bool = False) -> dict:
        try:
            d = files.read_json(self.path)
            if isinstance(d, dict) and isinstance(d.get("sets"), list):
                return d
            damaged = d is not None
        except ValueError:
            damaged = True
        if damaged and changing:         # about to be written over: what's left of it is kept
            files.copy_aside(self.path, "damaged")
        return {"sets": [], "last": ""}

    def _save(self, d: dict) -> None:
        files.write_text(self.path, json.dumps(d, indent=1, ensure_ascii=False))

    def all(self) -> list[dict]:
        return [s for s in self._load()["sets"] if isinstance(s, dict) and s.get("source") and s.get("job")]

    def job(self, job_dir) -> Job | None:
        for s in self.all():
            if Path(s["job"]) == Path(job_dir):
                return Job(source=Path(s["source"]), dir=Path(s["job"]))
        return None

    def clash(self, source: Path) -> Path | None:
        """Another video on the list whose set folder this one would share (night.mp4 and night.mov side by side)."""
        job = Job.for_source(Path(source))
        for s in self._load()["sets"]:
            if Path(s.get("job", "")) == job.dir and Path(s.get("source", "")) != job.source:
                return Path(s["source"])
        return None

    def add(self, source: Path) -> Job:
        other = self.clash(source)
        if other is not None:
            raise ValueError(f"{other.name} already uses this set's folder: rename one of the two videos first")
        job = Job.for_source(Path(source))
        with self.lock:
            d = self._load(changing=True)
            if not any(Path(s.get("source", "")) == job.source for s in d["sets"]):
                d["sets"].append({"name": job.source.stem, "source": str(job.source), "job": str(job.dir),
                                  "added": datetime.now().isoformat(timespec="seconds")})
                self._save(d)
        return job

    def forget(self, job_dir) -> None:
        with self.lock:
            d = self._load(changing=True)
            d["sets"] = [s for s in d["sets"] if Path(s.get("job", "")) != Path(job_dir)]
            if d.get("last") and Path(d["last"]) == Path(job_dir):
                d["last"] = ""
            self._save(d)

    def set_last(self, job: Job) -> None:
        with self.lock:
            d = self._load(changing=True)
            d["last"] = str(job.dir)
            self._save(d)

    def last(self) -> Job | None:
        last = self._load().get("last")
        return self.job(last) if last else None
