"""MQTT source (paho-mqtt). Two payload styles, both common on plant brokers:

  JSON object per asset   topic: plant/PUMP-101/telemetry  payload: {"vibration_mm_s": 3.1, "temperature_c": 61}
                          (an "asset_id" field in the payload wins over the topic)
  one value per topic     topic: plant/PUMP-101/vibration  payload: 3.1      (signal name via `signal_map`)

  - type: mqtt
    host: broker.local
    port: 1883
    username: ${MQTT_USER:-}
    password: ${MQTT_PASSWORD:-}
    tls: false
    topics: ["plant/+/telemetry", "plant/+/+"]
    asset_from_topic: 1          # index of the topic level holding the asset id
    signal_map: {vibration: vibration_mm_s, temp: temperature_c, current: current_a, pressure: pressure_bar, speed: rpm}
"""
from __future__ import annotations

import asyncio
import json
import logging

import paho.mqtt.client as mqtt

from factorymind_gateway import SIGNALS

log = logging.getLogger("factorymind.gateway.mqtt")


class MqttSource:
    def __init__(self, spec: dict, emit):
        self.spec, self.emit = spec, emit
        self.signal_map = {**{s: s for s in SIGNALS}, **spec.get("signal_map", {})}
        self.received = 0
        self.connected = asyncio.Event()

    def handle(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        idx = int(self.spec.get("asset_from_topic", 1))
        asset = parts[idx] if len(parts) > idx else None
        text = payload.decode("utf-8", errors="replace").strip()
        try:
            data = json.loads(text)
        except ValueError:
            data = text
        if isinstance(data, dict):
            asset = data.get("asset_id", asset)
            for k, v in data.items():
                if k in self.signal_map:
                    self.emit(asset, self.signal_map[k], v)
                    self.received += 1
        else:
            sig = self.signal_map.get(parts[-1])
            if sig:
                self.emit(asset, sig, data)
                self.received += 1

    async def __call__(self) -> None:
        loop = asyncio.get_running_loop()
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=self.spec.get("client_id", "factorymind-gateway"))
        if self.spec.get("username"):
            c.username_pw_set(self.spec["username"], self.spec.get("password") or None)
        if self.spec.get("tls"):
            c.tls_set()

        def on_connect(client, userdata, flags, rc, props=None):
            for t in self.spec.get("topics", ["plant/+/telemetry"]):
                client.subscribe(t, qos=int(self.spec.get("qos", 1)))
            loop.call_soon_threadsafe(self.connected.set)
            log.info("MQTT connected to %s", self.spec.get("host"))

        c.on_connect = on_connect
        c.on_message = lambda client, u, m: loop.call_soon_threadsafe(self.handle, m.topic, m.payload)
        c.reconnect_delay_set(1, 30)
        c.connect_async(self.spec.get("host", "localhost"), int(self.spec.get("port", 1883)), keepalive=30)
        c.loop_start()  # paho reconnects on its own
        try:
            while True:
                await asyncio.sleep(3600)
        finally:
            c.loop_stop()
            c.disconnect()
