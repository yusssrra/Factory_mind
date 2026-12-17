"""Persistent vector store + BM25 keyword index in one place.

Kept dependency-free (numpy only) so it runs anywhere; for a few hundred thousand chunks this
brute-force cosine search is still milliseconds. Swap for Chroma/Qdrant/pgvector by
implementing the same `add / search / delete_source` methods.
"""
from __future__ import annotations

import json
import math
import threading
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np

from app.rag.chunker import Chunk
from app.rag.embeddings import normalise


class BM25:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs: list[Counter] = []
        self.lengths: list[int] = []
        self.df: Counter = Counter()

    def build(self, texts: list[str]) -> None:
        self.docs = [Counter(normalise(t)) for t in texts]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.df = Counter()
        for d in self.docs:
            self.df.update(d.keys())

    def scores(self, query: str) -> np.ndarray:
        n = len(self.docs)
        out = np.zeros(n, dtype=np.float32)
        if not n:
            return out
        avg = sum(self.lengths) / n
        for term in set(normalise(query)):
            df = self.df.get(term)
            if not df:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, d in enumerate(self.docs):
                tf = d.get(term)
                if tf:
                    out[i] += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * self.lengths[i] / avg))
        return out


class VectorStore:
    def __init__(self, directory: Path, signature: str):
        self.dir = directory
        self.signature = signature
        self.chunks: list[Chunk] = []
        self.vectors: np.ndarray | None = None
        self.bm25 = BM25()
        self._lock = threading.Lock()
        self._load()

    # ---------- persistence ----------
    def _load(self) -> None:
        meta_p, chunks_p, vec_p = self.dir / "meta.json", self.dir / "chunks.json", self.dir / "vectors.npy"
        if not (meta_p.exists() and chunks_p.exists() and vec_p.exists()):
            return
        meta = json.loads(meta_p.read_text())
        if meta.get("signature") != self.signature:
            # embedder changed -> index is stale; caller should re-ingest
            return
        self.chunks = [Chunk(**c) for c in json.loads(chunks_p.read_text())]
        self.vectors = np.load(vec_p)
        self.bm25.build([c.embed_text for c in self.chunks])

    def _save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "chunks.json").write_text(json.dumps([asdict(c) for c in self.chunks]))
        np.save(self.dir / "vectors.npy", self.vectors if self.vectors is not None else np.zeros((0, 1), np.float32))
        (self.dir / "meta.json").write_text(json.dumps({"signature": self.signature, "count": len(self.chunks)}))

    # ---------- mutation ----------
    def add(self, chunks: list[Chunk], vectors: np.ndarray) -> int:
        with self._lock:
            existing = {c.id for c in self.chunks}
            keep = [i for i, c in enumerate(chunks) if c.id not in existing]
            if not keep:
                return 0
            new_chunks = [chunks[i] for i in keep]
            new_vecs = vectors[keep]
            self.chunks.extend(new_chunks)
            self.vectors = new_vecs if self.vectors is None or not len(self.vectors) else np.vstack([self.vectors, new_vecs])
            self.bm25.build([c.embed_text for c in self.chunks])
            self._save()
            return len(new_chunks)

    def delete_source(self, source: str) -> int:
        with self._lock:
            mask = [c.source != source for c in self.chunks]
            removed = mask.count(False)
            if removed:
                self.chunks = [c for c, k in zip(self.chunks, mask) if k]
                self.vectors = self.vectors[np.array(mask)] if self.vectors is not None else None
                self.bm25.build([c.embed_text for c in self.chunks])
                self._save()
            return removed

    def clear(self) -> None:
        with self._lock:
            self.chunks, self.vectors = [], None
            self.bm25 = BM25()
            self._save()

    # ---------- search ----------
    def _mask(self, filters: dict | None) -> np.ndarray:
        n = len(self.chunks)
        if not filters:
            return np.ones(n, dtype=bool)
        m = np.ones(n, dtype=bool)
        for key, allowed in filters.items():
            if allowed is None:
                continue
            allowed_set = set(allowed) if isinstance(allowed, (list, tuple, set)) else {allowed}
            m &= np.array([c.metadata.get(key, "") in allowed_set for c in self.chunks])
        return m

    def dense_search(self, qvec: np.ndarray, k: int, filters: dict | None = None) -> list[tuple[int, float]]:
        if self.vectors is None or not len(self.chunks):
            return []
        sims = self.vectors @ qvec
        sims[~self._mask(filters)] = -np.inf
        idx = np.argsort(-sims)[:k]
        return [(int(i), float(sims[i])) for i in idx if np.isfinite(sims[i])]

    def keyword_search(self, query: str, k: int, filters: dict | None = None) -> list[tuple[int, float]]:
        if not self.chunks:
            return []
        s = self.bm25.scores(query)
        s[~self._mask(filters)] = -np.inf
        idx = np.argsort(-s)[:k]
        return [(int(i), float(s[i])) for i in idx if np.isfinite(s[i]) and s[i] > 0]

    def stats(self) -> dict:
        by_source = Counter(c.source for c in self.chunks)
        by_type = Counter(c.metadata.get("doc_type", "other") for c in self.chunks)
        return {"chunks": len(self.chunks), "sources": len(by_source), "by_doc_type": dict(by_type)}
