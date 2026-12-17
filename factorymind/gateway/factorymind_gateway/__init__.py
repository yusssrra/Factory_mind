"""FactoryMind edge gateway: reads plant telemetry over MQTT, OPC-UA and Modbus TCP, buffers it on disk
(store-and-forward) and posts batches to the FactoryMind API (/api/sensors/ingest, X-API-Key)."""
__version__ = "1.0.0"
SIGNALS = ("vibration_mm_s", "temperature_c", "current_a", "pressure_bar", "rpm")
