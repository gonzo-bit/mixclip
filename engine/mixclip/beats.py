"""The real beat finder: beat_this (CPJKU, MIT) on the GPU, falling back to the CPU.

API checked against beat_this's docs on 2026-12-09: File2Beats(checkpoint_path="final0", device=..., dbn=False),
called on an audio path, returns (beats, downbeats) as numpy arrays of seconds.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from .paths import bundled_model

_model = None
_on_card = False


def checkpoint() -> str:
    return bundled_model("beat_this-final0.ckpt") or "final0"


def _load(device: str):
    from beat_this.inference import File2Beats

    return File2Beats(checkpoint_path=checkpoint(), device=device, dbn=False)


def track_beats(wav: Path) -> tuple[np.ndarray, np.ndarray]:
    """On the graphics card when there is one. A card that's too old for PyTorch, or too small for a long set, fails
    part way: the processor does it then (the same beats, slower)."""
    global _model, _on_card
    try:
        if _model is None:
            import torch

            _on_card = torch.cuda.is_available()
            _model = _load("cuda" if _on_card else "cpu")
        beats, downbeats = _model(str(wav))
    except RuntimeError as e:
        if not _on_card:
            raise
        import torch

        print(f"The graphics card couldn't find the beats ({e}); using the processor instead.", flush=True)
        _model, _on_card = None, False
        torch.cuda.empty_cache()
        _model = _load("cpu")
        beats, downbeats = _model(str(wav))
    return np.asarray(beats, dtype=float), np.asarray(downbeats, dtype=float)
