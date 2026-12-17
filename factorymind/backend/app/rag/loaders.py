"""Document loaders: Markdown/TXT, PDF, DOCX and CSV maintenance logs.

Each loader returns a list of RawDocument. Optional metadata can be declared at the top of a
text/markdown file as `key: value` lines inside a `---` block (front matter), e.g.

    ---
    doc_type: manual
    asset_type: centrifugal_pump
    title: KSB Etanorm Pump O&M Manual
    ---
"""
from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)
SUPPORTED = {".md", ".txt", ".pdf", ".docx", ".csv"}


@dataclass
class RawDocument:
    text: str
    source: str
    metadata: dict = field(default_factory=dict)


def _front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, text[m.end():]


def _guess_doc_type(path: Path) -> str:
    p = str(path).lower()
    if "sop" in p:
        return "sop"
    if "log" in p or "history" in p:
        return "log"
    return "manual"


def load_text(path: Path, data: bytes | None = None) -> list[RawDocument]:
    text = (data.decode("utf-8", errors="ignore") if data is not None else path.read_text(encoding="utf-8", errors="ignore"))
    meta, body = _front_matter(text)
    meta.setdefault("doc_type", _guess_doc_type(path))
    meta.setdefault("title", path.stem.replace("_", " ").replace("-", " ").title())
    return [RawDocument(body, path.name, meta)]


def _ocr_image(img) -> str:
    try:
        import pytesseract

        from app.config import settings  # noqa: F401
        langs = "eng"
        try:
            have = set(pytesseract.get_languages(config=""))
            langs = "+".join(l for l in ("eng", "hin", "mal", "tam", "tel", "kan", "ben", "guj", "mar") if l in have) or "eng"
        except Exception:
            pass
        return pytesseract.image_to_string(img, lang=langs)
    except Exception as e:  # tesseract missing
        log.warning("OCR unavailable: %s", e)
        return ""


def _table_markdown(rows: list[list]) -> str:
    rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in rows if r and any(c for c in r)]
    if len(rows) < 2:
        return ""
    head = "| " + " | ".join(rows[0]) + " |"
    sep = "|" + "---|" * len(rows[0])
    return "\n".join([head, sep] + ["| " + " | ".join(r) + " |" for r in rows[1:]])


def load_pdf(path: Path, data: bytes | None = None) -> list[RawDocument]:
    """Text layer per page; tables as Markdown (pdfplumber); scanned pages and diagram labels via OCR."""
    from pypdf import PdfReader

    raw = data if data is not None else path.read_bytes()
    reader = PdfReader(io.BytesIO(raw))
    tables: dict[int, list[str]] = {}
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            for i, page in enumerate(pdf.pages, start=1):
                found = page.extract_tables()  # ruled tables
                if not found:  # unruled tables: column alignment, accepted only if clearly tabular
                    found = [tb for tb in page.extract_tables({"vertical_strategy": "text", "horizontal_strategy": "text"})
                             if len(tb) >= 3 and len(tb[0]) >= 2 and sum(1 for r in tb if sum(1 for c in r if c) >= 2) >= 3]
                tables[i] = [t for t in (_table_markdown(tb) for tb in found) if t]
    except Exception as e:  # pdfplumber optional
        log.info("Table extraction skipped: %s", e)
    docs = []
    for i, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        meta = {"page": i, "doc_type": _guess_doc_type(path), "title": path.stem}
        if len(text.strip()) < 20:  # scanned page -> render and OCR
            try:
                import pypdfium2 as pdfium

                img = pdfium.PdfDocument(raw)[i - 1].render(scale=200 / 72).to_pil()
                text = _ocr_image(img)
                meta["ocr"] = True
            except Exception as e:
                log.warning("Could not render page %s of %s for OCR: %s", i, path.name, e)
        else:  # text page: OCR embedded figures for labels / part numbers in diagrams
            figure_text = []
            try:
                for im in list(page.images)[:4]:
                    if len(im.data) > 20_000:
                        t = _ocr_image(im.image).strip()
                        if len(t) > 15:
                            figure_text.append(" ".join(t.split()))
            except Exception:
                pass
            if figure_text:
                text += "\n\n[Figure text] " + " | ".join(figure_text)
        if tables.get(i):
            text += "\n\n" + "\n\n".join(tables[i])
        if text.strip():
            docs.append(RawDocument(text, path.name, meta))
    return docs


def load_docx(path: Path, data: bytes | None = None) -> list[RawDocument]:
    import docx  # python-docx

    d = docx.Document(io.BytesIO(data) if data is not None else str(path))
    parts = []
    for p in d.paragraphs:
        if not p.text.strip():
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        if style.startswith("heading"):
            level = "".join(ch for ch in style if ch.isdigit()) or "2"
            parts.append("#" * int(level) + " " + p.text)
        else:
            parts.append(p.text)
    for table in d.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return [RawDocument("\n\n".join(parts), path.name, {"doc_type": _guess_doc_type(path), "title": path.stem})]


def load_csv_logs(path: Path, data: bytes | None = None) -> list[RawDocument]:
    """Each maintenance-history row becomes its own small document so past fixes are retrievable."""
    text = data.decode("utf-8", errors="ignore") if data is not None else path.read_text(encoding="utf-8")
    docs = []
    for row in csv.DictReader(io.StringIO(text)):
        body = "\n".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in row.items() if v)
        docs.append(
            RawDocument(
                f"# Maintenance record {row.get('asset_id', '')} {row.get('date', '')}\n{body}",
                path.name,
                {
                    "doc_type": "log",
                    "asset_id": row.get("asset_id", ""),
                    "asset_type": row.get("asset_type", ""),
                    "title": f"Work history {row.get('asset_id', '')} ({row.get('date', '')})",
                },
            )
        )
    return docs


def load_file(path: Path, data: bytes | None = None) -> list[RawDocument]:
    ext = path.suffix.lower()
    if ext in {".md", ".txt"}:
        return load_text(path, data)
    if ext == ".pdf":
        return load_pdf(path, data)
    if ext == ".docx":
        return load_docx(path, data)
    if ext == ".csv":
        return load_csv_logs(path, data)
    raise ValueError(f"Unsupported file type: {ext}")


# configuration, models, benchmark data and test sets are not plant documentation
NOT_KNOWLEDGE = {"sensors", "graph", "public", "models", "lexicon", "eval", "samples"}


def iter_files(root: Path):
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).parts if p.is_relative_to(root) else p.parts
        if p.is_file() and p.suffix.lower() in SUPPORTED and not NOT_KNOWLEDGE.intersection(rel[:-1]):
            yield p
