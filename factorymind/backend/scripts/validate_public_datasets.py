"""Validate FactoryMind's diagnostics on real public benchmark data.

    python -m scripts.validate_public_datasets            # both datasets (downloads ~140 MB once, cached in data/public/)
    python -m scripts.validate_public_datasets --cwru     # bearing faults only
    python -m scripts.validate_public_datasets --cmapss   # RUL only

1. CWRU Bearing Data Center (Case Western Reserve University) - drive-end accelerometer, 12 kHz, SKF 6205 bearing,
   normal / inner-race / outer-race (6 o'clock) / ball faults of 0.007, 0.014, 0.021 in at motor loads 0-3 hp.
   The 'Normal' baseline files are recorded at 48 kHz (verified from the shaft-speed peak) and are resampled to 12 kHz.
   a) Rule-based envelope analysis (the same code that analyses uploaded audio / waveforms) with exact 6205 geometry.
   b) Random-forest classifier on order-normalised envelope features (app/ml/vibration_features.py), evaluated on
      operating conditions it never saw: train loads 0-2 -> test load 3, and train fault sizes 0.007/0.014 -> test 0.021.
      The final model is trained on all data and registered as `bearing-fault-classifier` in the model registry; the
      waveform-ingest endpoint uses it for any bearing because the features are normalised by defect orders.
2. NASA C-MAPSS FD001 turbofan run-to-failure (100 train / 100 test engines): the RUL approach (gradient boosting on
   degradation-trend features) with the standard protocol - piece-wise linear RUL capped at 125 cycles, evaluated on
   the last cycle of every test engine against RUL_FD001: RMSE and the PHM08 asymmetric score.
Results are written to data/public/results.json and docs/VALIDATION.md.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.parse
from pathlib import Path

import numpy as np

from app.config import PROJECT_ROOT, settings

CWRU_BASE = os.getenv("CWRU_BASE_URL", "https://raw.githubusercontent.com/XiongMeijing/CWRU-1/master/Data")
CMAPSS_BASE = os.getenv("CMAPSS_BASE_URL", "https://raw.githubusercontent.com/ericlrf/rul/main/CMAPSSData")
CACHE = Path(os.getenv("PUBLIC_DATA_DIR", str(settings.data_dir / "public")))
FAULTS = {"IR": "inner_race", "OR": "outer_race", "B": "ball"}


def _download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.stream("GET", url, timeout=120, follow_redirects=True) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    return dest


# ------------------------------------------------------------------ CWRU
def cwru_files() -> list[dict]:
    out = []
    for load in range(4):
        out.append({"name": f"Normal_{load}", "path": f"Normal/Normal_{load}.mat", "label": "normal", "size": None, "load": load})
        for size in ("007", "014", "021"):
            for code, label in FAULTS.items():
                name = f"{code}{size}{'@6' if code == 'OR' else ''}_{load}"
                out.append({"name": name, "path": f"12k_DE/{name}.mat", "label": label, "size": size, "load": load})
    return out


def load_cwru() -> list[dict]:
    import scipy.io as sio
    from scipy.signal import resample_poly

    from app.ml.vibration_features import extract, segments

    rows = []
    for f in cwru_files():
        p = _download(f"{CWRU_BASE}/{urllib.parse.quote(f['path'])}", CACHE / "cwru" / Path(f["path"]).name)
        m = sio.loadmat(p)
        key = next(k for k in m if k.endswith("DE_time"))
        x = m[key].ravel().astype(float)
        rpm_key = next((k for k in m if k.endswith("RPM")), None)
        rpm = float(np.ravel(m[rpm_key])[0]) if rpm_key else 1797.0 - 22 * f["load"]
        if f["label"] == "normal":  # 48 kHz baseline -> 12 kHz
            x = resample_poly(x, 1, 4)
        for seg in segments(x, 12000, 1.0):
            rows.append({**f, "rpm": rpm, "x": seg, "features": extract(seg, 12000, rpm, "6205")})
    return rows


def _rule_label(seg: np.ndarray, rpm: float) -> str:
    from app.multimodal.audio import analyse

    feats = analyse(seg, 12000, rpm, bearing="6205")
    m = feats.get("bearing_match", "")
    return "outer_race" if m.startswith("BPFO") else "inner_race" if m.startswith("BPFI") else "ball" if m.startswith("BSF") else "normal"


def _metrics(y_true, y_pred, classes) -> dict:
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

    yt, yp = np.array(y_true), np.array(y_pred)
    det_t, det_p = yt != "normal", yp != "normal"
    return {"accuracy": round(float(accuracy_score(yt, yp)), 3), "macro_f1": round(float(f1_score(yt, yp, average="macro", labels=classes)), 3),
            "fault_detection_recall": round(float((det_p & det_t).sum() / max(det_t.sum(), 1)), 3),
            "false_alarm_rate": round(float((det_p & ~det_t).sum() / max((~det_t).sum(), 1)), 3),
            "confusion": {"labels": classes, "matrix": confusion_matrix(yt, yp, labels=classes).tolist()}, "n": int(len(yt))}


def validate_cwru(register: bool = True) -> dict:
    from sklearn.ensemble import RandomForestClassifier

    from app.ml.vibration_features import CLASSES, FEATURES

    t0 = time.time()
    rows = load_cwru()
    X = np.array([r["features"] for r in rows])
    y = np.array([r["label"] for r in rows])
    load = np.array([r["load"] for r in rows])
    size = np.array([r["size"] or "none" for r in rows])
    out: dict = {"dataset": "CWRU 12k drive-end, SKF 6205, loads 0-3 hp", "segments": int(len(rows)),
                 "files": len(cwru_files()), "segment_seconds": 1.0}

    rule_pred = [_rule_label(r["x"], r["rpm"]) for r in rows]
    out["rule_based_envelope"] = _metrics(y, rule_pred, CLASSES)

    def rf():
        return RandomForestClassifier(n_estimators=300, min_samples_leaf=2, class_weight="balanced", random_state=0, n_jobs=-1)

    from app.ml.bearing_classifier import ALARM_THRESHOLD

    def split(key, tr, te):
        m = rf().fit(X[tr], y[tr])
        out[key] = _metrics(y[te], m.predict(X[te]), CLASSES)
        # operating point used by the app: alarm when P(any fault) >= ALARM_THRESHOLD
        p_fault = 1 - m.predict_proba(X[te])[:, list(m.classes_).index("normal")]
        flag, isf = p_fault >= ALARM_THRESHOLD, y[te] != "normal"
        out[key]["alarm_threshold"] = ALARM_THRESHOLD
        out[key]["alarm_detection_recall"] = round(float((flag & isf).sum() / max(isf.sum(), 1)), 3)
        out[key]["alarm_false_alarm_rate"] = round(float((flag & ~isf).sum() / max((~isf).sum(), 1)), 3)

    split("rf_cross_load_train012_test3", load < 3, load == 3)
    split("rf_cross_severity_train007_014_test021", (size != "021") & ~((size == "none") & (load == 3)),
          (size == "021") | ((size == "none") & (load == 3)))
    final = rf().fit(X, y)
    if register:  # ship the real-data model with the project so waveform diagnosis works out of the box
        import joblib

        dest = settings.data_dir / "models" / "bearing_fault_classifier.joblib"
        dest.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump({"kind": "rf-envelope-orders", "model": final, "classes": CLASSES, "features": FEATURES,
                     "metrics": {k: out[k]["accuracy"] for k in ("rf_cross_load_train012_test3", "rf_cross_severity_train007_014_test021")},
                     "trained_on": f"CWRU {len(rows)} x 1 s segments"}, dest, compress=3)
    imp = sorted(zip(FEATURES, final.feature_importances_), key=lambda t: -t[1])[:6]
    out["top_features"] = [{"feature": f, "importance": round(float(v), 3)} for f, v in imp]
    out["seconds"] = round(time.time() - t0, 1)
    if register:
        try:
            from sqlmodel import Session

            from app.db.session import engine, init_db
            from app.mlops import registry

            init_db()
            with Session(engine) as s:
                art = {"kind": "rf-envelope-orders", "model": final, "classes": CLASSES, "features": FEATURES}
                registry.register(s, "bearing-fault-classifier", "rf-envelope-orders", art,
                                  params={"n_estimators": 300, "features": len(FEATURES)},
                                  metrics={k: out[k]["accuracy"] for k in ("rf_cross_load_train012_test3", "rf_cross_severity_train007_014_test021")},
                                  training_data=f"CWRU {len(rows)} x 1 s segments (all loads/sizes)", status="production",
                                  notes="Trained on real CWRU bearing-fault data; order-normalised features")
            out["registered"] = "bearing-fault-classifier"
        except Exception as e:  # registry optional when run standalone
            out["registered"] = f"skipped: {e}"
    return out


# ------------------------------------------------------------------ C-MAPSS FD001
SENSORS = [2, 3, 4, 7, 8, 9, 11, 12, 13, 14, 15, 17, 20, 21]  # informative sensors (others constant in FD001)
CAP = 125


def _cmapss(name: str) -> np.ndarray:
    p = _download(f"{CMAPSS_BASE}/{name}", CACHE / "cmapss" / name)
    return np.loadtxt(p)


def _engine_features(rows: np.ndarray) -> np.ndarray:
    """Features at every cycle of one engine from the trailing 30-cycle window."""
    s = rows[:, [4 + i for i in SENSORS]]  # columns: unit, cycle, op1..3, s1..s21
    feats = []
    for t in range(len(rows)):
        w = s[max(0, t - 29): t + 1]
        x = np.arange(len(w))
        slope = np.polyfit(x, w, 1)[0] if len(w) >= 5 else np.zeros(w.shape[1])
        feats.append(np.concatenate([w[-1], w.mean(axis=0), slope, [rows[t, 1]]]))
    return np.array(feats)


def validate_cmapss() -> dict:
    from sklearn.ensemble import GradientBoostingRegressor
    from sklearn.preprocessing import StandardScaler

    t0 = time.time()
    train, test, rul = _cmapss("train_FD001.txt"), _cmapss("test_FD001.txt"), _cmapss("RUL_FD001.txt")
    Xs, ys = [], []
    for u in np.unique(train[:, 0]):
        r = train[train[:, 0] == u]
        Xs.append(_engine_features(r))
        ys.append(np.minimum(r[:, 1].max() - r[:, 1], CAP))
    X, y = np.vstack(Xs), np.concatenate(ys)
    sc = StandardScaler().fit(X)
    model = GradientBoostingRegressor(n_estimators=400, max_depth=4, learning_rate=0.05, subsample=0.8, random_state=0)
    model.fit(sc.transform(X), y)
    Xt = np.array([_engine_features(test[test[:, 0] == u])[-1] for u in np.unique(test[:, 0])])
    pred = np.clip(model.predict(sc.transform(Xt)), 0, CAP)
    truth = np.minimum(rul, CAP)
    d = pred - truth
    score = float(np.sum(np.where(d < 0, np.exp(-d / 13) - 1, np.exp(d / 10) - 1)))
    base = np.full_like(truth, y.mean())
    # ablation: without the engine-age feature (cycle count), to show the result does not hinge on it
    m2 = GradientBoostingRegressor(n_estimators=400, max_depth=4, learning_rate=0.05, subsample=0.8, random_state=0)
    sc2 = StandardScaler().fit(X[:, :-1])
    m2.fit(sc2.transform(X[:, :-1]), y)
    d2 = np.clip(m2.predict(sc2.transform(Xt[:, :-1])), 0, CAP) - truth
    return {"rmse_cycles_without_engine_age": round(float(np.sqrt(np.mean(d2 ** 2))), 2),"dataset": "NASA C-MAPSS FD001 (100 train / 100 test engines)", "protocol": f"piece-wise linear RUL capped at {CAP}; last cycle of each test engine",
            "rmse_cycles": round(float(np.sqrt(np.mean(d ** 2))), 2), "phm08_score": round(score, 1),
            "mae_cycles": round(float(np.mean(np.abs(d))), 2),
            "within_20_cycles": round(float(np.mean(np.abs(d) <= 20)), 3),
            "baseline_predict_mean_rmse": round(float(np.sqrt(np.mean((base - truth) ** 2))), 2),
            "train_samples": int(len(y)), "seconds": round(time.time() - t0, 1)}


def run(cwru: bool = True, cmapss: bool = True) -> dict:
    results: dict = {"generated_at": time.strftime("%Y-%m-%d %H:%M")}
    if cwru:
        results["cwru"] = validate_cwru()
    if cmapss:
        results["cmapss_fd001"] = validate_cmapss()
    out = CACHE / "results.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(out.read_text()) if out.exists() else {}
    prev.update(results)
    out.write_text(json.dumps(prev, indent=2))
    write_markdown(prev)
    return results


def write_markdown(r: dict) -> None:
    lines = ["# Validation on public benchmark datasets", "",
             f"Generated {r.get('generated_at', '')} by `python -m scripts.validate_public_datasets` (raw numbers: `data/public/results.json`).", ""]
    if "cwru" in r:
        c = r["cwru"]

        def row(name, m):
            return f"| {name} | {m['accuracy']:.1%} | {m['macro_f1']:.3f} | {m['fault_detection_recall']:.1%} | {m['false_alarm_rate']:.1%} | {m['n']} |"
        lines += ["## Bearing fault diagnosis - CWRU Bearing Data Center", "",
                  f"{c['dataset']}; {c['files']} recordings cut into {c['segments']} one-second segments. "
                  "Classes: normal, inner race, outer race, ball.", "",
                  "| Method / test condition | Accuracy | Macro F1 | Fault detection (top class) | False alarms (top class) | Segments |", "|---|---|---|---|---|---|",
                  row("Rule-based envelope analysis (exact 6205 BPFO/BPFI/BSF), all data", c["rule_based_envelope"]),
                  row("Random forest - trained loads 0-2 hp, tested on unseen load 3 hp", c["rf_cross_load_train012_test3"]),
                  row("Random forest - trained 0.007/0.014 in faults, tested on unseen 0.021 in", c["rf_cross_severity_train007_014_test021"]), "",
                  f"At the app's alarm threshold (P(fault) >= {c['rf_cross_load_train012_test3'].get('alarm_threshold', 0.7)}): "
                  f"unseen load - detection {c['rf_cross_load_train012_test3'].get('alarm_detection_recall', 0):.1%}, false alarms "
                  f"{c['rf_cross_load_train012_test3'].get('alarm_false_alarm_rate', 0):.1%}; unseen severity - detection "
                  f"{c['rf_cross_severity_train007_014_test021'].get('alarm_detection_recall', 0):.1%}, false alarms "
                  f"{c['rf_cross_severity_train007_014_test021'].get('alarm_false_alarm_rate', 0):.1%}. "
                  "Only 10 healthy segments are in each test split, so false-alarm rates are coarse.", "",
                  "All classifier features are scale-free (kurtosis, crest factor, envelope peaks normalised by the envelope "
                  "floor at bearing defect orders), so the model does not depend on sensor sensitivity or units. An "
                  "absolute vibration-level feature scored about 6 points higher on CWRU but was rejected: on CWRU it mostly "
                  "separates the healthy recordings by level, which does not carry over to other sensors and machines.", "",
                  "Top features: " + ", ".join(f"{t['feature']} ({t['importance']})" for t in c.get("top_features", [])), "",
                  "Confusion matrix (cross-load test), rows = true, columns = predicted "
                  f"{c['rf_cross_load_train012_test3']['confusion']['labels']}:", "",
                  "```", *[str(x) for x in c["rf_cross_load_train012_test3"]["confusion"]["matrix"]], "```", "",
                  "Caveat: CWRU faults are seeded (EDM) on a laboratory rig; field faults develop gradually and plant noise is "
                  "higher. Re-validate on recordings from your plant before relying on the classifier for decisions.", ""]
    if "cmapss_fd001" in r:
        m = r["cmapss_fd001"]
        lines += ["## Remaining useful life - NASA C-MAPSS FD001", "", f"{m['dataset']}; protocol: {m['protocol']}.", "",
                  "| Metric | FactoryMind GBR | Predict-the-mean baseline |", "|---|---|---|",
                  f"| RMSE (cycles) | {m['rmse_cycles']} | {m['baseline_predict_mean_rmse']} |",
                  f"| RMSE without the engine-age feature (ablation) | {m.get('rmse_cycles_without_engine_age', '-')} | - |",
                  f"| MAE (cycles) | {m['mae_cycles']} | - |", f"| PHM08 score (lower is better) | {m['phm08_score']} | - |",
                  f"| Engines predicted within ±20 cycles | {m['within_20_cycles']:.0%} | - |", "",
                  "Compare with published results only under the same protocol (RUL cap 125, last cycle of each test engine).", ""]
    (PROJECT_ROOT / "docs" / "VALIDATION.md").write_text("\n".join(lines))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cwru", action="store_true")
    ap.add_argument("--cmapss", action="store_true")
    a = ap.parse_args()
    both = not (a.cwru or a.cmapss)
    print(json.dumps(run(cwru=a.cwru or both, cmapss=a.cmapss or both), indent=2, default=str)[:4000])
