from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from factorymind_gateway import SIGNALS


@dataclass
class ApiConfig:
    url: str = "http://localhost:8000"
    api_key: str = ""
    batch_size: int = 200
    flush_seconds: float = 5.0
    timeout: float = 15.0
    evaluate_after: bool = True


@dataclass
class GatewayConfig:
    api: ApiConfig = field(default_factory=ApiConfig)
    buffer_path: str = "gateway_buffer.sqlite"
    buffer_max_rows: int = 500_000          # oldest rows are dropped beyond this (days of data at typical rates)
    sample_seconds: float = 2.0             # one reading per asset per period, from the latest value of each signal
    stale_seconds: float = 60.0             # a signal not updated for this long is not carried forward
    sources: list[dict] = field(default_factory=list)


_ENV = re.compile(r"\$\{([A-Z0-9_]+)(?::-([^}]*))?\}")


def _expand(v):
    if isinstance(v, str):
        return _ENV.sub(lambda m: os.environ.get(m.group(1), m.group(2) or ""), v)
    if isinstance(v, list):
        return [_expand(x) for x in v]
    if isinstance(v, dict):
        return {k: _expand(x) for k, x in v.items()}
    return v


def validate_source(s: dict) -> None:
    kind = s.get("type")
    if kind not in ("mqtt", "opcua", "modbus"):
        raise ValueError(f"source type must be mqtt, opcua or modbus (got {kind!r})")
    for p in s.get("points", []):
        if p.get("signal") and p["signal"] not in SIGNALS:
            raise ValueError(f"unknown signal {p['signal']!r}; expected one of {SIGNALS}")
    if kind in ("opcua", "modbus") and not s.get("points"):
        raise ValueError(f"{kind} source needs a 'points' list")


def load(path: str | Path | None = None, data: dict | None = None) -> GatewayConfig:
    """YAML config; ${ENV_VAR} and ${ENV_VAR:-default} are expanded (keep the API key out of the file)."""
    raw = data if data is not None else yaml.safe_load(Path(path).read_text())
    raw = _expand(raw or {})
    cfg = GatewayConfig(api=ApiConfig(**raw.get("api", {})),
                        **{k: v for k, v in raw.items() if k not in ("api",)})
    for s in cfg.sources:
        validate_source(s)
    return cfg
