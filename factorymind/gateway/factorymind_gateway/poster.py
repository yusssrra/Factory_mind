from __future__ import annotations

import logging

import httpx

from factorymind_gateway.buffer import Buffer
from factorymind_gateway.config import ApiConfig

log = logging.getLogger("factorymind.gateway")


class Poster:
    """Drains the buffer to the API. 2xx -> rows deleted; 4xx on a batch (e.g. unknown asset) -> rows are dropped
    one by one so one bad mapping can't block the queue; network errors / 5xx -> kept for the next attempt."""

    def __init__(self, cfg: ApiConfig, buffer: Buffer, client: httpx.AsyncClient | None = None):
        self.cfg, self.buffer = cfg, buffer
        self.client = client or httpx.AsyncClient(base_url=cfg.url, timeout=cfg.timeout)
        self.sent = self.rejected = self.failures = 0
        self.last_error = ""

    async def _post(self, rows: list[dict]) -> httpx.Response:
        return await self.client.post("/api/sensors/ingest", json=rows, params={"evaluate_after": self.cfg.evaluate_after},
                                      headers={"X-API-Key": self.cfg.api_key})

    async def flush(self) -> int:
        """Send everything buffered. Returns rows delivered; stops at the first transport/server failure."""
        delivered = 0
        while True:
            batch = self.buffer.peek(self.cfg.batch_size)
            if not batch:
                return delivered
            ids, rows = [i for i, _ in batch], [r for _, r in batch]
            try:
                r = await self._post(rows)
            except httpx.HTTPError as e:
                self.failures += 1
                self.last_error = f"{type(e).__name__}: {e}"
                log.warning("API unreachable, %d rows buffered: %s", len(self.buffer), e)
                return delivered
            if r.status_code < 300:
                self.buffer.ack(ids)
                delivered += len(ids)
                self.sent += len(ids)
            elif r.status_code in (401, 403):
                self.failures += 1
                self.last_error = f"HTTP {r.status_code}: check api.api_key (GATEWAY_API_KEY on the server)"
                log.error(self.last_error)
                return delivered
            elif 400 <= r.status_code < 500:
                # isolate bad rows
                for i, row in batch:
                    rr = await self._post([row])
                    if rr.status_code < 300:
                        self.sent += 1
                        delivered += 1
                    elif rr.status_code >= 500:
                        return delivered
                    else:
                        self.rejected += 1
                        self.last_error = f"rejected {row.get('asset_id')}: {rr.text[:200]}"
                        log.warning(self.last_error)
                    self.buffer.ack([i])
            else:
                self.failures += 1
                self.last_error = f"HTTP {r.status_code}"
                return delivered

    async def aclose(self) -> None:
        await self.client.aclose()
