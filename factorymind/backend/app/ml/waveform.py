"""Vibration waveform ingest: accelerometer captures (WAV or CSV) from a portable data collector or an online
vibration module are analysed for bearing defects and stored with a downsampled spectrum for display."""
from __future__ import annotations

import json

import numpy as np
from scipy import signal as sps
from sqlmodel import Session

from app.db.models import Alert, Asset, WaveformCapture
from app.ml import bearing_classifier as bc
from app.ml.bearings import bearing_for_asset
from app.multimodal import audio as audio_mod


def load_waveform(data: bytes, filename: str, sample_rate: int | None) -> tuple[np.ndarray, int]:
    name = (filename or "").lower()
    if name.endswith((".csv", ".txt")):
        if not sample_rate:
            raise ValueError("sample_rate is required for CSV waveforms")
        txt = data.decode("utf-8", errors="replace").splitlines()
        vals = []
        for line in txt:
            cell = line.split(",")[-1].strip()
            try:
                vals.append(float(cell))
            except ValueError:
                continue  # header / blank
        if not vals:
            raise ValueError("no numeric samples found in CSV (last column is used)")
        return np.asarray(vals), int(sample_rate)
    x, sr = audio_mod.load_audio(data, filename or "capture.wav")
    return x, int(sample_rate or sr)


def _downsample_spectrum(f: np.ndarray, p: np.ndarray, fmax: float, n: int = 400) -> dict:
    m = f <= fmax
    f, p = f[m], p[m]
    if len(f) > n:
        idx = np.linspace(0, len(f) - 1, n).astype(int)
        # keep peaks: max within each bin
        edges = np.linspace(0, len(f), n + 1).astype(int)
        p = np.array([p[a:b].max() if b > a else p[min(a, len(p) - 1)] for a, b in zip(edges[:-1], edges[1:])])
        f = f[idx]
    db = 10 * np.log10(p + 1e-20)
    return {"freq_hz": [round(float(v), 2) for v in f], "db": [round(float(v), 1) for v in db]}


def analyse_capture(session: Session, asset: Asset, x: np.ndarray, sr: int, rpm: float | None, location: str,
                    user: str = "", notify: bool = True) -> dict:
    if len(x) < sr // 2:
        raise ValueError("Capture too short (need at least 0.5 s)")
    bearing = bearing_for_asset(asset.asset_type, location)
    feats = audio_mod.analyse(x, sr, rpm, bearing=bearing)
    clf = bc.classify(x, sr, rpm or 0, bearing, session) if rpm else None

    findings = []
    if clf and clf["fault"]:
        findings.append({"source": "classifier", "label": clf["label"], "confidence": clf["p_fault"],
                         "message": f"{bc.LABELS[clf['label']]} (P(fault) {clf['p_fault']:.0%}, {clf['model']})"})
    if feats.get("bearing_match"):
        findings.append({"source": "envelope", "label": "envelope_match", "confidence": 0.8,
                         "message": f"Envelope peak {feats['envelope_peak']['freq_hz']} Hz = {feats['bearing_match']}"})
    for key, conf, detail in audio_mod.symptoms_from_features(feats):
        findings.append({"source": "rules", "label": key, "confidence": conf, "message": detail})

    # spectra for display: raw spectrum to 5 kHz, envelope spectrum to 500 Hz with defect-frequency markers
    f, p = sps.welch(x - x.mean(), sr, nperseg=min(8192, len(x)))
    spectrum = {"spectrum": _downsample_spectrum(f, p, min(5000, sr / 2))}
    nyq = sr / 2
    lo, hi = min(2000, nyq * 0.3), min(8000, nyq * 0.9)
    if hi > lo * 1.2:
        sos = sps.butter(4, [lo, hi], btype="bandpass", fs=sr, output="sos")
        env = np.abs(sps.hilbert(sps.sosfiltfilt(sos, x - x.mean())))
        ef, ep = sps.welch(env - env.mean(), sr, nperseg=min(16384, len(env)))
        spectrum["envelope"] = _downsample_spectrum(ef, ep, 500)
    spectrum["markers"] = feats.get("defect_frequencies_hz", {})

    cap = WaveformCapture(asset_id=asset.id, location=location, sample_rate=sr, rpm=rpm or 0,
                          features=json.dumps(feats), findings=json.dumps(findings), spectrum=json.dumps(spectrum),
                          uploaded_by=user)
    session.add(cap)
    alert = None
    fault = (clf and clf["fault"]) or feats.get("bearing_match")
    if fault:
        msg = "; ".join(fd["message"] for fd in findings if fd["source"] in ("classifier", "envelope"))
        alert = Alert(asset_id=asset.id, severity="critical" if (clf and clf["p_fault"] >= 0.9) else "warning",
                      signal="vibration_spectrum", message=f"Bearing defect signature at {location} ({bearing or 'unknown bearing'}): {msg}",
                      anomaly_score=float(clf["p_fault"] if clf else 0.8), method="spectrum",
                      model_version=clf["model"] if clf else "envelope rules")
        session.add(alert)
    session.commit()
    session.refresh(cap)
    if alert is not None:
        session.refresh(alert)
        if notify:
            from app.maintenance.notifications import on_alert

            on_alert(session, alert)
    return {"capture_id": cap.id, "asset_id": asset.id, "location": location, "bearing": bearing, "sample_rate": sr,
            "rpm": rpm, "classifier": clf, "features": feats, "findings": findings, "spectrum": spectrum,
            "alert_id": alert.id if alert else None}
