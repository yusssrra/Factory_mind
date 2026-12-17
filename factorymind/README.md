# FactoryMind – AI Co-pilot for Industrial Maintenance

> Smart India Hackathon · Theme: Smart Automation / Industry 4.0 · Category: Software

FactoryMind brings together a plant's maintenance knowledge (OEM manuals, SOPs, FMEA, years of work-order history) and its live machine data. Technicians on the shop floor get cited answers, early warnings and ready-to-execute work orders in their own language, even without internet. It also runs the maintenance process itself: work orders go through approval, permit-to-work, checklist and verification, with preventive maintenance plans, spare parts and reports alongside.

**Full explanation of the project:** [`docs/PROJECT_GUIDE.md`](docs/PROJECT_GUIDE.md) · Design: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) · API: [`docs/API.md`](docs/API.md) · Real-data results: [`docs/VALIDATION.md`](docs/VALIDATION.md)

## Features

| Area | What it does |
|---|---|
| **AI assistant (RAG + LLM)** | Cited answers from manuals, SOPs and work history. Uses hybrid retrieval (dense + BM25 + RRF) and streams answers token by token. It refuses when the answer is not in the documents. You can ask in 9 Indian languages. It keeps chat history and takes 👍/👎 feedback. |
| **GraphRAG (Neo4j)** | Shows *why* a fault is likely through the chain machine → component → failure mode → symptom → sensor. It links each failure mode to its fixes, spare parts, SOPs and the machine's history. The plant's own FMEA (RPN) can be imported. |
| **Digital twin** | Plant floor in 2D or 3D, with per-component health and a 30-day degradation forecast. A what-if view shows the effect of changing load, ambient temperature or duty, or of maintaining today. |
| **Multimodal troubleshooting** | A technician can send a photo, an alarm text and a voice or sound recording, or upload a vibration capture. The photo goes through OCR, thermal analysis, a trainable image classifier and a vision LLM. The sound goes through bearing-frequency envelope analysis and a bearing classifier trained on real CWRU data. All of it is combined with the sensor data, the knowledge graph and the manuals. |
| **Predictive maintenance** | Anomaly detection per asset, a health index and remaining useful life. The RUL approach is validated on NASA C-MAPSS. |
| **Maintenance management** | Work-order workflow with digital permit-to-work and lockout/tagout, checklists and photos. Also covers preventive maintenance plans and calendar, spare parts with auto-reorder, skill- and shift-aware assignment, and KPI reports (MTBF, MTTR, OEE) exported to CSV, Excel or PDF. |
| **Cost optimisation** | Weighs preventive cost against expected breakdown cost. Uses top-3 failure-mode weighting and planned shutdown windows, and schedules jobs within a labour-hour budget (knapsack). |
| **Model monitoring (MLOps)** | Drift detection (PSI/KS) and live performance tracking. Models are versioned. Retraining runs as a background job and promotion needs human approval behind a quality gate. |
| **Notifications** | In-app, e-mail, SMS/WhatsApp (Twilio), webhook and Web Push. Unacknowledged critical alerts escalate. |
| **Platform** | Sign-in with 4 roles and an audit log. Alembic migrations on SQLite or PostgreSQL/TimescaleDB, plus Prometheus metrics. An edge gateway reads MQTT, OPC-UA and Modbus with store-and-forward. Work orders can be exported to SAP PM or Maximo. The web app is an installable PWA that works on phones. |

## Quick start (no API key needed)

**Prerequisites:** Python 3.10+ and Node 20+. Optional: Tesseract OCR, to read photos and scanned PDFs, and ffmpeg, for non-WAV audio.

```bash
cp .env.example .env                       # defaults = fully offline

# 1. API
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000              # first start migrates the DB and seeds the demo plant
# API docs: http://localhost:8000/docs

# 2. Web app (new terminal)
cd frontend && npm install && npm run dev              # http://localhost:3000
```

**Demo accounts.** These are in `data/users.json`. **Change them before any real use.**

| User | Password | Role |
|---|---|---|
| `admin` | `admin@123` | admin |
| `manager` | `manager@123` | manager |
| `planner` | `planner@123` | planner |
| `ravi`, `sana`, `prakash`, `jose`, `kiran`, `meera` | `tech@123` | technician (different skills, shifts, languages) |

**Docker:** `docker compose up --build`. Add these profiles as needed:

- `--profile graph` for Neo4j (set `GRAPH_BACKEND=neo4j`)
- `--profile timescale` for PostgreSQL + TimescaleDB (set `DATABASE_URL`)
- `--profile local-llm` for Ollama
- `--profile gateway` for the edge gateway plus MQTT, OPC-UA and Modbus simulators (needs `GATEWAY_API_KEY`)

**Real LLM:** set `LLM_PROVIDER` in `.env` to `ollama`, `groq`, `openai`, `anthropic` or `gemini`, and set the matching key. If it fails, the system falls back to the offline mode. Run `make live-check` to test the configured services.

## Tests and evaluation

```bash
make test        # 85 backend + gateway tests (SQLite; same suite passes on PostgreSQL)
make e2e         # 22 browser tests: full work-order flow, streaming chat, roles, 9-language UI, mobile, 3D twin, axe WCAG 2.1 AA
make eval        # retrieval: English Hit@5 100 % / MRR 0.81, 9-language set Hit@5 100 % / MRR 0.91
make answers     # answer quality: fact recall 0.86, citation coverage 1.0, citation support 1.0, refusals 1.0
make validate    # real data: CWRU bearings + NASA C-MAPSS (results in docs/VALIDATION.md)
make lint        # ruff + ESLint + TypeScript
```

GitHub Actions (`.github/workflows/ci.yml`) runs all of these on every push, including a PostgreSQL + TimescaleDB job, Docker image builds and compose validation.

## Project structure

```
factorymind/
├── backend/            FastAPI app (app/), Alembic migrations, scripts (ingest, evaluation, validation, training), tests
├── frontend/           Next.js 15 web app / PWA, e2e/ browser tests
├── gateway/            edge gateway (MQTT / OPC-UA / Modbus → API) + protocol simulators
├── data/               manuals, SOPs, work history, ontology + FMEA sample, PM plans, users, costs, eval sets,
│                       samples (audio/images), public/results.json (real-data validation), models/ (CWRU classifier)
├── docs/               project guide, architecture, API, validation, problem statement, pitch
└── docker-compose.yml  API, web, TimescaleDB, Neo4j, Ollama, gateway + simulators
```

## Sample data

The manufacturers, part numbers, prices, manuals, sensor history, the PM plans and the demo media are **fictional but technically realistic**. They use ISO 10816-3 zones, real bearing designations and typical OEM limits. The CWRU and C-MAPSS results come from the real public datasets. Before using FactoryMind in a plant, replace the sample documents, costs and users with the plant's own.
