"""Plausible telemetry for the demo plant, with an optional developing fault on one asset."""
from __future__ import annotations

import math
import random
import time

BASE = {
    "PUMP-101": dict(vibration_mm_s=2.4, temperature_c=58, current_a=42, pressure_bar=6.2, rpm=2950),
    "PUMP-102": dict(vibration_mm_s=2.1, temperature_c=55, current_a=40, pressure_bar=6.0, rpm=2950),
    "MOTOR-201": dict(vibration_mm_s=1.8, temperature_c=62, current_a=96, pressure_bar=0, rpm=1480),
    "MOTOR-202": dict(vibration_mm_s=1.6, temperature_c=60, current_a=88, pressure_bar=0, rpm=1480),
    "COMP-301": dict(vibration_mm_s=3.0, temperature_c=78, current_a=120, pressure_bar=7.5, rpm=2970),
    "CNC-401": dict(vibration_mm_s=0.9, temperature_c=34, current_a=18, pressure_bar=0, rpm=12000),
    "CONV-501": dict(vibration_mm_s=2.2, temperature_c=45, current_a=22, pressure_bar=0, rpm=1440),
}


class Plant:
    def __init__(self, fault_asset: str | None = None, fault_minutes: float = 10, seed: int = 0):
        self.rng = random.Random(seed)
        self.t0 = time.monotonic()
        self.fault_asset, self.fault_minutes = fault_asset, fault_minutes

    def value(self, asset: str, signal: str) -> float:
        b = BASE[asset][signal]
        t = time.monotonic() - self.t0
        v = b * (1 + 0.03 * math.sin(t / 30) + self.rng.gauss(0, 0.02))
        if asset == self.fault_asset:
            p = min(1.0, t / (self.fault_minutes * 60))
            v *= {"vibration_mm_s": 1 + 2.5 * p * p, "temperature_c": 1 + 0.45 * p, "current_a": 1 + 0.1 * p}.get(signal, 1)
        return round(v, 3)
