"""AI assistant: grounded answers (RAG + GraphRAG), saved conversations, token streaming, feedback, voice input."""
from __future__ import annotations

import json
from dataclasses import asdict

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.agents.monitoring import analyse, load_history
from app.auth import chat_limiter, current_user, require
from app.db.models import Alert, Asset, ChatMessage, Conversation, User, utcnow
from app.db.session import engine, get_session
from app.graph import get_graph
from app.ml.anomaly import SIGNAL_LABELS, SIGNALS
from app.rag.pipeline import get_rag
from app.schemas import ChatResponse, SearchHit

router = APIRouter(prefix="/api", tags=["assistant"])


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    asset_id: str | None = None
    language: str = "auto"  # auto = answer in the language of the question
    conversation_id: int | None = None
    history: list[dict] = []  # used only when no conversation_id (stateless clients)


def asset_context(session: Session, asset: Asset) -> str:
    lines = [
        f"Asset {asset.id}: {asset.name} ({asset.asset_type.replace('_', ' ')}, {asset.manufacturer} {asset.model})",
        f"Location: {asset.location}; criticality: {asset.criticality}; status: {asset.status}; "
        f"health: {asset.health_score:.0f}/100; estimated RUL: {asset.rul_days if asset.rul_days is not None else 'no degradation trend'} days",
    ]
    hist = load_history(session, asset.id, limit=24 * 14)
    if len(hist):
        recent, base = hist[-6:].mean(axis=0), hist[:72].mean(axis=0)
        lines.append("Live vs baseline: " + "; ".join(
            f"{SIGNAL_LABELS[s]} {r:.2f} (normal {b:.2f})" for s, r, b in zip(SIGNALS, recent, base) if b))
    alerts = session.exec(select(Alert).where(Alert.asset_id == asset.id, Alert.acknowledged == False)).all()  # noqa: E712
    for a in alerts[:5]:
        lines.append(f"Open alert [{a.severity}]: {a.message}")
    return "\n".join(lines)


def _conversation(session: Session, req: ChatRequest, user: User) -> tuple[Conversation, list[dict]]:
    if req.conversation_id:
        conv = session.get(Conversation, req.conversation_id)
        if not conv or conv.username != user.username:
            raise HTTPException(404, "Conversation not found")
        msgs = session.exec(select(ChatMessage).where(ChatMessage.conversation_id == conv.id).order_by(ChatMessage.ts)).all()
        history = [{"role": m.role, "content": m.content} for m in msgs][-8:]
    else:
        conv = Conversation(username=user.username, title=req.question[:80], asset_id=req.asset_id or "", language=req.language)
        session.add(conv)
        session.commit()
        session.refresh(conv)
        history = [h for h in req.history if h.get("role") in ("user", "assistant")][-8:]
    return conv, history


def _prepare(session: Session, req: ChatRequest, history: list[dict]):
    rag = get_rag()
    asset_type, ctx, evidence = None, None, []
    if req.asset_id:
        asset = session.get(Asset, req.asset_id)
        if not asset:
            raise HTTPException(404, f"Asset {req.asset_id} not found")
        asset_type, ctx = asset.asset_type, asset_context(session, asset)
        evidence = get_graph().symptoms_from_findings(asset.asset_type, analyse(session, asset)[0])
    return rag, rag.prepare(req.question, history=history, asset_type=asset_type, asset_id=req.asset_id,
                            asset_context=ctx, evidence=evidence, language=req.language)


def _meta(result) -> dict:
    return {"citations": [asdict(c) for c in result.citations], "used_citations": result.used_citations,
            "confidence": result.confidence, "standalone_question": result.standalone_question, "provider": result.provider,
            "model": result.model, "graph": result.graph, "detected_language": result.detected_language,
            "retrieval_query": result.retrieval_query, "translation": result.translation}


def _save(session: Session, conv: Conversation, question: str, result) -> ChatMessage:
    session.add(ChatMessage(conversation_id=conv.id, role="user", content=question))
    msg = ChatMessage(conversation_id=conv.id, role="assistant", content=result.answer, meta=json.dumps(_meta(result)))
    session.add(msg)
    conv.updated_at = utcnow()
    session.add(conv)
    session.commit()
    session.refresh(msg)
    return msg


@router.post("/chat", response_model=ChatResponse, dependencies=[Depends(chat_limiter)])
def chat(req: ChatRequest, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    conv, history = _conversation(session, req, user)
    rag, prep = _prepare(session, req, history)
    if prep.messages:
        resp = rag.llm.chat(prep.messages)
        result = rag.finish(prep, resp.text, resp.provider, resp.model)
    else:
        result = rag.finish(prep, rag.NOT_FOUND, rag.llm.primary.name, rag.llm.primary.model)
    msg = _save(session, conv, req.question, result)
    return ChatResponse(answer=result.answer, conversation_id=conv.id, message_id=msg.id, **_meta(result))


@router.post("/chat/stream", dependencies=[Depends(chat_limiter)])
def chat_stream(req: ChatRequest, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    """Server-Sent Events: `meta` (sources, graph, language) -> many `delta` -> `done` (message id, used citations)."""
    conv, history = _conversation(session, req, user)
    rag, prep = _prepare(session, req, history)
    conv_id = conv.id

    def events():
        from app.rag.pipeline import RAGAnswer

        head = rag.finish(prep, "", rag.llm.primary.name, rag.llm.primary.model)
        yield f"event: meta\ndata: {json.dumps({**_meta(head), 'conversation_id': conv_id}, default=str)}\n\n"
        parts, provider, model = [], rag.llm.primary.name, rag.llm.primary.model
        if prep.answer_language not in ("en",) and provider == "extractive":
            from app.rag.multilingual import offline_note

            note = offline_note(prep.answer_language)
            if note:
                parts.append(note + "\n")
                yield f"event: delta\ndata: {json.dumps(note + chr(10))}\n\n"
        for delta, provider, model in rag.stream(prep):  # noqa: B007 - provider/model are used after the loop
            parts.append(delta)
            yield f"event: delta\ndata: {json.dumps(delta)}\n\n"
        text = "".join(parts)
        result = rag.finish(prep, text, provider, model) if provider != "extractive" else RAGAnswer(
            text, prep.citations, prep.confidence, prep.standalone, provider, model, head.used_citations, prep.graph,
            prep.detected_language, prep.query, prep.method)
        import re

        result.used_citations = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if 0 < int(n) <= len(prep.hits)})
        with Session(engine) as s:
            msg = _save(s, s.get(Conversation, conv_id), req.question, result)
            mid = msg.id
        yield f"event: done\ndata: {json.dumps({'message_id': mid, 'used_citations': result.used_citations, 'provider': provider, 'model': model})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ------------------------------------------------------------------ conversations
