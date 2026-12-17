"""Protocol simulators for trying the gateway without plant hardware.

  python -m simulators.run mqtt   --broker            # embedded MQTT broker on :1883 + publisher (JSON per asset)
  python -m simulators.run opcua  --port 4840          # OPC-UA server, nodes ns=2;s=<ASSET>.<signal>
  python -m simulators.run modbus --port 5020          # Modbus TCP server, float32 holding registers (see MODBUS_MAP)
  add --fault PUMP-101 to make one asset degrade over --fault-minutes
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging

from simulators.signals import BASE, Plant

SIGNALS = ["vibration_mm_s", "temperature_c", "current_a", "pressure_bar", "rpm"]
# Modbus map: asset i occupies 10 registers from i*10; signal j at +2j (float32 = 2 registers)
MODBUS_MAP = {(a, s): i * 10 + 2 * j for i, a in enumerate(BASE) for j, s in enumerate(SIGNALS)}


async def start_broker(port: int, bind: str = "127.0.0.1"):
    from amqtt.broker import Broker

    broker = Broker({"listeners": {"default": {"type": "tcp", "bind": f"{bind}:{port}"}},
                     "plugins": {"amqtt.plugins.authentication.AnonymousAuthPlugin": {"allow_anonymous": True}}})
    await broker.start()
    return broker


async def run_mqtt(plant: Plant, host: str, port: int, interval: float, stop: asyncio.Event | None = None,
                   assets: list[str] | None = None):
    import paho.mqtt.client as mqtt

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="factorymind-sim")
    c.connect(host, port)
    c.loop_start()
    try:
        while not (stop and stop.is_set()):
            for a in assets or BASE:
                c.publish(f"plant/{a}/telemetry", json.dumps({s: plant.value(a, s) for s in SIGNALS}), qos=1)
            await asyncio.sleep(interval)
    finally:
        c.loop_stop()
        c.disconnect()


async def start_opcua(plant: Plant, port: int, interval: float = 1.0, bind: str = "127.0.0.1"):
    from asyncua import Server

    srv = Server()
    await srv.init()
    srv.set_endpoint(f"opc.tcp://{bind}:{port}/factorymind/")
    idx = await srv.register_namespace("urn:factorymind:sim")
    assert idx == 2, idx
    objs = srv.nodes.objects
    vars_ = {}
    for a in BASE:
        o = await objs.add_object(idx, a)
        for s in SIGNALS:
            vars_[(a, s)] = await o.add_variable(f"ns=2;s={a}.{s}", s, plant.value(a, s))
    await srv.start()

    async def update():
        while True:
            for (a, s), v in vars_.items():
                await v.write_value(plant.value(a, s))
            await asyncio.sleep(interval)

    task = asyncio.create_task(update())
    return srv, task


async def start_modbus(plant: Plant, port: int, interval: float = 1.0, bind: str = "127.0.0.1"):
    """Holding = input registers 0..99, float32 values refreshed from the plant model on every read."""
    from pymodbus.client import ModbusTcpClient
    from pymodbus.server import StartAsyncTcpServer

    def regs_now() -> list[int]:
        regs = [0] * 100
        for (a, s), addr in MODBUS_MAP.items():
            regs[addr:addr + 2] = ModbusTcpClient.convert_to_registers(plant.value(a, s), ModbusTcpClient.DATATYPE.FLOAT32)
        return regs

    try:  # pymodbus >= 3.11: SimData / SimDevice with a read hook
        from pymodbus.simulator import DataType, SimData, SimDevice

        async def action(fc, start_address, address, count, registers, set_values):
            fresh = regs_now()
            for i in range(len(registers)):
                if 0 <= start_address + i < len(fresh):
                    registers[i] = fresh[start_address + i]
            return None

        ctx = SimDevice(0, simdata=[SimData(0, values=[0] * 100, datatype=DataType.REGISTERS)], action=action)
        task = asyncio.create_task(asyncio.sleep(0))
    except ImportError:  # older pymodbus: legacy datastore, refreshed periodically
        from pymodbus.datastore import ModbusSequentialDataBlock, ModbusServerContext

        try:
            from pymodbus.datastore import ModbusDeviceContext as Dev
        except ImportError:
            from pymodbus.datastore import ModbusSlaveContext as Dev
        block = ModbusSequentialDataBlock(0, [0] * 101)
        ctx = ModbusServerContext(Dev(hr=block, ir=block), single=True)

        async def update():
            while True:
                block.setValues(1, regs_now())
                await asyncio.sleep(interval)

        task = asyncio.create_task(update())
    server = asyncio.create_task(StartAsyncTcpServer(context=ctx, address=(bind, port)))
    await asyncio.sleep(0.3)
    return server, task


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("protocol", choices=["mqtt", "opcua", "modbus"])
    ap.add_argument("--port", type=int)
    ap.add_argument("--broker", action="store_true", help="(mqtt) also start an embedded broker")
    ap.add_argument("--host", default="127.0.0.1", help="(mqtt) broker to publish to")
    ap.add_argument("--bind", default="127.0.0.1", help="address the simulated server listens on (0.0.0.0 in Docker)")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--fault")
    ap.add_argument("--fault-minutes", type=float, default=10)
    a = ap.parse_args()
    logging.basicConfig(level="INFO")
    plant = Plant(a.fault, a.fault_minutes)
    if a.protocol == "mqtt":
        port = a.port or 1883
        if a.broker:
            await start_broker(port, a.bind)
        await run_mqtt(plant, a.host, port, a.interval)
    elif a.protocol == "opcua":
        await start_opcua(plant, a.port or 4840, a.interval, a.bind)
        await asyncio.Event().wait()
    else:
        _, task = await start_modbus(plant, a.port or 5020, a.interval, a.bind)
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
