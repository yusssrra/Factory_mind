"""Bearing-diagnosis features from a vibration (or audio) waveform, normalised by bearing defect orders so a model
trained on one bearing/speed (e.g. CWRU 6205 @ 1730-1797 rpm) transfers to another (e.g. a 6309 @ 2950 rpm).

Features (all dimensionless):
  time domain   - kurtosis, crest factor, skewness (all scale-free)
  envelope      - envelope spectrum (resonance band demodulated) amplitude at 1-3 x {BPFO, BPFI, 2xBSF, FTF, shaft},
                  each as log(peak / median envelope level); plus spectral kurtosis of the band
"""
from __future__ import annotations

import numpy as np
from scipy import signal as sps
from scipy.stats import kurtosis, skew

from app.ml.bearings import orders as bearing_orders

CLASSES = ["normal", "inner_race", "outer_race", "ball"]
FEATURES = (["kurtosis", "crest", "skew", "band_kurtosis"] +
            [f"{k}_{h}x" for k in ("BPFO", "BPFI", "BSF2", "FTF", "SHAFT") for h in (1, 2, 3)])


def _peak(freqs: np.ndarray, spec: np.ndarray, f: float, tol: float = 0.04) -> float:
    m = (freqs >= f * (1 - tol)) & (freqs <= f * (1 + tol))
    return float(spec[m].max()) if m.any() else 0.0


def extract(x: np.ndarray, sr: int, rpm: float, bearing: str | None) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    x = x - x.mean()
    rms = float(np.sqrt(np.mean(x ** 2))) or 1e-12
    nyq = sr / 2
    lo, hi = min(2000, nyq * 0.3), min(8000, nyq * 0.9)
    sos = sps.butter(4, [lo, hi], btype="bandpass", fs=sr, output="sos")
    band = sps.sosfiltfilt(sos, x)
    env = np.abs(sps.hilbert(band))
    env -= env.mean()
    f, p = sps.welch(env, sr, nperseg=min(len(env), 8192))
    level = float(np.median(p[(f > 5) & (f < 500)])) or 1e-20
    fr = rpm / 60
    o = bearing_orders(bearing)
    base = {"BPFO": o["BPFO"], "BPFI": o["BPFI"], "BSF2": 2 * o["BSF"], "FTF": o["FTF"], "SHAFT": 1.0}
    # every feature is scale-free (no absolute RMS), so sensor sensitivity, gain and units (g, m/s², mV, audio
    # full-scale) don't matter - a model trained on CWRU accelerometers in g can be applied to other sensors
    # (an absolute-level feature scored ~6 points higher on CWRU but does not transfer between sensors - rejected)
    feats = [float(kurtosis(x, fisher=False)), float(np.max(np.abs(x)) / rms), float(skew(x)),
             float(kurtosis(band, fisher=False))]
    for k in ("BPFO", "BPFI", "BSF2", "FTF", "SHAFT"):
        for h in (1, 2, 3):
            feats.append(float(np.log1p(_peak(f, p, h * base[k] * fr) / level)))
    return np.array(feats)


def segments(x: np.ndarray, sr: int, seconds: float = 1.0) -> list[np.ndarray]:
    n = int(sr * seconds)
    return [x[i:i + n] for i in range(0, len(x) - n + 1, n)]