@router.get("/conversations")
def conversations(session: Session = Depends(get_session), user: User = Depends(current_user)):
    return session.exec(select(Conversation).where(Conversation.username == user.username)
                        .order_by(Conversation.updated_at.desc()).limit(100)).all()


@router.get("/conversations/{conv_id}")
def conversation(conv_id: int, session: Session = Depends(get_session), user: User = Depends(current_user)):
    conv = session.get(Conversation, conv_id)
    if not conv or conv.username != user.username:
        raise HTTPException(404, "Conversation not found")
    msgs = session.exec(select(ChatMessage).where(ChatMessage.conversation_id == conv_id).order_by(ChatMessage.ts)).all()
    return {"conversation": conv, "messages": [{**m.model_dump(), "meta": json.loads(m.meta or "{}")} for m in msgs]}


@router.delete("/conversations/{conv_id}")
def delete_conversation(conv_id: int, session: Session = Depends(get_session), user: User = Depends(current_user)):
    conv = session.get(Conversation, conv_id)
    if not conv or conv.username != user.username:
        raise HTTPException(404, "Conversation not found")
    for m in session.exec(select(ChatMessage).where(ChatMessage.conversation_id == conv_id)).all():
        session.delete(m)
    session.delete(conv)
    session.commit()
    return {"ok": True}


class Feedback(BaseModel):
    rating: int = Field(..., ge=-1, le=1)
    comment: str = ""


@router.post("/chat/messages/{message_id}/feedback")
def feedback(message_id: int, body: Feedback, session: Session = Depends(get_session), user: User = Depends(current_user)):
    m = session.get(ChatMessage, message_id)
    conv = session.get(Conversation, m.conversation_id) if m else None
    if not m or not conv or conv.username != user.username or m.role != "assistant":
        raise HTTPException(404, "Message not found")
    m.feedback, m.feedback_comment = body.rating, body.comment[:1000]
    session.add(m)
    session.commit()
    return {"ok": True}


@router.get("/chat/feedback-stats")
def feedback_stats(session: Session = Depends(get_session)):
    msgs = session.exec(select(ChatMessage).where(ChatMessage.role == "assistant")).all()
    rated = [m for m in msgs if m.feedback]
    by_conf: dict[str, list[int]] = {}
    for m in rated:
        by_conf.setdefault(json.loads(m.meta or "{}").get("confidence", "?"), []).append(m.feedback)
    return {"answers": len(msgs), "rated": len(rated), "helpful": sum(1 for m in rated if m.feedback > 0),
            "helpful_rate": round(sum(1 for m in rated if m.feedback > 0) / len(rated), 2) if rated else None,
            "by_confidence": {k: {"n": len(v), "helpful_rate": round(sum(1 for x in v if x > 0) / len(v), 2)} for k, v in by_conf.items()},
            "recent_negative": [{"id": m.id, "answer": m.content[:200], "comment": m.feedback_comment} for m in rated if m.feedback < 0][-10:]}


# ------------------------------------------------------------------ voice input (server-side STT fallback)
@router.post("/stt")
async def speech_to_text(audio: UploadFile = File(...), language: str = Form(""), _: User = Depends(require("technician"))):
    """For browsers without the Web Speech API: transcribe a short voice question (Whisper via Groq/OpenAI or local)."""
    from app.multimodal.audio import transcribe

    data = await audio.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "Audio too large")
    text, engine_name = transcribe(data, audio.filename or "voice.wav")
    if not text:
        raise HTTPException(503, f"Speech-to-text unavailable: {engine_name}")
    return {"text": text, "engine": engine_name}


@router.get("/search", response_model=list[SearchHit])
def search(q: str, asset_type: str | None = None, doc_type: str | None = None, k: int = 8):
    from app.rag.multilingual import detect_language, to_english_query

    rag = get_rag()
    query, _ = to_english_query(q, detect_language(q), None)
    hits = rag.retrieve(query, asset_type=asset_type, k=k, doc_types=[doc_type] if doc_type else None)
    return [SearchHit(source=h.chunk.source, section=h.chunk.section, title=h.chunk.metadata.get("title", ""),
                      doc_type=h.chunk.metadata.get("doc_type", ""), text=h.chunk.text, score=round(h.score, 3)) for h in hits]
