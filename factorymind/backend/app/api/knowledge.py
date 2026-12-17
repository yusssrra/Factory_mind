from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlmodel import Session, delete, select

from app.auth import require
from app.config import settings
from app.db.models import Document
from app.db.session import get_session
from app.rag.loaders import SUPPORTED
from app.rag.pipeline import get_rag

router = APIRouter(prefix="/api/documents", tags=["knowledge base"])
UPLOAD_DIR = settings.data_dir / "uploads"
MAX_BYTES = 25 * 1024 * 1024


@router.get("")
def list_documents(session: Session = Depends(get_session)):
    return session.exec(select(Document).order_by(Document.uploaded_at.desc())).all()


@router.get("/stats")
def stats():
    rag = get_rag()
    return {**rag.store.stats(), "embedder": rag.embedder.signature}


@router.post("/upload", dependencies=[Depends(require("planner"))])
async def upload(
    file: UploadFile = File(...),
    doc_type: str = Form("manual"),
    asset_type: str = Form(""),
    session: Session = Depends(get_session),
):
    name = Path(file.filename or "upload").name
    if Path(name).suffix.lower() not in SUPPORTED:
        raise HTTPException(400, f"Unsupported file type. Allowed: {', '.join(sorted(SUPPORTED))}")
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File too large (25 MB max)")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOAD_DIR / name).write_bytes(data)
    n = get_rag().ingest_file(UPLOAD_DIR / name, data, {"doc_type": doc_type, "asset_type": asset_type})
    if n == 0:
        raise HTTPException(422, "No text could be extracted (scanned PDF? run OCR first)")
    session.exec(delete(Document).where(Document.filename == name))
    doc = Document(filename=name, doc_type=doc_type, asset_type=asset_type, num_chunks=n)
    session.add(doc)
    session.commit()
    session.refresh(doc)
    return doc


@router.delete("/{filename}", dependencies=[Depends(require("planner"))])
def remove(filename: str, session: Session = Depends(get_session)):
    removed = get_rag().store.delete_source(filename)
    uploaded = UPLOAD_DIR / Path(filename).name
    if uploaded.exists():
        uploaded.unlink()
    session.exec(delete(Document).where(Document.filename == filename))
    session.commit()
    return {"removed_chunks": removed}


@router.post("/reindex", dependencies=[Depends(require("planner"))])
def reindex():
    from app.jobs import as_dict, submit

    return as_dict(submit("reindex", {}))
