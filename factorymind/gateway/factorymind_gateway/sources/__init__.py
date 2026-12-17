from __future__ import annotations

from collections.abc import Awaitable, Callable

Emit = Callable[[str, str, float], None]


def make(spec: dict, emit: Emit) -> Callable[[], Awaitable[None]]:
    kind = spec["type"]
    if kind == "mqtt":
        from factorymind_gateway.sources.mqtt import MqttSource as S
    elif kind == "opcua":
        from factorymind_gateway.sources.opcua import OpcUaSource as S
    elif kind == "modbus":
        from factorymind_gateway.sources.modbus import ModbusSource as S
    else:
        raise ValueError(kind)
    return S(spec, emit)
