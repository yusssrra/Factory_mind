"""Index documents into the FactoryMind knowledge base.

    python -m scripts.ingest                 # index everything under data/
    python -m scripts.ingest --reset         # wipe index and rebuild
    python -m scripts.ingest path/to/manual.pdf --doc-type manual --asset-type centrifugal_pump
"""
from __future__ import annotations

import argparse
from pathlib import Path

from app.config import settings
from app.db.seed import ingest_knowledge_base
from app.rag.pipeline import get_rag


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", type=Path)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--doc-type", default="manual", choices=["manual", "sop", "log", "other"])
    ap.add_argument("--asset-type", default="")
    args = ap.parse_args()

    rag = get_rag()
    if args.reset:
        rag.store.clear()
    if not args.paths:
        print(f"Indexing {settings.data_dir} ...")
        print(f"Done. {ingest_knowledge_base()} chunks in index.")
        return
    for p in args.paths:
        n = rag.ingest_file(p, extra_meta={"doc_type": args.doc_type, "asset_type": args.asset_type})
        print(f"{p.name}: {n} chunks")
    print(rag.store.stats())


if __name__ == "__main__":
    main()
