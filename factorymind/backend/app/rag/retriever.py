"""Hybrid retriever: dense (semantic) + BM25 (exact part numbers, error codes) fused with
Reciprocal Rank Fusion, scoped by asset type, optionally re-ranked by a cross-encoder."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from functools import lru_cache

from app.config import settings
from app.rag.chunker import Chunk
from app.rag.embeddings import Embedder
from app.rag.vectorstore import VectorStore

log = logging.getLogger(__name__)
SPEC_QUESTION = re.compile(r"\b(how (much|many|long|often|tight)|what (torque|clearance|gap|interval|quantity|pressure|"
                           r"setting|limit|size|grade)|specification|spec|torque|clearance|tolerance|interval)\b", re.I)


@dataclass
class Hit:
    chunk: Chunk
    score: float  # fused score, 0..1 normalised
    dense: float
    keyword: float


@lru_cache(maxsize=1)
def _cross_encoder():
    try:
        from sentence_transformers import CrossEncoder

        return CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
    except Exception as e:  # pragma: no cover - optional
        log.warning("Reranker unavailable: %s", e)
        return None


class HybridRetriever:
    def __init__(self, store: VectorStore, embedder: Embedder, rrf_k: int = 60):
        self.store = store
        self.embedder = embedder
        self.rrf_k = rrf_k

    def retrieve(
        self,
        query: str,
        k: int | None = None,
        asset_type: str | None = None,
        doc_types: list[str] | None = None,
    ) -> list[Hit]:
        k = k or settings.top_k
        pool = max(k * 4, 20)
        filters: dict = {}
        if doc_types:
            filters["doc_type"] = doc_types
        if asset_type:
            # general docs (safety SOPs etc.) have asset_type "" or "general" and always apply
            filters["asset_type"] = [asset_type, "", "general"]

        dense = self.store.dense_search(self.embedder.embed_query(query), pool, filters)
        kw = self.store.keyword_search(query, pool, filters)

        fused: dict[int, float] = {}
        dense_map, kw_map = dict(dense), dict(kw)
        for rank, (i, _) in enumerate(dense):
            fused[i] = fused.get(i, 0) + 1 / (self.rrf_k + rank + 1)
        for rank, (i, _) in enumerate(kw):
            fused[i] = fused.get(i, 0) + 1 / (self.rrf_k + rank + 1)
        if not fused:
            return []
        if SPEC_QUESTION.search(query):
            # quantities and limits must come from manuals/SOPs, not from what someone wrote in a job history
            for i in fused:
                if self.store.chunks[i].metadata.get("doc_type") == "log":
                    fused[i] *= 0.6

        ranked = sorted(fused.items(), key=lambda x: x[1], reverse=True)[: max(k * 2, k)]
        best = 2 / (self.rrf_k + 1)  # score of a doc ranked #1 in both lists
        hits = [
            Hit(self.store.chunks[i], s / best, dense_map.get(i, 0.0), kw_map.get(i, 0.0)) for i, s in ranked
        ]

        if settings.use_reranker and (ce := _cross_encoder()) is not None:
            scores = ce.predict([(query, h.chunk.text) for h in hits])
            for h, s in zip(hits, scores):
                h.score = float(1 / (1 + pow(2.718281828, -float(s))))
            hits.sort(key=lambda h: h.score, reverse=True)

        floor = self.dense_floor
        return [h for h in hits if h.keyword > 0 or h.dense >= floor][:k]

    @property
    def dense_floor(self) -> float:
        if settings.min_dense:
            return float(settings.min_dense)
        return 0.15 if self.embedder.name == "hashing" else 0.35

    def confidence(self, hits: list[Hit]) -> str:
        if not hits:
            return "none"
        top = max(hits, key=lambda h: h.dense)
        strong = self.dense_floor * 2
        if top.keyword > 0 and top.dense >= strong and len(hits) >= 2:
            return "high"
        if top.keyword > 0 or top.dense >= strong:
            return "medium"
        return "low"
