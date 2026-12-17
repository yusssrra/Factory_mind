"""Remaining-useful-life models.

v1 "heuristic": linear trend of the health index extrapolated to the failure threshold (app/ml/health.py).
v2+ "gbr":      GradientBoostingRegressor on degradation features, trained on run-to-failure trajectories.

Training data: the simulator's physically-motivated failure modes run to failure (health < 40) across all asset
types with randomised onset, speed and severity - a stand-in for the plant's own run-to-failure history or public
datasets (NASA C-MAPSS, CWRU / IMS bearing data). Swap `fleet_trajectories()` for real data and nothing else changes.

Backtest metric: MAE in days on held-out trajectories, overall and in the critical window (true RUL <= 7 days),
which is where an error actually costs money.
"""
from __future__ import annotations

import numpy as np

from app.ml.anomaly import LIMITS, SIGNALS
from app.ml.health import FAILURE_THRESHOLD, estimate, health_series
from app.ml.simulator import generate

CAP_DAYS = 45.0
MODES = {
    "centrifugal_pump": ["bearing_wear", "misalignment", "cooling_fouling"],
    "induction_motor": ["bearing_wear", "misalignment", "cooling_fouling"],
    "air_compressor": ["cooling_fouling", "bearing_wear"],
    "cnc_spindle": ["bearing_wear", "cooling_fouling"],
    "conveyor": ["bearing_wear", "misalignment"],
}
FEATURES = ["health_now", "health_slope_per_day", "vib_level", "vib_slope", "temp_level", "temp_slope", "cur_level", "cur_slope"]


def _norm(asset_type: str, x: np.ndarray, j: int, base: float) -> np.ndarray:
    sig = SIGNALS[j]
    if sig in LIMITS.get(asset_type, {}):
        return (x - base) / max(LIMITS[asset_type][sig][1] - base, 1e-6)
    return (x - base) / (0.25 * abs(base) if base else 1.0)


def features(asset_type: str, window: np.ndarray, base: np.ndarray, hs: np.ndarray | None = None) -> np.ndarray:
    """window: last >= 72 hourly samples. Returns the feature vector in FEATURES order."""
    w = window[-72:]
    h = health_series(asset_type, w, base=base) if hs is None else hs[-72:]
    t = np.arange(len(w)) / 24.0
    out = [float(np.mean(h[-6:])), float(np.polyfit(t, h, 1)[0])]
    for j in (0, 1, 2):
        n = _norm(asset_type, w[:, j], j, float(base[j]))
        out += [float(np.mean(n[-6:])), float(np.polyfit(t, n, 1)[0])]
    return np.array(out)


def fleet_trajectories(n_per_mode: int, seed: int):
    """Yields (asset_type, history array) run-to-failure trajectories (plus some healthy ones)."""
    rng = np.random.default_rng(seed)
    for at, modes in MODES.items():
        for mode in modes + [None]:
            for k in range(n_per_mode if mode else max(1, n_per_mode // 3)):
                days = int(rng.integers(30, 50))
                hist = np.array([v for _, v in generate(
                    f"sim-{at}-{mode}-{k}", at, days=days, seed=int(rng.integers(0, 2**31)),
                    mode=mode, onset_frac=float(rng.uniform(0.15, 0.45)), ramp_days=float(rng.uniform(8, 20)),
                    severity=float(rng.uniform(0.8, 1.4)))])
                yield at, hist


def samples_from(asset_type: str, hist: np.ndarray, step: int = 6):
    """Labelled samples (features, true RUL days, index) from one trajectory."""
    base = np.median(hist[:72], axis=0)
    hs = health_series(asset_type, hist, base=base)
    smooth = np.convolve(hs, np.ones(6) / 6, mode="same")
    below = np.where(smooth[72:] < FAILURE_THRESHOLD)[0]
    fail_idx = int(below[0] + 72) if len(below) else None
    for i in range(96, (fail_idx or len(hist)), step):
        rul = min(CAP_DAYS, (fail_idx - i) / 24.0) if fail_idx else CAP_DAYS
        yield features(asset_type, hist[: i + 1], base, hs[: i + 1]), rul, i, base


def build_dataset(n_per_mode: int, seed: int):
    X, y, meta = [], [], []
    for at, hist in fleet_trajectories(n_per_mode, seed):
        for f, rul, i, base in samples_from(at, hist):
            X.append(f)
            y.append(rul)
            meta.append((at, hist, i, base))
    return np.array(X), np.array(y), meta


def train_gbr(n_per_mode: int = 6, seed: int = 7):
    from sklearn.ensemble import GradientBoostingRegressor

    X, y, _ = build_dataset(n_per_mode, seed)
    model = GradientBoostingRegressor(n_estimators=250, max_depth=3, learning_rate=0.05, subsample=0.8, random_state=0)
    model.fit(X, y)
    return {"kind": "gbr", "model": model, "features": FEATURES, "cap_days": CAP_DAYS}, {"train_rows": int(len(X)), "trajectories_per_mode": n_per_mode}


def heuristic_artifact():
    return {"kind": "heuristic", "failure_threshold": FAILURE_THRESHOLD}


def predict(artifact: dict, asset_type: str, history: np.ndarray, base=None) -> tuple[float, float | None]:
    """(health, rul_days | None). None means no degradation trend / beyond the model horizon."""
    if artifact.get("kind") != "gbr" or len(history) < 72:
        return estimate(asset_type, history, base=base)
    base = np.median(history[:72], axis=0) if base is None else np.asarray(base)
    f = features(asset_type, history, base)
    health = round(float(f[0]), 1)
    rul = float(np.clip(artifact["model"].predict(f.reshape(1, -1))[0], 0, artifact["cap_days"]))
    if rul >= artifact["cap_days"] * 0.75:  # healthy assets saturate near the cap -> "no degradation trend"
        return health, None
    return health, round(rul, 1)


_HOLDOUT = None


def holdout():
    global _HOLDOUT
    if _HOLDOUT is None:
        X, y, meta = build_dataset(n_per_mode=2, seed=12345)
        _HOLDOUT = (X, y, meta)
    return _HOLDOUT


def backtest(artifact: dict) -> dict:
    """MAE (days) of a RUL artifact on held-out run-to-failure trajectories."""
    X, y, meta = holdout()
    preds = []
    if artifact.get("kind") == "gbr":
        preds = np.clip(artifact["model"].predict(X), 0, CAP_DAYS)
    else:
        for at, hist, i, base in meta:
            _, r = estimate(at, hist[: i + 1], base=base)
            preds.append(CAP_DAYS if r is None else min(r, CAP_DAYS))
        preds = np.array(preds)
    err = np.abs(preds - y)
    crit = y <= 7
    return {
        "mae_days": round(float(err.mean()), 2),
        "mae_days_critical_window": round(float(err[crit].mean()), 2) if crit.any() else None,
        "within_2_days_critical": round(float((err[crit] <= 2).mean()), 3) if crit.any() else None,
        "holdout_samples": int(len(y)),
    }
