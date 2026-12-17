"""Edge gateway end to end: real MQTT broker (amqtt), OPC-UA server (asyncua) and Modbus TCP server (pymodbus)
in-process -> gateway -> FactoryMind API (ASGI, same app as production) -> database."""
import asyncio
import socket
import sys
from pathlib import Path

import httpx
import pytest

GW = Path(__file__).resolve().parents[2] / "gateway"
sys.path.insert(0, str(GW))

pytest.importorskip("amqtt")
pytest.importorskip("asyncua")
pytest.importorskip("pymodbus")


def _port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _api_client(key="test-gateway-key"):
    from app.main import app

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _max_id() -> int:
    from sqlmodel import Session, func, select

    from app.db.models import SensorReading
    from app.db.session import engine

    with Session(engine) as s:
        return s.exec(select(func.max(SensorReading.id))).one() or 0


def _count(asset_id: str, after_id: int) -> list:
    """Rows written by this test (ids, not timestamps: avoids DB timezone semantics)."""
    from sqlmodel import Session, select

    from app.db.models import SensorReading
    from app.db.session import engine

    with Session(engine) as s:
        return s.exec(select(SensorReading).where(SensorReading.asset_id == asset_id, SensorReading.id > after_id)).all()


def test_gateway_end_to_end_all_protocols(client, tmp_path):
    from factorymind_gateway.app import Gateway
    from factorymind_gateway.config import load
    from simulators.run import MODBUS_MAP, run_mqtt, start_broker, start_modbus, start_opcua
    from simulators.signals import Plant

    mq, ua, mb = _port(), _port(), _port()
    since = _max_id()
    cfg = load(data={
        "api": {"url": "http://test", "api_key": "test-gateway-key", "flush_seconds": 0.4, "evaluate_after": False},
        "buffer_path": str(tmp_path / "buf.sqlite"), "sample_seconds": 0.3,
        "sources": [
            {"type": "mqtt", "host": "127.0.0.1", "port": mq, "topics": ["plant/+/telemetry"]},
            {"type": "opcua", "url": f"opc.tcp://127.0.0.1:{ua}/factorymind/", "interval": 0.3,
             "points": [{"asset_id": "CNC-401", "signal": "rpm", "node": "ns=2;s=CNC-401.rpm"},
                        {"asset_id": "CNC-401", "signal": "temperature_c", "node": "ns=2;s=CNC-401.temperature_c"}]},
            {"type": "modbus", "host": "127.0.0.1", "port": mb, "interval": 0.3,
             "points": [{"asset_id": "MOTOR-202", "signal": s, "address": MODBUS_MAP[("MOTOR-202", s)], "type": "float32"}
                        for s in ("current_a", "rpm", "temperature_c")]},
        ]})
    async def scenario():
        plant = Plant()
        broker = await start_broker(mq)
        ua_srv, ua_task = await start_opcua(plant, ua, 0.2)
        mb_srv, mb_task = await start_modbus(plant, mb, 0.2)
        stop = asyncio.Event()
        try:  # MQTT publishes one pump only, so each protocol is checked on its own asset
            pub = asyncio.create_task(run_mqtt(plant, "127.0.0.1", mq, 0.2, stop, assets=["PUMP-102"]))
            gw = Gateway(cfg, client=_api_client())
            await gw.start()
            await asyncio.sleep(4)
            status = gw.status()
            stop.set()
            await gw.stop()
            await pub
        finally:
            ua_task.cancel()
            mb_task.cancel()
            mb_srv.cancel()
            await ua_srv.stop()
            await broker.shutdown()
        return status

    status = asyncio.run(scenario())
    assert status["sent"] > 0 and status["post_failures"] == 0, status
    pump = _count("PUMP-102", since)
    cnc = _count("CNC-401", since)
    motor = _count("MOTOR-202", since)
    assert pump and cnc and motor, (len(pump), len(cnc), len(motor), status["sources"], status)
    assert any(abs(r.rpm - 2950) < 300 for r in pump)            # MQTT JSON
    assert any(abs(r.rpm - 12000) < 1200 for r in cnc)           # OPC-UA
    assert any(abs(r.current_a - 88) < 9 for r in motor)          # Modbus float32 registers
    assert all(r.vibration_mm_s == 0 for r in cnc)                # signals not mapped are not invented


def test_store_and_forward_survives_outage(client, tmp_path):
    from factorymind_gateway.buffer import Buffer
    from factorymind_gateway.config import ApiConfig
    from factorymind_gateway.poster import Poster

    buf = Buffer(str(tmp_path / "b.sqlite"))
    rows = [{"asset_id": "PUMP-101", "vibration_mm_s": 2.5, "temperature_c": 60.0} for _ in range(25)]
    buf.put(rows)
    down = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("down", request=r))),
                             base_url="http://test")
    p = Poster(ApiConfig(api_key="test-gateway-key", batch_size=10, evaluate_after=False), buf, down)
    assert asyncio.run(p.flush()) == 0 and len(buf) == 25 and p.failures == 1
    # buffer is on disk: a restarted gateway picks it up
    buf.close()
    buf2 = Buffer(str(tmp_path / "b.sqlite"))
    assert len(buf2) == 25
    buf2.put([{"asset_id": "NOPE-999", "rpm": 1.0}])  # unknown asset must not block the queue
    p2 = Poster(ApiConfig(api_key="test-gateway-key", batch_size=10, evaluate_after=False), buf2, _api_client())
    assert asyncio.run(p2.flush()) == 25
    assert len(buf2) == 0 and p2.rejected == 1


def test_wrong_api_key_keeps_data(client, tmp_path):
    from factorymind_gateway.buffer import Buffer
    from factorymind_gateway.config import ApiConfig
    from factorymind_gateway.poster import Poster

    buf = Buffer(str(tmp_path / "k.sqlite"))
    buf.put([{"asset_id": "PUMP-101", "rpm": 2950.0}])
    p = Poster(ApiConfig(api_key="wrong"), buf, _api_client())
    assert asyncio.run(p.flush()) == 0 and len(buf) == 1 and "api_key" in p.last_error


def test_buffer_cap_and_aggregator_staleness(tmp_path):
    from factorymind_gateway.aggregator import Aggregator
    from factorymind_gateway.buffer import Buffer
    from factorymind_gateway.config import load

    b = Buffer(str(tmp_path / "c.sqlite"), max_rows=10)
    b.put([{"i": i} for i in range(15)])
    assert len(b) == 10 and b.dropped == 5 and b.peek(1)[0][1] == {"i": 5}
    t = [0.0]
    a = Aggregator(stale_seconds=5, clock=lambda: t[0])
    a.update("PUMP-101", "temperature_c", 61)
    a.update("PUMP-101", "rpm", "nan")
    a.update("PUMP-101", "bogus", 1)
    t[0] = 3
    a.update("PUMP-101", "vibration_mm_s", 2.2)
    snap = a.snapshot()[0]
    assert snap["temperature_c"] == 61 and "rpm" not in snap and "bogus" not in snap
    t[0] = 7  # temperature now stale, vibration still fresh
    assert "temperature_c" not in a.snapshot()[0]
    with pytest.raises(ValueError):
        load(data={"sources": [{"type": "modbus", "points": [{"asset_id": "X", "signal": "pressure", "address": 0}]}]})
