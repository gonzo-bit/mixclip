import numpy as np

from mixclip.features import bar_features
from mixclip.grid import bars_from_grid
from synth import make_track, pattern, write


def test_low_band_dips_exactly_on_the_bars_without_bass(tmp_path):
    bass = pattern((8, True), (8, False), (8, True))
    audio, beats, downbeats = make_track(140, bass)
    wav = write(tmp_path / "t.wav", audio)
    feats = bar_features(wav, bars_from_grid(beats, downbeats))
    low = feats["low_db"]
    assert len(low) == 24
    with_bass, without = low[np.array(bass)], low[~np.array(bass)]
    assert without.max() < with_bass.min() - 10  # at least 10 dB lower on every bass-less bar


def test_full_band_level_is_reported_per_bar(tmp_path):
    audio, beats, downbeats = make_track(128, pattern((4, True)))
    feats = bar_features(write(tmp_path / "t.wav", audio), bars_from_grid(beats, downbeats))
    assert set(feats) >= {"low_db", "full_db", "high_db"}
    assert all(len(v) == 4 for v in feats.values())
