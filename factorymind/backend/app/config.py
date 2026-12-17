"""Central configuration. Reads environment variables (and a local .env file if present)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent


def _load_dotenv() -> None:
    """Tiny .env loader so we don't need python-dotenv. Existing env vars win."""
    for candidate in (PROJECT_ROOT / ".env", BACKEND_DIR / ".env"):
        if not candidate.exists():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class Settings:
    app_name: str = "FactoryMind"
    environment: str = field(default_factory=lambda: _env("ENVIRONMENT", "development"))

    # Paths
    data_dir: Path = field(default_factory=lambda: Path(_env("DATA_DIR", str(PROJECT_ROOT / "data"))))
    storage_dir: Path = field(default_factory=lambda: Path(_env("STORAGE_DIR", str(BACKEND_DIR / "storage"))))
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", ""))

    # LLM
    # one of: extractive (offline, no model), ollama, openai, groq, anthropic, gemini
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "extractive").lower())
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", ""))
    llm_temperature: float = field(default_factory=lambda: float(_env("LLM_TEMPERATURE", "0.2")))
    llm_max_tokens: int = field(default_factory=lambda: int(_env("LLM_MAX_TOKENS", "900")))
    llm_timeout: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT", "60")))
    llm_fallback: str = field(default_factory=lambda: _env("LLM_FALLBACK", "extractive").lower())

    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))
    openai_base_url: str = field(default_factory=lambda: _env("OPENAI_BASE_URL", "https://api.openai.com/v1"))
    groq_api_key: str = field(default_factory=lambda: _env("GROQ_API_KEY"))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    ollama_base_url: str = field(default_factory=lambda: _env("OLLAMA_BASE_URL", "http://localhost:11434"))

    # Embeddings: "hashing" (offline, zero download), "sentence-transformers", "ollama", "openai"
    embedding_provider: str = field(default_factory=lambda: _env("EMBEDDING_PROVIDER", "hashing").lower())
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", ""))

    # RAG
    chunk_size: int = field(default_factory=lambda: int(_env("CHUNK_SIZE", "700")))
    chunk_overlap: int = field(default_factory=lambda: int(_env("CHUNK_OVERLAP", "120")))
    top_k: int = field(default_factory=lambda: int(_env("TOP_K", "5")))
    # Minimum dense cosine for a passage with no keyword overlap to count as relevant.
    # Empty = sensible default per embedder (hashing 0.15, neural 0.35).
    min_dense: str = field(default_factory=lambda: _env("MIN_DENSE", ""))
    use_reranker: bool = field(default_factory=lambda: _env("USE_RERANKER", "false").lower() == "true")

    # Knowledge graph: "memory" (default, JSON-persisted) or "neo4j"
    graph_backend: str = field(default_factory=lambda: _env("GRAPH_BACKEND", "memory").lower())
    neo4j_uri: str = field(default_factory=lambda: _env("NEO4J_URI", "bolt://localhost:7687"))
    neo4j_user: str = field(default_factory=lambda: _env("NEO4J_USER", "neo4j"))
    neo4j_password: str = field(default_factory=lambda: _env("NEO4J_PASSWORD", "factorymind"))
    use_graph_rag: bool = field(default_factory=lambda: _env("USE_GRAPH_RAG", "true").lower() == "true")

    # Multimodal: vision model (empty = same as LLM_MODEL for openai/anthropic/gemini; for ollama e.g. "llava" or "qwen2.5vl")
    vision_model: str = field(default_factory=lambda: _env("VISION_MODEL", ""))
    # Speech-to-text: "auto" (openai/groq whisper if key present, else local faster-whisper if installed), "none"
    transcription: str = field(default_factory=lambda: _env("TRANSCRIPTION", "auto").lower())

    # Security
    auth_enabled: bool = field(default_factory=lambda: _env("AUTH_ENABLED", "true").lower() == "true")
    jwt_secret: str = field(default_factory=lambda: _env("JWT_SECRET"))
    token_hours: int = field(default_factory=lambda: int(_env("TOKEN_HOURS", "12")))
    gateway_api_key: str = field(default_factory=lambda: _env("GATEWAY_API_KEY"))
    rate_limit_enabled: bool = field(default_factory=lambda: _env("RATE_LIMIT", "true").lower() == "true")

    # Background work
    scheduler_enabled: bool = field(default_factory=lambda: _env("SCHEDULER_ENABLED", "true").lower() == "true")
    monitor_interval_min: int = field(default_factory=lambda: int(_env("MONITOR_INTERVAL_MIN", "15")))
    escalation_minutes: int = field(default_factory=lambda: int(_env("ESCALATION_MINUTES", "15")))
    pm_lead_days: int = field(default_factory=lambda: int(_env("PM_LEAD_DAYS", "3")))
    timezone: str = field(default_factory=lambda: _env("PLANT_TIMEZONE", "Asia/Kolkata"))

    # Notifications (each channel is used only when configured)
    smtp_host: str = field(default_factory=lambda: _env("SMTP_HOST"))
    smtp_port: int = field(default_factory=lambda: int(_env("SMTP_PORT", "587")))
    smtp_user: str = field(default_factory=lambda: _env("SMTP_USER"))
    smtp_password: str = field(default_factory=lambda: _env("SMTP_PASSWORD"))
    smtp_from: str = field(default_factory=lambda: _env("SMTP_FROM", "factorymind@localhost"))
    twilio_sid: str = field(default_factory=lambda: _env("TWILIO_ACCOUNT_SID"))
    twilio_token: str = field(default_factory=lambda: _env("TWILIO_AUTH_TOKEN"))
    twilio_sms_from: str = field(default_factory=lambda: _env("TWILIO_SMS_FROM"))
    twilio_whatsapp_from: str = field(default_factory=lambda: _env("TWILIO_WHATSAPP_FROM"))
    notify_webhook_url: str = field(default_factory=lambda: _env("NOTIFY_WEBHOOK_URL"))
    vapid_private_key: str = field(default_factory=lambda: _env("VAPID_PRIVATE_KEY"))
    vapid_public_key: str = field(default_factory=lambda: _env("VAPID_PUBLIC_KEY"))
    vapid_subject: str = field(default_factory=lambda: _env("VAPID_SUBJECT", "mailto:maintenance@example.com"))

    # CMMS export (SAP PM / Maximo / webhook)
    cmms_provider: str = field(default_factory=lambda: _env("CMMS_PROVIDER", "").lower())
    cmms_url: str = field(default_factory=lambda: _env("CMMS_URL"))
    cmms_api_key: str = field(default_factory=lambda: _env("CMMS_API_KEY"))
    cmms_user: str = field(default_factory=lambda: _env("CMMS_USER"))
    cmms_password: str = field(default_factory=lambda: _env("CMMS_PASSWORD"))
    cmms_plant: str = field(default_factory=lambda: _env("CMMS_PLANT", "1000"))

    # Observability
    log_format: str = field(default_factory=lambda: _env("LOG_FORMAT", "text"))
    sentry_dsn: str = field(default_factory=lambda: _env("SENTRY_DSN"))

    cors_origins: str = field(default_factory=lambda: _env("CORS_ORIGINS", "http://localhost:3000"))

    @property
    def sqlite_url(self) -> str:
        return self.database_url or f"sqlite:///{self.storage_dir / 'factorymind.db'}"

    @property
    def index_dir(self) -> Path:
        return self.storage_dir / "index"


settings = Settings()
settings.storage_dir.mkdir(parents=True, exist_ok=True)
settings.index_dir.mkdir(parents=True, exist_ok=True)
