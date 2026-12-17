"""Health score and Remaining-Useful-Life (RUL) estimation.

Health index (0-100) = 100 minus weighted, limit-normalised deviation of each signal from the
asset's healthy baseline. RUL = days until the fitted degradation trend of the health index
crosses the failure threshold (default 40). Deliberately simple and explainable for a demo;
replace with a trained model (e.g. LSTM on NASA C-MAPSS / your plant's run-to-failure data)
behind the same function signature.
"""
from __future__ import annotations

import numpy as np

from app.ml.anomaly import LIMITS, SIGNALS

WEIGHTS = {"vibration_mm_s": 0.45, "temperature_c": 0.3, "current_a": 0.15, "pressure_bar": 0.05, "rpm": 0.05}
FAILURE_THRESHOLD = 40.0


def signal_deviation(asset_type: str, history: np.ndarray, base: np.ndarray) -> np.ndarray:
    """(T, n_signals) deviation of each signal from baseline, 1.0 == at the critical limit
    (or a 25% change for signals without a limit). Used by the health index and the digital twin."""
    limits = LIMITS.get(asset_type, {})
    dev = np.zeros_like(history, dtype=float)
    for j, sig in enumerate(SIGNALS):
        b = base[j]
        if b == 0:
            continue
        if sig in limits:
            dev[:, j] = np.clip((history[:, j] - b) / max(limits[sig][1] - b, 1e-6), 0, 1.5)
        else:
            dev[:, j] = np.clip(np.abs(history[:, j] - b) / (0.25 * abs(b)), 0, 1.5)
    return dev


def health_series(asset_type: str, history: np.ndarray, baseline_n: int = 72, base: np.ndarray | None = None) -> np.ndarray:
    base = np.median(history[:baseline_n], axis=0) if base is None else np.asarray(base)
    dev = signal_deviation(asset_type, history, base)
    penalty = dev @ np.array([WEIGHTS.get(sig, 0) for sig in SIGNALS])
    return np.clip(100 - 60 * penalty, 0, 100)


def estimate(asset_type: str, history: np.ndarray, hours_per_sample: float = 1.0, base=None) -> tuple[float, float | None]:
    """Heuristic RUL (registered as rul-model v1). Returns (current_health, rul_days or None if no degradation trend)."""
    if len(history) < 24:
        return 100.0, None
    hs = health_series(asset_type, history, base=base)
    # smooth, then fit a line to the last 7 days
    window = min(len(hs), int(24 * 7 / hours_per_sample))
    y = np.convolve(hs, np.ones(6) / 6, mode="valid")[-window:]
    current = float(np.mean(hs[-6:]))
    if current <= FAILURE_THRESHOLD:
        return round(current, 1), 0.0
    x = np.arange(len(y)) * hours_per_sample
    slope, _ = np.polyfit(x, y, 1)
    if slope >= -0.01:  # flat or improving (less than 0.24 points/day)
        return round(current, 1), None
    hours = (current - FAILURE_THRESHOLD) / -slope
    return round(current, 1), round(float(hours / 24), 1)
