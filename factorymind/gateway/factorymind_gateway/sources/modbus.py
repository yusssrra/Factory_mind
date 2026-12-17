"""Modbus TCP source (pymodbus): polls holding/input registers; reconnects with back-off.

  - type: modbus
    host: 192.168.1.50
    port: 502
    interval: 2
    points:
      - {asset_id: MOTOR-201, signal: current_a, address: 0, type: float32, device_id: 1}
      - {asset_id: MOTOR-201, signal: temperature_c, address: 2, type: int16, scale: 0.1, table: input}
  types: uint16, int16, uint32, int32, float32 (32-bit types use 2 registers, big-endian word order)
"""
from __future__ import annotations

import asyncio
import logging

from pymodbus.client import AsyncModbusTcpClient

log = logging.getLogger("factorymind.gateway.modbus")
WIDTH = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "float32": 2}


class ModbusSource:
    def __init__(self, spec: dict, emit):
        self.spec, self.emit = spec, emit
        self.reads = self.errors = 0

    @staticmethod
    def decode(client, regs: list[int], kind: str) -> float:
        dt = {"uint16": client.DATATYPE.UINT16, "int16": client.DATATYPE.INT16, "uint32": client.DATATYPE.UINT32,
              "int32": client.DATATYPE.INT32, "float32": client.DATATYPE.FLOAT32}[kind]
        return float(client.convert_from_registers(regs, data_type=dt))

    async def __call__(self) -> None:
        backoff = 1
        while True:
            client = AsyncModbusTcpClient(self.spec.get("host", "localhost"), port=int(self.spec.get("port", 502)),
                                          timeout=float(self.spec.get("timeout", 3)))
            try:
                if not await client.connect():
                    raise ConnectionError("connect failed")
                log.info("Modbus connected to %s:%s", self.spec.get("host"), self.spec.get("port", 502))
                backoff = 1
                while True:
                    for p in self.spec["points"]:
                        kind = p.get("type", "uint16")
                        read = client.read_input_registers if p.get("table") == "input" else client.read_holding_registers
                        rr = await read(int(p["address"]), count=WIDTH[kind], device_id=int(p.get("device_id", 1)))
                        if rr.isError():
                            self.errors += 1
                            continue
                        v = self.decode(client, rr.registers, kind) * float(p.get("scale", 1)) + float(p.get("offset", 0))
                        self.emit(p["asset_id"], p["signal"], v)
                        self.reads += 1
                    await asyncio.sleep(float(self.spec.get("interval", 2)))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self.errors += 1
                log.warning("Modbus %s: %s - retry in %ss", self.spec.get("host"), e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30)
            finally:
                client.close()
