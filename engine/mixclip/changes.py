"""Blend guesses from the sound itself.

Every bar gets three measurements: its harmony (chroma), its sound (MFCC, the timbre) and its bass. Where the 8 bars
after a bar differ most from the 8 bars before it, the music probably moved to another track. Each set is ranked
against itself: the top 15% of those differences, at least 24 bars apart, and the sound must really change
(a steady stretch never gives a forced guess).

Chosen 2026-12-10 by trying 27 versions on a real 66-minute set against Shazam's 21 song changes: this one found 13 of them, with 22 guesses, and Shazam contradicted only one. Nobody has
listened to the guesses yet, so they stay guesses: score 0.3, labelled as heard on the screen.

Then, with Shazam's answers:
  * a guess near a blend Shazam found confirms it (source "both", a little higher score) and adds nothing;
  * a guess where Shazam names the same song, twice or more, either side is dropped (a breakdown, not a new track);
  * a guess on a drop or a stop, or in the breakdown before a drop, is left to that moment;
  * the rest are new blends (source "sound"): 8 bars before to 8 bars after.
The sound is read in one-minute pieces, so a whole set never sits in memory.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import soundfile as sf

from .blends import SNIPPET_S, Blend, trusted_runs
from .grid import Bar

SR = 11025          # plenty for harmony, timbre and bass, and quick
HOP = 512
W = 8               # bars compared either side
PCT = 85            # the top 15% of changes
GAP = 24            # bars between two guesses
AVOID_S = 12.0      # a guess this close to a drop or stop belongs to that moment
NEAR_SHAZAM_S = 45.0
SPAN = 8            # a heard blend's clip: this many bars either side
SCORE = 0.3
MIN_TIMBRE = 15.0   # the sound itself must change this much (raw MFCC distance): a real set's guesses 23-127, steady 3.5
CONFIRMED = 0.5


def _frame_features(wav: Path) -> tuple[np.ndarray, np.ndarray]:
    """(frame times, features per frame: 12 chroma, 12 MFCC without the first, bass) for the whole WAV."""
    import librosa

    times, feats = [], []
    with sf.SoundFile(str(wav)) as f:
        block = f.samplerate * 60
        at = 0.0
        while True:
            x = f.read(block, dtype="float32", always_2d=True)
            if not len(x):
                break
            y = librosa.resample(x.mean(axis=1), orig_sr=f.samplerate, target_sr=SR)
            if len(y) >= 2048:
                chroma = librosa.feature.chroma_stft(y=y, sr=SR, hop_length=HOP)
                mfcc = librosa.feature.mfcc(y=y, sr=SR, hop_length=HOP, n_mfcc=13)[1:]
                S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP))
                freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
                bass = np.log1p(S[(freqs >= 30) & (freqs < 150)].sum(0))[None, :]
                n = min(chroma.shape[1], mfcc.shape[1], bass.shape[1])
                feats.append(np.vstack([chroma[:, :n], mfcc[:, :n], bass[:, :n]]).T)
                times.append(at + np.arange(n) * HOP / SR)
            at += len(x) / f.samplerate
    if not feats:
        return np.zeros(0), np.zeros((0, 25))
    return np.concatenate(times), np.vstack(feats)


def _z(a: np.ndarray) -> np.ndarray:
    return (a - a.mean(0)) / (a.std(0) + 1e-9)


def sound_changes(wav: Path, bars: list[Bar]) -> list[int]:
    """Bars where the music most likely moves to another track, in order."""
    if len(bars) < 2 * W + 2:
        return []
    times, frames = _frame_features(wav)
    if not len(frames):
        return []
    idx = np.searchsorted(times, [b.start for b in bars] + [bars[-1].end])
    per_bar = np.array([frames[a:max(b, a + 1)].mean(0) if a < len(frames) else frames[-1]
                        for a, b in zip(idx[:-1], idx[1:])])
    feat = np.hstack([_z(per_bar[:, :12]), _z(per_bar[:, 12:24]), _z(per_bar[:, 24:])])
    nov = np.zeros(len(feat))
    for i in range(W, len(feat) - W):
        nov[i] = np.linalg.norm(feat[i - W:i].mean(0) - feat[i:i + W].mean(0)) / np.sqrt(feat.shape[1])
    live = nov[nov > 0]
    if not len(live):
        return []
    thr = np.percentile(live, PCT)
    picked: list[int] = []
    for i in np.argsort(-nov):
        if nov[i] < thr:
            break
        if all(abs(i - p) >= GAP for p in picked):
            picked.append(int(i))
    # ranked within the set, so a steady stretch would still have a "biggest" change: it must be a real one too
    timbre = per_bar[:, 12:24]
    return sorted(i for i in picked
                  if np.linalg.norm(timbre[i - W:i].mean(0) - timbre[i:i + W].mean(0)) >= MIN_TIMBRE)


def heard_blends(shazam: list[Blend], changes: list[int], bars: list[Bar], snippets: list[dict],
                 avoid: list) -> list[Blend]:
    """Shazam's blends, with the sound's guesses added or confirming them (see the module notes). `avoid` holds
    drop and stop times (a guess within AVOID_S of one is left to it) and (from, to) stretches, such as the
    breakdown before a drop, where a change of sound is part of that moment."""
    spans = [(a - AVOID_S, a + AVOID_S) if isinstance(a, (int, float)) else (a[0] - AVOID_S, a[1] + AVOID_S) for a in avoid]
    out = list(shazam)
    runs = [(r["first"], r["last"] + SNIPPET_S) for r in trusted_runs(snippets)]
    for c in changes:
        if not 0 <= c < len(bars):
            continue
        t = bars[c].start
        near = [i for i, b in enumerate(out) if b.source != "sound" and abs(b.time - t) <= NEAR_SHAZAM_S]
        if near:
            i = near[0]
            out[i] = replace(out[i], source="both", score=max(out[i].score, CONFIRMED))
            continue
        if any(lo <= t - 40 and t + 40 <= hi for lo, hi in runs):
            continue
        if any(lo < t < hi for lo, hi in spans):
            continue
        out.append(Blend(bar=c, time=t, bpm=bars[c].bpm, score=SCORE, in_bar=max(0, c - SPAN),
                         out_bar=min(len(bars), c + SPAN), from_song="", to_song="", source="sound"))
    return sorted(out, key=lambda b: b.time)
