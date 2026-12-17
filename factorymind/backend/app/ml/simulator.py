"""Synthetic IIoT sensor data with injected, physically-plausible failure modes for demos.

Replace with a real feed (OPC-UA / MQTT / Modbus gateway -> POST /api/sensors/ingest).
"""
from __future__ import annotations

import zlib
from datetime import UTC, datetime, timedelta

import numpy as np

# healthy operating point per asset type: vibration, temp, current, pressure, rpm
NOMINAL = {
    "centrifugal_pump": (1.6, 52, 38, 4.2, 2950),
    "induction_motor": (1.2, 58, 62, 0.0, 1480),
    "air_compressor": (2.4, 78, 95, 7.5, 2960),
    "cnc_spindle": (0.6, 31, 14, 0.0, 12000),
    "conveyor": (2.0, 41, 18, 0.0, 960),
}

# failure scenarios: asset_id -> (mode, start fraction of timeline)
SCENARIOS = {
    "PUMP-101": ("bearing_wear", 0.55),
    "COMP-301": ("cooling_fouling", 0.6),
    "MOTOR-202": ("misalignment", 0.8),
}


def generate(asset_id: str, asset_type: str, days: int = 14, seed: int | None = None, end: datetime | None = None,
             mode: str | None = None, onset_frac: float | None = None, ramp_days: float | None = None,
             severity: float = 1.0):
    """Yields (timestamp, [vib, temp, current, pressure, rpm]) hourly.
    Demo assets use SCENARIOS; training/backtests pass mode/onset/ramp explicitly. With ramp_days the
    degradation keeps growing past 1.0 (run-to-failure)."""
    rng = np.random.default_rng(seed if seed is not None else zlib.crc32(asset_id.encode()))
    vib, temp, cur, pres, rpm = NOMINAL[asset_type]
    n = days * 24
    end = end or datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(hours=n - 1)
    if mode is None:
        mode, frac = SCENARIOS.get(asset_id, (None, 1.0))
    else:
        frac = onset_frac if onset_frac is not None else 0.3
    onset = int(n * frac)
    ramp = int(ramp_days * 24) if ramp_days else max(1, n - onset)

    for i in range(n):
        t = start + timedelta(hours=i)
        load = 1 + 0.06 * np.sin(2 * np.pi * (t.hour - 6) / 24)  # day/night production cycle
        p = severity * max(0, (i - onset) / ramp) if mode else 0  # degradation progress (1.0 = end of demo ramp)
        v = vib * load + rng.normal(0, 0.08 * vib)
        tc = temp + 4 * (load - 1) * 10 + rng.normal(0, 0.6)
        c = cur * load + rng.normal(0, 0.015 * cur)
        pr = pres * (2 - load) + rng.normal(0, 0.05) if pres else 0.0
        r = rpm + rng.normal(0, 0.002 * rpm)

        if mode == "bearing_wear":
            v += 3.6 * p**1.6 + (rng.random() < 0.15 * p) * rng.uniform(0.5, 1.5)
            tc += 24 * p**1.8
            c += 1.5 * p
        elif mode == "cooling_fouling":
            tc += 22 * p
            c += 6 * p
            pr -= 0.6 * p
        elif mode == "misalignment":
            v += 1.6 * p
            tc += 6 * p

        yield t, [round(max(v, 0), 3), round(tc, 2), round(max(c, 0), 2), round(max(pr, 0), 3), round(r, 1)]
