"""Heading-aware chunking.

Manuals are hierarchical (Chapter > Troubleshooting > "High vibration"). We split on Markdown
headings first so each chunk keeps its section path as context, then pack paragraphs up to
`chunk_size` characters with `overlap` characters carried into the next chunk.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from app.rag.loaders import RawDocument

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass
class Chunk:
    id: str
    text: str
    source: str
    section: str
    metadata: dict = field(default_factory=dict)

    @property
    def embed_text(self) -> str:
        """Text used for embedding / BM25: title + section path + body improves recall."""
        title = self.metadata.get("title", "")
        return f"{title}\n{self.section}\n{self.text}"


def _split_sections(text: str) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []
    path: list[str] = []
    buf: list[str] = []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            sections.append((" > ".join(path), body))
        buf.clear()

    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            level = len(m.group(1))
            path[:] = path[: level - 1] + [m.group(2).strip()]
        else:
            buf.append(line)
    flush()
    return sections or [("", text.strip())]


def _split_long(text: str, size: int) -> list[str]:
    """Split an over-long paragraph on line breaks (list items), then sentences, then hard cut,
    so a numbered procedure step is never cut mid-sentence."""
    for sep in (r"\n", r"(?<=[.!?])\s+"):
        units = [u for u in re.split(sep, text) if u.strip()]
        if len(units) > 1 and all(len(u) <= size for u in units):
            out, cur = [], ""
            joiner = "\n" if sep == r"\n" else " "
            for u in units:
                if cur and len(cur) + len(u) + 1 > size:
                    out.append(cur)
                    cur = u
                else:
                    cur = f"{cur}{joiner}{u}" if cur else u
            return out + ([cur] if cur else [])
        if len(units) > 1:
            return [p for u in units for p in (_split_long(u, size) if len(u) > size else [u])]
    return [text[i : i + size] for i in range(0, len(text), size)]


def _pack(paragraphs: list[str], size: int, overlap: int) -> list[str]:
    out: list[str] = []
    cur = ""
    for para in paragraphs:
        pieces = _split_long(para, size) if len(para) > size else [para]
        for piece in pieces:
            if cur and len(cur) + len(piece) + 2 > size:
                out.append(cur.strip())
                tail = cur[-overlap:] if overlap else ""
                # start overlap at a word boundary
                tail = tail[tail.find(" ") + 1 :] if " " in tail else tail
                cur = tail + "\n\n" + piece
            else:
                cur = f"{cur}\n\n{piece}" if cur else piece
    if cur.strip():
        out.append(cur.strip())
    return out


def chunk_document(doc: RawDocument, size: int = 700, overlap: int = 120) -> list[Chunk]:
    chunks: list[Chunk] = []
    for section, body in _split_sections(doc.text):
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        for i, piece in enumerate(_pack(paragraphs, size, overlap)):
            digest = hashlib.sha1(f"{doc.source}|{doc.metadata.get('page', '')}|{section}|{i}|{piece}".encode(), usedforsecurity=False).hexdigest()[:16]
            chunks.append(Chunk(id=digest, text=piece, source=doc.source, section=section, metadata=dict(doc.metadata)))
    return chunks
