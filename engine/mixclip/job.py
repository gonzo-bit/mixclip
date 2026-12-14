"""A job = one source video plus the folder where everything MixClip makes for it lives.

The source is only ever read. Each pipeline step writes one file in the job folder; a step counts as done
when its file exists and is newer than the source, so a re-run skips finished steps.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Job:
    source: Path
    dir: Path

    @classmethod
    def for_source(cls, source: Path, job_dir: Path | None = None) -> "Job":
        source = Path(source)
        return cls(source=source, dir=Path(job_dir) if job_dir else source.with_name(f"{source.stem}.mixclip"))

    @property
    def audio_wav(self) -> Path:
        return self.dir / "audio.wav"

    @property
    def analysis_json(self) -> Path:
        return self.dir / "analysis.json"

    @property
    def review_json(self) -> Path:
        return self.dir / "review.json"

    @property
    def out_dir(self) -> Path:
        return self.dir / "out"

    def ensure(self) -> "Job":
        self.dir.mkdir(parents=True, exist_ok=True)
        return self

    def is_done(self, step_file: Path) -> bool:
        return step_file.exists() and step_file.stat().st_mtime >= self.source.stat().st_mtime
