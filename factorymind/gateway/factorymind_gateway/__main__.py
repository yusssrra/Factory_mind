"""python -m factorymind_gateway --config gateway.yaml"""
import argparse
import asyncio
import logging

from factorymind_gateway.app import Gateway
from factorymind_gateway.config import load


def main():
    ap = argparse.ArgumentParser(description="FactoryMind edge gateway (MQTT / OPC-UA / Modbus -> FactoryMind API)")
    ap.add_argument("--config", default="gateway.yaml")
    ap.add_argument("--status-file", default="gateway_status.json")
    ap.add_argument("--log-level", default="INFO")
    a = ap.parse_args()
    logging.basicConfig(level=a.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(Gateway(load(a.config)).run_forever(a.status_file))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
