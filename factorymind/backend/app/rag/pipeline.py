"""RAG service: ingestion + grounded question answering with citations."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from app.config import settings
from app.llm import Message, get_llm
from app.rag.chunker import chunk_document
from app.rag.embeddings import get_embedder
from app.rag.loaders import iter_files, load_file
from app.rag.prompts import CONDENSE_QUESTION, LANGUAGES, SYSTEM_ASSISTANT, USER_TEMPLATE
from app.rag.retriever import Hit, HybridRetriever
from app.rag.vectorstore import VectorStore

log = logging.getLogger(__name__)


@dataclass
class Citation:
    n: int
    source: str
    section: str
    title: str
    doc_type: str
    snippet: str
    score: float
    page: int | None = None


@dataclass
class RAGAnswer:
    answer: str
    citations: list[Citation]
    confidence: str  # high | medium | low | none
    standalone_question: str
    provider: str
    model: str
    used_citations: list[int] = field(default_factory=list)
    graph: list[dict] = field(default_factory=list)  # ranked failure modes from GraphRAG
    detected_language: str = "en"
    retrieval_query: str = ""
    translation: str = "none"


class RAGService:
    def __init__(self):
        self.embedder = get_embedder()
        self.store = VectorStore(settings.index_dir, self.embedder.signature)
        self.retriever = HybridRetriever(self.store, self.embedder)
        self.llm = get_llm()

    # ------------------------------------------------------------------ ingestion
    def ingest_file(self, path: Path, data: bytes | None = None, extra_meta: dict | None = None) -> int:
        docs = load_file(path, data)
        chunks = []
        for d in docs:
            if extra_meta:
                d.metadata.update({k: v for k, v in extra_meta.items() if v})
            chunks.extend(chunk_document(d, settings.chunk_size, settings.chunk_overlap))
        if not chunks:
            return 0
        self.store.delete_source(path.name)  # re-ingest replaces old version
        vectors = self.embedder.embed([c.embed_text for c in chunks])
        return self.store.add(chunks, vectors)

    def ingest_directory(self, root: Path) -> dict[str, int]:
        report = {}
        for p in iter_files(root):
            try:
                report[str(p.relative_to(root))] = self.ingest_file(p)
            except Exception:  # keep going on bad files
                log.exception("Failed to ingest %s", p)
                report[str(p.relative_to(root))] = -1
        return report

    # ------------------------------------------------------------------ query
    def _condense(self, question: str, history: list[dict]) -> str:
        if not history or not self.llm.is_generative:
            return question
        convo = "\n".join(f"{h['role']}: {h['content'][:400]}" for h in history[-6:])
        try:
            resp = self.llm.chat([Message("user", CONDENSE_QUESTION.format(history=convo, question=question))])
            q = resp.text.strip().strip('"')
            return q if 5 < len(q) < 400 else question
        except Exception:
            return question

    @staticmethod
    def _format_context(hits: list[Hit]) -> str:
        blocks = []
        for i, h in enumerate(hits, start=1):
            m = h.chunk.metadata
            label = f"{m.get('title', h.chunk.source)}"
            if h.chunk.section:
                label += f" > {h.chunk.section}"
            if m.get("page"):
                label += f" (p.{m['page']})"
            blocks.append(f"[{i}] {label} [{m.get('doc_type', 'doc')}]\n{h.chunk.text}")
        return "\n\n".join(blocks)

    def retrieve(self, question: str, asset_type: str | None = None, k: int | None = None, doc_types=None) -> list[Hit]:
        return self.retriever.retrieve(question, k=k, asset_type=asset_type, doc_types=doc_types)

    # ------------------------------------------------------------------ GraphRAG
    def graph_augment(self, question: str, hits: list[Hit], asset_type: str | None, asset_id: str | None,
                      evidence: list | None) -> tuple[list[Hit], str, list[dict]]:
        """Entity-link the question, rank failure modes on the knowledge graph, pull in the manual
        sections the graph links to (graph-guided retrieval) and build a citable graph-facts passage."""
        if not settings.use_graph_rag:
            return hits, "", []
        from app.graph import get_graph

        g = get_graph()
        linked = g.link_entities(question, asset_type)
        if not asset_type and linked.codes:
            asset_type = linked.codes[0]["asset_type"]
        if not asset_type:
            return hits, "", []
        ev = list(evidence or []) + linked.symptoms
        ranked = g.rank_failure_modes(asset_type, ev, asset_id=asset_id) if ev else []
        if not ranked and not linked.codes:
            return hits, "", []
        have = {h.chunk.id for h in hits}
        extra: list[Hit] = []
        for src, section in g.doc_refs(ranked, top=2):
            for c in self.store.chunks:
                if c.source == src and section.lower() in c.section.lower() and c.id not in have:
                    extra.append(Hit(c, 0.5, 0.0, 0.0))
                    have.add(c.id)
                    break
        block = g.context_block(ranked, asset_id or asset_type.replace("_", " "), linked.codes)
        return hits + extra, block, ranked

    def prepare(
        self,
        question: str,
        *,
        history: list[dict] | None = None,
        asset_type: str | None = None,
        asset_id: str | None = None,
        asset_context: str | None = None,
        evidence: list | None = None,
        language: str = "auto",
    ) -> Prepared:
        """Everything up to (not including) generation: language detection + query translation, condensing,
        hybrid retrieval, GraphRAG, prompt assembly."""
        from app.rag.multilingual import detect_language, to_english_query

        detected = detect_language(question)
        answer_lang = (detected.split("-")[0] if detected != "en" else "en") if language in ("auto", "", None) else language
        standalone = self._condense(question, history or [])
        query, method = to_english_query(standalone, detected, self.llm)
        asset_type = asset_type or infer_asset_type(query)
        hits = self.retrieve(query, asset_type=asset_type)
        if method != "none" and self.embedder.name != "hashing":
            # multilingual embedders can match the original wording too
            extra = [h for h in self.retrieve(standalone, asset_type=asset_type) if h.chunk.id not in {x.chunk.id for x in hits}]
            hits = (hits + extra)[: max(len(hits), settings.top_k)]
        hits, graph_block, ranked = self.graph_augment(query, hits, asset_type, asset_id, evidence)
        if graph_block:
            from app.rag.chunker import Chunk

            gchunk = Chunk("graph", graph_block, "knowledge-graph", "GraphRAG reasoning",
                           {"title": "Maintenance knowledge graph", "doc_type": "graph"})
            hits = [*hits, Hit(gchunk, 1.0, 1.0, 1.0)]
        citations = [
            Citation(n=i, source=h.chunk.source, section=h.chunk.section, title=h.chunk.metadata.get("title", h.chunk.source),
                     doc_type=h.chunk.metadata.get("doc_type", "doc"), snippet=h.chunk.text[:360], score=round(h.score, 3),
                     page=h.chunk.metadata.get("page"))
            for i, h in enumerate(hits, start=1)
        ]
        graph_summary = [{"id": r["id"], "name": r["name"], "component": r["component"], "likelihood": r["likelihood"],
                          "matched": [m["name"] for m in r["matched"]], "history": r["history"], "paths": r["paths"],
                          "procedure": (r["procedure"] or {}).get("name")} for r in ranked]
        doc_hits = [h for h in hits if h.chunk.source != "knowledge-graph"]
        msgs: list[Message] = []
        if doc_hits or ranked:
            asset_block = f"<asset>\n{asset_context}\n</asset>\n\n" if asset_context else ""
            msgs = [Message("system", SYSTEM_ASSISTANT.format(language=LANGUAGES.get(answer_lang, "English")))]
            for h in (history or [])[-4:]:
                msgs.append(Message(h["role"], h["content"][:1500]))
            # the user's original words are kept next to the English retrieval query so the LLM answers what was asked
            q = standalone if query == standalone else f"{standalone}\n(English: {query})"
            msgs.append(Message("user", USER_TEMPLATE.format(asset_block=asset_block, context=self._format_context(hits), question=q)))
        return Prepared(standalone, query, method, detected, answer_lang, hits, citations, graph_summary,
                        self.retriever.confidence(doc_hits) if doc_hits or ranked else "none", msgs)

    def finish(self, prep: Prepared, text: str, provider: str, model: str) -> RAGAnswer:
        from app.rag.multilingual import offline_note

        if provider == "extractive" and prep.answer_language not in ("en", None):
            text = f"{offline_note(prep.answer_language)}\n{text}".strip()
        used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(prep.hits)})
        return RAGAnswer(text, prep.citations, prep.confidence, prep.standalone, provider, model, used, prep.graph,
                         detected_language=prep.detected_language, retrieval_query=prep.query, translation=prep.method)

    NOT_FOUND = ("I couldn't find anything about this in the plant knowledge base. Upload the OEM manual "
                 "or SOP for this equipment, or escalate to the maintenance engineer on shift.")

    def answer(self, question: str, **kw) -> RAGAnswer:
        prep = self.prepare(question, **kw)
        if not prep.messages:
            return self.finish(prep, self.NOT_FOUND, self.llm.primary.name, self.llm.primary.model)
        resp = self.llm.chat(prep.messages)
        return self.finish(prep, resp.text, resp.provider, resp.model)

    def stream(self, prep: Prepared):
        """Yields text deltas; the router falls back to the offline provider if the LLM fails before the first token."""
        if not prep.messages:
            yield self.NOT_FOUND, self.llm.primary.name, self.llm.primary.model
            return
        yield from self.llm.stream(prep.messages)


EQUIPMENT_WORDS = [("centrifugal_pump", ("pump",)), ("induction_motor", ("motor",)), ("air_compressor", ("compressor",)),
                   ("cnc_spindle", ("spindle", "cnc", "vmc", "machining")), ("conveyor", ("conveyor",))]


def infer_asset_type(query: str) -> str | None:
    """When no machine is selected, scope retrieval to the first equipment type the question names."""
    q = query.lower()
    found = [(q.find(w), t) for t, words in EQUIPMENT_WORDS for w in words if re.search(rf"\b{w}s?\b", q)]
    return min(found)[1] if found else None


@dataclass
class Prepared:
    standalone: str
    query: str
    method: str
    detected_language: str
    answer_language: str
    hits: list
    citations: list
    graph: list
    confidence: str
    messages: list


@lru_cache(maxsize=1)
def get_rag() -> RAGService:
    return RAGService()
