"""Relational data model (SQLite by default, Postgres via DATABASE_URL)."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(SQLModel, table=True):
    username: str = Field(primary_key=True)
    full_name: str = ""
    role: str = "technician"  # technician | planner | manager | admin
    password_hash: str = ""
    email: str = ""
    phone: str = ""  # E.164, used for SMS / WhatsApp
    language: str = "en"
    skills: str = ""  # comma separated: mechanical, electrical, instrumentation
    shift: str = "General"  # A (06-14) | B (14-22) | C (22-06) | General (09-17:30)
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)


class AuditLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow, index=True)
    username: str = ""
    method: str = ""
    path: str = ""
    status: int = 0
    ip: str = ""


class Asset(SQLModel, table=True):
    id: str = Field(primary_key=True)  # e.g. "PUMP-101"
    name: str
    asset_type: str  # centrifugal_pump, induction_motor, air_compressor, cnc_spindle, conveyor
    manufacturer: str = ""
    model: str = ""
    location: str = ""
    criticality: str = "medium"  # low | medium | high
    install_date: str = ""
    rated_power_kw: float = 0.0
    status: str = "running"  # running | warning | critical | down | maintenance
    health_score: float = 100.0
    rul_days: float | None = None


class SensorReading(SQLModel, table=True):
    __table_args__ = (Index("ix_reading_asset_ts", "asset_id", "ts"),)
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True, foreign_key="asset.id")
    ts: datetime = Field(default_factory=utcnow, index=True)
    vibration_mm_s: float = 0.0
    temperature_c: float = 0.0
    current_a: float = 0.0
    pressure_bar: float = 0.0
    rpm: float = 0.0


class Alert(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True, foreign_key="asset.id")
    created_at: datetime = Field(default_factory=utcnow)
    severity: str = "warning"  # info | warning | critical
    signal: str = ""
    message: str = ""
    anomaly_score: float = 0.0
    acknowledged: bool = False
    work_order_id: int | None = None
    method: str = ""  # limit | drift | multivariate  (which detection layer fired)
    feedback: str = ""  # "" | confirmed | false_alarm  (ground truth for model performance monitoring)
    model_version: str = ""  # anomaly-detector version that raised it
    escalation_level: int = 0
    acknowledged_by: str = ""
    acknowledged_at: datetime | None = None


class WorkOrder(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True, foreign_key="asset.id")
    title: str
    description: str = ""
    probable_cause: str = ""
    steps: str = ""  # newline separated
    safety_notes: str = ""
    spare_parts: str = ""  # comma separated
    priority: str = "medium"  # low | medium | high | urgent
    # open -> approved -> permit_issued -> in_progress -> done -> verified   (or cancelled)
    status: str = Field(default="open", index=True)
    source: str = "manual"  # manual | ai_agent | pm_plan | troubleshoot | waveform
    wo_type: str = "corrective"  # corrective | preventive | predictive
    citations: str = ""  # JSON list of sources
    assigned_to: str = ""  # technician username
    required_skill: str = "mechanical"  # mechanical | electrical | instrumentation
    estimated_hours: float = 0.0
    created_at: datetime = Field(default_factory=utcnow)
    created_by: str = ""
    due_date: str | None = None  # ISO date
    pm_plan_id: int | None = None
    checklist: str = "[]"  # JSON [{item, done, note, by, at}]
    parts_used: str = "[]"  # JSON [{part_no, qty}]
    approved_by: str = ""
    approved_at: datetime | None = None
    permit_no: str = ""
    permit_issued_by: str = ""
    permit_issued_at: datetime | None = None
    isolation_points: str = "[]"  # JSON [{point, locked, lock_no}]
    started_at: datetime | None = None
    closed_at: datetime | None = None
    verified_by: str = ""
    verified_at: datetime | None = None
    resolution_notes: str = ""
    external_id: str = ""  # id in SAP PM / Maximo after export


class MaintenanceLog(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True)
    date: str
    technician: str = ""
    issue: str = ""
    root_cause: str = ""
    action_taken: str = ""
    downtime_hours: float = 0.0
    parts_used: str = ""


class Document(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    filename: str = Field(index=True)
    doc_type: str = "manual"  # manual | sop | log | other
    asset_type: str = ""
    num_chunks: int = 0
    uploaded_at: datetime = Field(default_factory=utcnow)


class ModelVersion(SQLModel, table=True):
    """Model registry entry. Artifacts live under storage/models/<name>/v<version>.joblib"""
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)  # anomaly-detector | rul-model
    version: int
    kind: str = ""  # baseline-iforest | heuristic | gbr
    status: str = "staging"  # staging | production | archived | rejected
    created_at: datetime = Field(default_factory=utcnow)
    promoted_at: datetime | None = None
    params: str = "{}"  # JSON
    metrics: str = "{}"  # JSON (offline evaluation / backtest)
    gate: str = "{}"  # JSON comparison vs production at training time
    training_data: str = ""  # human-readable description of the training window
    artifact_path: str = ""
    notes: str = ""


class PredictionLog(SQLModel, table=True):
    """Every monitoring evaluation is logged so prediction quality can be audited against outcomes."""
    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow, index=True)
    asset_id: str = Field(index=True)
    anomaly_version: str = ""
    rul_version: str = ""
    health: float = 0.0
    rul_days: float | None = None
    max_anomaly_score: float = 0.0
    n_findings: int = 0


class TroubleshootCase(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utcnow)
    asset_id: str = ""
    description: str = ""
    report: str = "{}"  # JSON diagnosis report
    work_order_id: int | None = None


class CostProfile(SQLModel, table=True):
    asset_id: str = Field(primary_key=True)
    downtime_cost_per_hour: float = 10000
    labour_rate_per_hour: float = 650
    technicians_per_job: int = 2
    planned_downtime_factor: float = 0.35


class WOAttachment(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    wo_id: int = Field(index=True)
    filename: str
    path: str
    content_type: str = ""
    uploaded_by: str = ""
    caption: str = ""
    uploaded_at: datetime = Field(default_factory=utcnow)


class PMPlan(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True)
    title: str
    interval_days: int = 30
    last_done: str | None = None
    next_due: str = ""  # ISO date
    checklist: str = "[]"  # JSON list of strings
    estimated_hours: float = 1.0
    parts: str = "[]"  # JSON [{part_no, qty}]
    required_skill: str = "mechanical"
    source: str = ""  # manual section the plan comes from
    active: bool = True


class SparePartStock(SQLModel, table=True):
    part_no: str = Field(primary_key=True)
    name: str = ""
    cost_inr: float = 0
    stock: int = 0
    reorder_point: int = 1
    reorder_qty: int = 2
    lead_time_days: int = 7
    location: str = "Main stores"


class StockMovement(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow)
    part_no: str = Field(index=True)
    qty: int  # negative = issued
    reason: str = ""
    wo_id: int | None = None
    username: str = ""


class PurchaseRequest(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    part_no: str = Field(index=True)
    qty: int = 1
    status: str = "requested"  # requested | ordered | received | cancelled
    reason: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    created_by: str = ""
    expected_date: str | None = None
    urgent: bool = False


class Notification(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    ts: datetime = Field(default_factory=utcnow, index=True)
    recipient: str = Field(index=True)  # username
    title: str = ""
    body: str = ""
    severity: str = "info"
    link: str = ""
    read: bool = False
    channels: str = "[]"  # JSON [{channel, status, error}]
    alert_id: int | None = None
    escalation_level: int = 0


class PushSubscription(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True)
    endpoint: str
    keys: str = "{}"
    created_at: datetime = Field(default_factory=utcnow)


class ProductionRecord(SQLModel, table=True):
    """Daily production figures for OEE (availability x performance x quality)."""
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True)
    date: str
    planned_minutes: float = 0
    run_minutes: float = 0
    ideal_cycle_s: float = 0
    total_count: int = 0
    good_count: int = 0


class Conversation(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True)
    title: str = ""
    asset_id: str = ""
    language: str = "en"
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class ChatMessage(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    conversation_id: int = Field(index=True)
    role: str
    content: str
    meta: str = "{}"  # JSON: citations, graph, confidence, provider, model, used_citations, retrieval_query
    feedback: int = 0  # +1 / -1
    feedback_comment: str = ""
    ts: datetime = Field(default_factory=utcnow)


class Job(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    kind: str
    status: str = "queued"  # queued | running | done | failed
    params: str = "{}"
    result: str = "{}"
    error: str = ""
    created_by: str = ""
    created_at: datetime = Field(default_factory=utcnow)
    started_at: datetime | None = None
    finished_at: datetime | None = None


class WaveformCapture(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    asset_id: str = Field(index=True)
    ts: datetime = Field(default_factory=utcnow)
    location: str = "DE"
    sample_rate: int = 0
    rpm: float = 0
    features: str = "{}"
    findings: str = "[]"
    spectrum: str = "{}"  # downsampled spectra for display
    uploaded_by: str = ""
