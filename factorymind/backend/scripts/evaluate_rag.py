"""Retrieval evaluation: Hit-rate@k and MRR on a labelled question set.

    python -m scripts.evaluate_rag            # uses data/eval/questions.jsonl

Each line: {"question": ..., "asset_type": ... (optional), "expect_source": "file.md", "expect_section": "substring"}
Use it to compare embedders (EMBEDDING_PROVIDER=hashing vs sentence-transformers), chunk sizes and reranking,
and put the numbers in your SIH presentation.
"""
from __future__ import annotations

import json
import time

from app.config import settings
from app.rag.pipeline import get_rag


def main(k: int = 5, file: str = "questions.jsonl") -> dict:
    from app.rag.multilingual import detect_language, to_english_query
    from app.rag.pipeline import infer_asset_type

    path = settings.data_dir / "eval" / file
    items = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    rag = get_rag()
    hits_at_k, rr, latencies = 0, 0.0, []
    for it in items:
        t0 = time.perf_counter()
        q, _ = to_english_query(it["question"], detect_language(it["question"]), None)
        hits = rag.retrieve(q, asset_type=it.get("asset_type") or infer_asset_type(q), k=k)
        latencies.append((time.perf_counter() - t0) * 1000)
        rank = next(
            (i for i, h in enumerate(hits, 1)
             if h.chunk.source == it["expect_source"] and it.get("expect_section", "").lower() in h.chunk.section.lower()),
            None,
        )
        ok = rank is not None
        hits_at_k += ok
        rr += 1 / rank if ok else 0
        print(f"{'OK ' if ok else 'MISS'} rank={rank}  {it['question']}")
    n = len(items)
    print(f"\nEmbedder: {rag.embedder.signature} | chunk_size={settings.chunk_size} | reranker={settings.use_reranker}")
    print(f"Hit-rate@{k}: {hits_at_k / n:.2%}   MRR: {rr / n:.3f}   avg latency: {sum(latencies) / n:.1f} ms  (n={n})")
    return {"file": file, "hit_rate": round(hits_at_k / n, 3), "mrr": round(rr / n, 3), "n": n}


if __name__ == "__main__":
    import sys

    main(file=sys.argv[1] if len(sys.argv) > 1 else "questions.jsonl")
