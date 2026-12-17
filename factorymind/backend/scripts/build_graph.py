"""(Re)build the maintenance knowledge graph.

    python -m scripts.build_graph                 # ontology + machines + work history
    python -m scripts.build_graph --llm-extract   # + LLM triple extraction from manual chunks (needs a generative LLM)

With GRAPH_BACKEND=neo4j the graph is written to Neo4j - open http://localhost:7474 and try docs/graph_queries.cypher.
"""
from __future__ import annotations

import argparse

from sqlmodel import Session

from app.db.session import engine, init_db
from app.graph import get_graph
from app.graph.builder import build_graph, extract_with_llm
from app.llm import get_llm
from app.rag.pipeline import get_rag


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm-extract", action="store_true")
    args = ap.parse_args()
    init_db()
    g = get_graph().g
    with Session(engine) as s:
        print(build_graph(g, s))
    if args.llm_extract:
        llm = get_llm()
        if not llm.is_generative:
            raise SystemExit("--llm-extract needs LLM_PROVIDER set to a generative model (ollama, groq, openai, ...)")
        n = extract_with_llm(g, llm, get_rag().store.chunks)
        print(f"LLM extraction added {n} validated relationships")
        print(g.stats())


if __name__ == "__main__":
    main()
