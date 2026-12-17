"""Synthetic accelerometer signals with bearing-defect impulses (for tests)."""
import numpy as np

from app.ml.bearings import orders


def fault(kind, sr=12000, rpm=2950, secs=3, seed=0, bearing="6309 C3", scale=1.0):
    """Shaft 1x + noise, plus (for a fault) impulses at the defect frequency ringing a 3.5 kHz resonance.
    Inner-race and ball impulses are amplitude-modulated at shaft speed, as they pass through the load zone."""
    rng = np.random.default_rng(seed)
    n = sr * secs
    t = np.arange(n) / sr
    fr = rpm / 60
    o = orders(bearing)
    f = {"outer_race": o["BPFO"], "inner_race": o["BPFI"], "ball": 2 * o["BSF"]}.get(kind)
    x = 0.05 * np.sin(2 * np.pi * fr * t) + rng.normal(0, 0.02, n)
    if f:
        times = np.arange(0, secs, 1 / (f * fr))
        idx = (times * sr + rng.normal(0, 2, len(times))).astype(int)
        keep = idx < n
        idx, times = idx[keep], times[keep]
        amp = np.ones(len(idx)) if kind == "outer_race" else 1 + 0.6 * np.sin(2 * np.pi * fr * times)
        imp = np.zeros(n)
        imp[idx] = amp
        k = np.arange(200) / sr
        ring = np.exp(-800 * k) * np.sin(2 * np.pi * 3500 * k)
        x = x + 0.3 * np.convolve(imp, ring)[:n]
    return x * scale
