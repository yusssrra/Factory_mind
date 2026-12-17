# FactoryMind edge gateway

Reads plant telemetry over **MQTT**, **OPC-UA** and **Modbus TCP**, keeps it in an on-disk buffer, and posts batches to the FactoryMind API (`POST /api/sensors/ingest` with an `X-API-Key` header). It is meant to run on an edge PC or an industrial PC in the plant network.

```
PLC (Modbus TCP) ─┐
OPC-UA server ────┼─> aggregator ─> SQLite outbox ─> HTTPS batches ─> FactoryMind API
MQTT broker ──────┘   (one reading per asset per period)   (store-and-forward)
```

## Run

```bash
pip install -r requirements.txt
export GATEWAY_API_KEY=...            # must equal GATEWAY_API_KEY on the API server
export FACTORYMIND_URL=http://api:8000
cp gateway.example.yaml gateway.yaml  # edit hosts and points
python -m factorymind_gateway --config gateway.yaml
```

To try it without plant hardware, start the simulators in three terminals. Each one serves the demo plant's assets:

```bash
python -m simulators.run mqtt --broker            # embedded broker on :1883, JSON per asset
python -m simulators.run opcua --port 4840        # nodes ns=2;s=<ASSET>.<signal>
python -m simulators.run modbus --port 5020       # float32 holding registers
python -m simulators.run mqtt --broker --fault PUMP-101 --fault-minutes 5   # one pump degrades
```

With Docker Compose: `docker compose --profile gateway up` (see the main README).

## Behaviour

| Situation | What happens |
|---|---|
| API down or network cut | Readings stay in the SQLite outbox (`buffer_path`) and are sent when the API is back, including after a gateway restart. |
| Outbox full (`buffer_max_rows`) | The oldest readings are dropped and counted in `dropped`. |
| One row rejected (for example an unknown asset id) | Rows are retried one at a time; only the bad row is discarded. |
| Wrong API key (401/403) | Nothing is discarded; the error is logged and shown in the status file. |
| Source disconnects | OPC-UA and Modbus reconnect with back-off up to 30 s; paho handles MQTT reconnects. |
| Signal stops updating | It is no longer carried forward after `stale_seconds`. NaN values are ignored. |

The gateway writes counters (sent, buffered, rejected, per-source reads and errors) to `gateway_status.json` every 10 s.

## Configuration

See `gateway.example.yaml`. Signals: `vibration_mm_s`, `temperature_c`, `current_a`, `pressure_bar`, `rpm`. Each point can set `scale` and `offset`.

- **Modbus types:** `uint16`, `int16`, `uint32`, `int32`, `float32`. 32-bit types use big-endian word order. Set `table: input` to read input registers.
- **MQTT payloads:** either a JSON object per asset, or one numeric value per topic with `signal_map`.

## Tests

`backend/tests/test_gateway.py` runs an MQTT broker (amqtt), an OPC-UA server (asyncua) and a Modbus server (pymodbus) in-process. It checks that values from each protocol reach the FactoryMind database. It also checks outage buffering, restart recovery, bad-row isolation and a wrong API key.

**Not yet tested** against real PLCs or brokers with TLS or certificates. The OPC-UA client supports user name and password but not certificate security policies yet.
