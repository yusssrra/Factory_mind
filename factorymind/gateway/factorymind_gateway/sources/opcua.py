"""OPC-UA source (asyncua): polls configured nodes; reconnects with back-off.

  - type: opcua
    url: opc.tcp://plc.local:4840
    username: ${OPC_USER:-}
    password: ${OPC_PASSWORD:-}
    interval: 2
    points:
      - {asset_id: PUMP-101, signal: vibration_mm_s, node: "ns=2;s=Pump101.Vibration"}
      - {asset_id: PUMP-101, signal: temperature_c, node: "ns=2;s=Pump101.BearingTemp", scale: 0.1}
"""
from __future__ import annotations

import asyncio
import logging

from asyncua import Client

log = logging.getLogger("factorymind.gateway.opcua")


class OpcUaSource:
    def __init__(self, spec: dict, emit):
        self.spec, self.emit = spec, emit
        self.reads = self.errors = 0

    async def __call__(self) -> None:
        backoff = 1
        while True:
            try:
                client = Client(self.spec["url"], timeout=float(self.spec.get("timeout", 5)))
                if self.spec.get("username"):
                    client.set_user(self.spec["username"])
                    client.set_password(self.spec.get("password", ""))
                async with client:
                    nodes = [(p, client.get_node(p["node"])) for p in self.spec["points"]]
                    log.info("OPC-UA connected to %s (%d points)", self.spec["url"], len(nodes))
                    backoff = 1
                    while True:
                        values = await client.read_values([n for _, n in nodes])
                        for (p, _), v in zip(nodes, values):
                            if v is not None:
                                self.emit(p["asset_id"], p["signal"], float(v) * float(p.get("scale", 1)) + float(p.get("offset", 0)))
                                self.reads += 1
                        await asyncio.sleep(float(self.spec.get("interval", 2)))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.errors += 1
                log.warning("OPC-UA %s: %s - retry in %ss", self.spec["url"], e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
