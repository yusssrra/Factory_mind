from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from factorymind_gateway import sources
from factorymind_gateway.aggregator import Aggregator
from factorymind_gateway.buffer import Buffer
from factorymind_gateway.config import GatewayConfig
from factorymind_gateway.poster import Poster

log = logging.getLogger("factorymind.gateway")


class Gateway:
    def __init__(self, cfg: GatewayConfig, client=None):
        self.cfg = cfg
        self.agg = Aggregator(cfg.stale_seconds)
        self.buffer = Buffer(cfg.buffer_path, cfg.buffer_max_rows)
        self.poster = Poster(cfg.api, self.buffer, client)
        self.sources = [sources.make(s, self.agg.update) for s in cfg.sources]
        self._tasks: list[asyncio.Task] = []
        self.started = time.time()

    def status(self) -> dict:
        return {"uptime_s": round(time.time() - self.started), "buffered": len(self.buffer), "sent": self.poster.sent,
                "rejected": self.poster.rejected, "post_failures": self.poster.failures, "dropped": self.buffer.dropped,
                "last_error": self.poster.last_error, "signal_updates": self.agg.updates,
                "sources": [{"type": s.spec["type"], **{k: getattr(s, k) for k in ("received", "reads", "errors") if hasattr(s, k)}}
                            for s in self.sources]}

    async def _sample_loop(self):
        while True:
            await asyncio.sleep(self.cfg.sample_seconds)
            self.buffer.put(self.agg.snapshot())

    async def _flush_loop(self):
        while True:
            await asyncio.sleep(self.cfg.api.flush_seconds)
            await self.poster.flush()

    async def _status_loop(self, path: Path):
        while True:
            path.write_text(json.dumps(self.status(), indent=1))
            await asyncio.sleep(10)

    async def start(self, status_file: str | None = None):
        self._tasks = [asyncio.create_task(s()) for s in self.sources]
        self._tasks += [asyncio.create_task(self._sample_loop()), asyncio.create_task(self._flush_loop())]
        if status_file:
            self._tasks.append(asyncio.create_task(self._status_loop(Path(status_file))))

    async def stop(self):
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self.buffer.put(self.agg.snapshot())
        await self.poster.flush()  # best effort; anything left stays in the buffer for next start
        await self.poster.aclose()
        self.buffer.close()

    async def run_forever(self, status_file: str | None = None):
        await self.start(status_file)
        try:
            await asyncio.gather(*self._tasks)
        finally:
            await self.stop()
