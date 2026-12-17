"""Store-and-forward buffer. Readings are written to SQLite first and deleted only after the API accepted them,
so a network or server outage loses nothing (up to buffer_max_rows, after which the oldest rows are dropped)."""
from __future__ import annotations

import json
import sqlite3
import threading


class Buffer:
    def __init__(self, path: str, max_rows: int = 500_000):
        self.max_rows = max_rows
        self._lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        self.db.commit()
        self.dropped = 0

    def put(self, readings: list[dict]) -> None:
        if not readings:
            return
        with self._lock:
            self.db.executemany("INSERT INTO outbox(body) VALUES (?)", [(json.dumps(r),) for r in readings])
            over = self._count() - self.max_rows
            if over > 0:
                self.db.execute("DELETE FROM outbox WHERE id IN (SELECT id FROM outbox ORDER BY id LIMIT ?)", (over,))
                self.dropped += over
            self.db.commit()

    def peek(self, n: int) -> list[tuple[int, dict]]:
        with self._lock:
            rows = self.db.execute("SELECT id, body FROM outbox ORDER BY id LIMIT ?", (n,)).fetchall()
        return [(i, json.loads(b)) for i, b in rows]

    def ack(self, ids: list[int]) -> None:
        if not ids:
            return
        with self._lock:
            self.db.execute(f"DELETE FROM outbox WHERE id IN ({','.join('?' * len(ids))})", ids)
            self.db.commit()

    def _count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def __len__(self) -> int:
        with self._lock:
            return self._count()

    def close(self) -> None:
        self.db.close()
