"""Live demo: stream sensor readings to the API as if from an IIoT gateway (OPC-UA / MQTT bridge).

    python -m scripts.simulate_stream --asset PUMP-102 --fault bearing_wear --interval 2

Watch the dashboard: the asset goes running -> warning -> critical, an alert appears, and
"Diagnose with AI" turns it into a cited work order.
"""
from __future__ import annotations

import argparse
import random
import time

import httpx

from app.ml.simulator import NOMINAL

ASSET_TYPES = {
    "PUMP-101": "centrifugal_pump", "PUMP-102": "centrifugal_pump", "MOTOR-201": "induction_motor",
    "MOTOR-202": "induction_motor", "COMP-301": "air_compressor", "CNC-401": "cnc_spindle", "CONV-501": "conveyor",
}


def reading(asset_type: str, fault: str, p: float) -> dict:
    vib, temp, cur, pres, rpm = NOMINAL[asset_type]
    v = vib * random.gauss(1, 0.06)
    t = temp + random.gauss(0, 0.6)
    c = cur * random.gauss(1, 0.015)
    pr = pres * random.gauss(1, 0.01) if pres else 0
    if fault == "bearing_wear":
        v += 4.0 * p**1.5
        t += 30 * p**1.7
    elif fault == "overheating":
        t += 35 * p
        c += 0.15 * cur * p
    elif fault == "misalignment":
        v += 2.5 * p
    elif fault == "cavitation":
        v += 1.5 * p + random.random() * p
        pr -= 0.8 * p
    return {"vibration_mm_s": round(v, 3), "temperature_c": round(t, 2), "current_a": round(c, 2),
            "pressure_bar": round(max(pr, 0), 3), "rpm": round(rpm * random.gauss(1, 0.002), 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--asset", default="PUMP-102", choices=list(ASSET_TYPES))
    ap.add_argument("--fault", default="bearing_wear", choices=["none", "bearing_wear", "overheating", "misalignment", "cavitation"])
    ap.add_argument("--steps", type=int, default=60)
    ap.add_argument("--interval", type=float, default=2.0)
    args = ap.parse_args()

    atype = ASSET_TYPES[args.asset]
    for i in range(args.steps):
        p = 0 if args.fault == "none" else i / (args.steps - 1)
        body = [{"asset_id": args.asset, **reading(atype, args.fault, p)}]
        r = httpx.post(f"{args.api}/api/sensors/ingest", json=body, timeout=10)
        status = httpx.get(f"{args.api}/api/assets/{args.asset}", timeout=10).json()["asset"]
        print(f"[{i+1:>3}/{args.steps}] {body[0]} -> status={status['status']} health={status['health_score']} rul={status['rul_days']}  ({r.status_code})")
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
