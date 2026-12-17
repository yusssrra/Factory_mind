"""Explainable anomaly detection for rotating equipment.

Three layers, cheapest and most explainable first:
  1. Standards-based limits  - ISO 10816-3 vibration zones and OEM temperature limits per asset type.
  2. Statistical drift       - robust z-score of the recent window vs the asset's own healthy baseline.
  3. Multivariate outliers   - IsolationForest on all signals together (catches odd combinations,
                               e.g. current up while flow/pressure down).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SIGNALS = ["vibration_mm_s", "temperature_c", "current_a", "pressure_bar", "rpm"]

SIGNAL_LABELS = {
    "vibration_mm_s": "Vibration (mm/s RMS)",
    "temperature_c": "Bearing temperature (°C)",
    "current_a": "Motor current (A)",
    "pressure_bar": "Pressure (bar)",
    "rpm": "Speed (rpm)",
}

# (warning, critical) absolute limits. Vibration follows ISO 10816-3 group 2 rigid foundation
# (zone B/C = 2.8 mm/s, zone C/D = 4.5 mm/s). Temperatures are typical OEM bearing limits.
LIMITS: dict[str, dict[str, tuple[float, float]]] = {
    "centrifugal_pump": {"vibration_mm_s": (2.8, 4.5), "temperature_c": (75, 90)},
    "induction_motor": {"vibration_mm_s": (2.8, 4.5), "temperature_c": (80, 95)},
    "air_compressor": {"vibration_mm_s": (4.5, 7.1), "temperature_c": (95, 110)},
    "cnc_spindle": {"vibration_mm_s": (1.8, 2.8), "temperature_c": (45, 55)},
    "conveyor": {"vibration_mm_s": (4.5, 7.1), "temperature_c": (70, 85)},
}


@dataclass
class Finding:
    signal: str
    severity: str  # info | warning | critical
    score: float  # 0..1
    method: str  # limit | drift | multivariate
    value: float | None
    baseline: float | None
    message: str


def fit_baseline(base: np.ndarray) -> dict:
    """Per-asset healthy reference: robust location/scale per signal + multivariate IsolationForest.
    This dict is what the model registry versions as the anomaly model for one asset."""
    med = np.median(base, axis=0)
    mad = np.median(np.abs(base - med), axis=0) * 1.4826
    std = np.std(base, axis=0)
    mad = np.where(mad > 0, mad, np.where(std > 0, std, 1e-6))
    entry = {"median": med.tolist(), "mad": mad.tolist(), "n": int(len(base)), "reference": base.tolist(), "iso": None, "active": []}
    try:
        from sklearn.ensemble import IsolationForest

        active = [j for j in range(base.shape[1]) if np.std(base[:, j]) > 0]
        if active and len(base) >= 30:
            entry["iso"] = IsolationForest(n_estimators=100, contamination=0.02, random_state=0).fit(base[:, active])
            entry["active"] = active
    except ImportError:  # pragma: no cover
        pass
    return entry


def detect(
    asset_type: str,
    history: np.ndarray,
    baseline_n: int = 72,
    recent_n: int = 6,
    model: dict | None = None,
) -> list[Finding]:
    """history: array shape (T, len(SIGNALS)) in time order. Returns findings, most severe first.
    `model`: per-asset entry from the production anomaly model (registry). Without it, the baseline
    is fitted on the oldest `baseline_n` samples of the history (cold start)."""
    findings: list[Finding] = []
    if history.ndim != 2 or len(history) < recent_n + (0 if model else 10):
        return findings
    if model is None:
        model = fit_baseline(history[: max(baseline_n, 10)])
    med, mad = np.asarray(model["median"]), np.asarray(model["mad"])
    recent = history[-recent_n:]
    limits = LIMITS.get(asset_type, {})

    for j, sig in enumerate(SIGNALS):
        cur = float(np.mean(recent[:, j]))
        b = float(med[j])
        if cur == 0 and b == 0:
            continue  # signal not instrumented on this asset
        label = SIGNAL_LABELS[sig]

        # 1. absolute limits
        if sig in limits:
            warn, crit = limits[sig]
            if cur >= crit:
                findings.append(Finding(sig, "critical", min(1.0, cur / crit * 0.9), "limit", cur, b,
                                        f"{label} {cur:.2f} exceeds critical limit {crit} (baseline {b:.2f})"))
                continue
            if cur >= warn:
                findings.append(Finding(sig, "warning", 0.5 + 0.4 * (cur - warn) / (crit - warn), "limit", cur, b,
                                        f"{label} {cur:.2f} above alarm limit {warn} (baseline {b:.2f})"))
                continue

        # 2. drift vs own baseline (robust z-score)
        z = float((np.median(recent[:, j]) - b) / mad[j])
        if abs(z) >= 6:
            sev, score = "warning", min(0.75, 0.4 + abs(z) / 40)
        elif abs(z) >= 4:
            sev, score = "info", 0.3 + abs(z) / 60
        else:
            continue
        direction = "up" if z > 0 else "down"
        pct = (cur - b) / b * 100 if b else 0
        findings.append(Finding(sig, sev, round(score, 3), "drift", cur, b,
                                f"{label} drifting {direction}: {cur:.2f} vs baseline {b:.2f} ({pct:+.0f}%, z={z:.1f})"))

    # 3. multivariate
    iso, active = model.get("iso"), model.get("active") or []
    if iso is not None and active:
        frac_out = float(np.mean(iso.predict(recent[:, active]) == -1))
        if frac_out >= 0.66 and not any(f.severity == "critical" for f in findings):
            findings.append(Finding("multivariate", "warning" if frac_out == 1 else "info", round(0.4 + 0.3 * frac_out, 3),
                                    "multivariate", None, None,
                                    f"Unusual combination of operating signals in {int(frac_out*100)}% of recent readings"))

    order = {"critical": 0, "warning": 1, "info": 2}
    findings.sort(key=lambda f: (order[f.severity], -f.score))
    return findings
