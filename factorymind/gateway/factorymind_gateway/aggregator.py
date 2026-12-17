"""Sources emit single signal values; the API stores one row per asset with all signals. The aggregator keeps the
latest value per (asset, signal) and emits one reading per asset every sample period."""
from __future__ import annotations

import time
from datetime import UTC, datetime

from factorymind_gateway import SIGNALS


class Aggregator:
    def __init__(self, stale_seconds: float = 60.0, clock=time.monotonic):
        self.latest: dict[str, dict[str, tuple[float, float]]] = {}
        self.stale = stale_seconds
        self.clock = clock
        self.updates = 0

    def update(self, asset_id: str, signal: str, value: float) -> None:
        if signal not in SIGNALS or asset_id is None:
            return
        try:
            v = float(value)
        except (TypeError, ValueError):
            return
        if v != v:  # NaN from a faulty sensor
            return
        self.latest.setdefault(asset_id, {})[signal] = (v, self.clock())
        self.updates += 1

    def snapshot(self) -> list[dict]:
        now, ts = self.clock(), datetime.now(UTC).isoformat()
        out = []
        for asset, sig in self.latest.items():
            fresh = {k: v for k, (v, t) in sig.items() if now - t <= self.stale}
            if fresh:
                out.append({"asset_id": asset, "ts": ts, **fresh})
        return out
