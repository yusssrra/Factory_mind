"""Rolling-bearing geometry and defect frequencies.

    BPFO = n/2 * fr * (1 - d/D cos a)       outer-race defect
    BPFI = n/2 * fr * (1 + d/D cos a)       inner-race defect
    BSF  = D/(2d) * fr * (1 - (d/D cos a)^2) ball spin (defects show at 2xBSF too)
    FTF  = fr/2 * (1 - d/D cos a)           cage

Geometry: n = rolling elements, d = ball diameter (mm), D = pitch diameter (mm), a = contact angle (deg).
6205-2RS JEM SKF is the CWRU test bearing (published geometry). The others are nominal values for the standard
series - confirm with the OEM datasheet for exact numbers (the error is typically < 3 %, within the 6 % matching
tolerance used by the analyser).
"""
from __future__ import annotations

import math
import re

CATALOG: dict[str, dict] = {
    "6205": {"n": 9, "d": 7.94, "D": 39.04, "alpha": 0.0, "note": "SKF 6205-2RS JEM (CWRU drive end)"},
    "6203": {"n": 8, "d": 6.75, "D": 28.5, "alpha": 0.0},
    "6309": {"n": 8, "d": 17.46, "D": 72.5, "alpha": 0.0},
    "6311": {"n": 8, "d": 20.64, "D": 85.0, "alpha": 0.0},
    "6314": {"n": 8, "d": 25.4, "D": 110.0, "alpha": 0.0},
    "6316": {"n": 8, "d": 28.58, "D": 125.0, "alpha": 0.0},
    "6317": {"n": 8, "d": 30.16, "D": 132.5, "alpha": 0.0},
    "6319": {"n": 8, "d": 33.34, "D": 147.5, "alpha": 0.0},
    "6215": {"n": 10, "d": 17.46, "D": 102.5, "alpha": 0.0, "note": "UCP 215 insert"},
    "7012": {"n": 17, "d": 11.11, "D": 77.5, "alpha": 15.0, "note": "angular contact, spindle rear"},
    "7014": {"n": 19, "d": 12.7, "D": 92.5, "alpha": 15.0, "note": "angular contact, spindle front"},
}
TYPICAL_ORDERS = {"BPFO": 3.05, "BPFI": 4.95, "BSF": 2.0, "FTF": 0.4}  # fallback when the bearing is unknown


def orders(designation: str | None) -> dict[str, float]:
    """Defect frequencies as multiples of shaft speed for a bearing designation (e.g. '6309 C3')."""
    if not designation:
        return dict(TYPICAL_ORDERS)
    m = re.search(r"\b(\d{4})\b", designation)
    g = CATALOG.get(m.group(1)) if m else None
    if not g:
        return dict(TYPICAL_ORDERS)
    r = g["d"] / g["D"] * math.cos(math.radians(g["alpha"]))
    return {"BPFO": g["n"] / 2 * (1 - r), "BPFI": g["n"] / 2 * (1 + r), "BSF": g["D"] / (2 * g["d"]) * (1 - r * r), "FTF": 0.5 * (1 - r)}


def frequencies(designation: str | None, rpm: float) -> dict[str, float]:
    fr = rpm / 60
    return {k: round(v * fr, 2) for k, v in orders(designation).items()}


def bearing_for_asset(asset_type: str, location: str = "DE") -> str | None:
    """Bearing designation of an asset type's main instrumented bearing, from the knowledge graph."""
    from app.graph import get_graph

    g = get_graph().g
    loc = (location or "DE").lower()
    found = [(c.props.get("key", ""), c.props["bearing"]) for _, c in g.out(f"type:{asset_type}", "HAS_COMPONENT")
             if c.props.get("bearing")]
    for key, b in found:  # exact location first: "de_bearing" for DE, "nde_bearing" for NDE
        if key.startswith(loc + "_"):
            return b
    return found[0][1] if found else None
