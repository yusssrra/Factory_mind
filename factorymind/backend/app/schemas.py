from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    asset_id: str | None = None
    language: str = "en"
    history: list[ChatTurn] = []


class CitationOut(BaseModel):
    n: int
    source: str
    section: str
    title: str
    doc_type: str
    snippet: str
    score: float
    page: int | None = None


class ChatResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    used_citations: list[int]
    confidence: str
    standalone_question: str
    provider: str
    model: str
    graph: list[dict] = []
    detected_language: str = "en"
    retrieval_query: str = ""
    translation: str = "none"
    conversation_id: int | None = None
    message_id: int | None = None


class SearchHit(BaseModel):
    source: str
    section: str
    title: str
    doc_type: str
    text: str
    score: float


class SensorIn(BaseModel):
    asset_id: str
    ts: datetime | None = None
    vibration_mm_s: float = 0
    temperature_c: float = 0
    current_a: float = 0
    pressure_bar: float = 0
    rpm: float = 0


class WorkOrderCreate(BaseModel):
    asset_id: str
    title: str
    description: str = ""
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    assigned_to: str = ""


class WorkOrderUpdate(BaseModel):
    status: Literal["open", "in_progress", "done", "cancelled"] | None = None
    assigned_to: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    resolution_notes: str | None = None


class AgentStep(BaseModel):
    step: str
    detail: str
