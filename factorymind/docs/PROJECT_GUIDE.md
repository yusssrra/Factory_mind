# FactoryMind – Complete Project Guide

This guide explains the whole project: the problem, what was built (and in what order), how each part works, how to run and demo it, how it was tested and validated, and what is still unproven. Read it top to bottom once and you can present, extend or defend the project.

---

## 1. The problem in one paragraph

Indian plants run thousands of rotating machines (pumps, motors, compressors, CNC spindles, conveyors). Most unplanned downtime does not come from a lack of data. It comes from knowledge not reaching the right person at the moment of failure:

- Manuals are long English PDFs.
- Senior technicians' experience is never written down.
- Sensor alarms say "high" but not "what to do".
- Work orders live on paper or in a CMMS nobody searches.
- Many technicians work in Hindi, Tamil, Malayalam and other languages.
- Plants often cannot send data to public clouds, and shop floors have poor connectivity.

FactoryMind closes this gap: it **predicts** problems from sensor data, **explains** them with the plant's own knowledge, **guides** the repair safely, and **learns** from every completed job.

The SIH problem statement text in `docs/PROBLEM_STATEMENT.md` is a reconstruction (no official "FactoryMind" statement was found). Replace it with the exact official wording and PS ID before submission.

---

## 2. How the project was built (four stages)

| Stage | What was added | Why |
|---|---|---|
| **v1 – core** | FastAPI backend, Next.js web app, RAG assistant over manuals / SOPs / work history, LLM router (OpenAI, Groq, Anthropic, Gemini, Ollama, offline mode), anomaly detection, health index, RUL, diagnostic agent that drafts work orders, closed learning loop | The minimum useful co-pilot: answer questions with citations and turn alerts into work orders |
| **v2 – advanced features** | Digital twin, GraphRAG with Neo4j, multimodal troubleshooting (photo, error text, audio), maintenance cost optimisation, continuous model monitoring (drift, performance, versioning, gated retraining) | The five features requested for the SIH pitch |
| **Gap review** | A written list of what was still missing: untested paths, synthetic-only data, no security, no real maintenance process, weak multilingual support, no connectors, no CI | A judge or plant would find these gaps first |
| **v3 – fix every gap** | Security and roles, the full maintenance workflow, platform (migrations, Postgres, jobs, metrics), multilingual RAG v2, real-data validation, edge gateway, verification (tests, CI, lint), and a new frontend (login, PWA, i18n, voice, 3D twin, a11y) | Make it a system a plant could pilot, not just a demo |

---

## 3. Architecture at a glance

```
 Shop floor                     Edge                         Server                                   Users
 ───────────                    ────                         ──────                                   ─────
 PLC (Modbus TCP) ─┐
 OPC-UA server ────┼─> gateway/ (aggregate, SQLite outbox) ─HTTPS + X-API-Key─> FastAPI ──> SQLite / PostgreSQL+TimescaleDB
 MQTT broker ──────┘                                                         │   (Alembic migrations)
 Vibration collector ── WAV/CSV upload ─────────────────────────────────────>│
                                                                             ├─ Monitoring + ML (anomaly, health, RUL, bearing classifier)
                                                                             ├─ Knowledge graph (in-memory or Neo4j) ← ontology + FMEA + work history
                                                                             ├─ RAG index (dense + BM25) ← manuals, SOPs, scanned PDFs (OCR), work history
                                                                             ├─ LLM router (cloud / Ollama / offline extractive, with fallback)
                                                                             ├─ Agents: diagnostic, multimodal troubleshooting
                                                                             ├─ Maintenance: workflow + LOTO, PM, inventory, assignment, reports
                                                                             ├─ Notifications (in-app, e-mail, SMS, WhatsApp, webhook, push) + escalation
                                                                             ├─ Jobs + scheduler, model registry, audit log, /metrics
                                                                             └─ CMMS export (SAP PM / Maximo / webhook)
                                                                                     │ JWT, roles
                                                                                     ▼
                                                       Next.js PWA (desktop + phone): technicians, planners, managers, admins
```

**Tech stack:**

- **Backend:** Python 3.12, FastAPI, SQLModel/SQLAlchemy, Alembic, NumPy/SciPy/scikit-learn, Tesseract OCR, pdfplumber/pypdfium2, neo4j driver, PyJWT, openpyxl/reportlab, pywebpush, prometheus-client.
- **Frontend:** Next.js 15 / React 19 / TypeScript, three.js.
- **Gateway:** paho-mqtt, asyncua, pymodbus, httpx.
- **Tests:** pytest, Playwright, axe-core.
- **Infra:** Docker Compose, GitHub Actions.

---

## 4. Every module explained

### 4.1 AI assistant – RAG + LLM (`backend/app/rag/`, `app/llm/`, `app/api/chat.py`)

1. **Ingestion.** Manuals, SOPs, CSV work history, uploaded PDF/DOCX/MD files and every completed work order are split into heading-aware chunks with metadata (asset type, document type, section).
   - Scanned PDF pages with no text layer are rendered and OCR'd, using Indian-language packs when installed.
   - PDF tables become Markdown.
   - Text inside figures is OCR'd too.
2. **Retrieval.** Each query runs two searches:
   - a **dense** search (embeddings: an offline hashing embedder by default, or sentence-transformers / Ollama / OpenAI);
   - a **BM25** keyword search, which matters for part numbers like `AF-BRG-150` and alarm codes like `A-102`.

   The two are fused with **Reciprocal Rank Fusion** and scoped to the machine type. Spec questions ("how much", "torque", "interval") prefer manuals and SOPs over job notes.
3. **Multilingual.**
   - The script is detected (Devanagari, Malayalam, Tamil and others, plus romanised Hindi, Malayalam and Tamil).
   - With an LLM, the question is translated to English for retrieval. Offline, a maintenance lexicon covering 8 Indian languages translates the key terms.
   - The equipment type is inferred from the words used.
   - The answer comes back in the question's language. Offline answers carry a note saying they are in English.
4. **GraphRAG augmentation.** The knowledge graph's failure-mode ranking for the asset is added to the context.
5. **Answer.** The LLM must answer only from the numbered context with `[n]` citations, and must refuse when the answer is not there.
   - The **router** falls back to the offline "extractive" mode if the provider fails. Extractive mode picks the most relevant cited sentences.
   - Answers can **stream** over Server-Sent Events.
   - Conversations are saved per user, and 👍/👎 feedback is stored with comments.

### 4.2 Knowledge graph – GraphRAG (`app/graph/`)

- **Nodes:** AssetType, Machine, Component (with real bearing designations such as 6309 C3), FailureMode, Symptom, Signal, ErrorCode, Procedure, SparePart, SOP, Document, MaintenanceEvent.
- **Relations:** HAS_COMPONENT, HAS_FAILURE_MODE, MANIFESTS_AS (weighted), DETECTED_BY, RESOLVED_BY, REQUIRES_PART, RAISED_BY, DIAGNOSED_AS, and others.
- **Sources:**
  - `data/graph/ontology.json` (29 failure modes, 22 symptoms, 15 alarm codes, 20 parts)
  - the work history
  - optional LLM triple extraction from manuals, validated against the schema
  - **FMEA import** (CSV with severity, occurrence and detection, giving an RPN)
- **Diagnosis.** Evidence symptoms from text, sensors, photos and audio are combined. Each failure mode is scored by symptom support and coverage, plus the machine's own history, plus a small FMEA-RPN prior. Each score comes with explanation paths, the fix procedure, parts and stock.
- **Storage.** In-memory (persisted as JSON) or Neo4j; Cypher examples are in `docs/graph_queries.cypher`.

### 4.3 Predictive maintenance and the digital twin (`app/ml/`, `app/agents/monitoring.py`, `app/twin/`)

- **Anomaly detection** per asset combines:
  - ISO 10816 vibration zones and limits;
  - a robust drift check against the asset's healthy baseline;
  - an IsolationForest.
- A **health index** (0–100) and **remaining useful life** come from a gradient-boosting RUL model that is versioned in the registry.
- **Digital twin:**
  - plant floor in 2D (SVG) or **3D (three.js)**, with a "+N days" forecast slider;
  - per machine: live readings against baseline, **component health** derived through the graph (signals → symptoms → failure modes → components), degradation history with a 30-day forecast, and the predicted failure date.
- **What-if.** The current degradation rate is scaled by first-order engineering rules:
  - bearing life ∝ load³;
  - grease and insulation life halve per +15 °C;
  - running hours per day;
  - "maintain today" resets health.

  The result is shown against the current path. This is meant for comparing scenarios, not as a guaranteed date.

### 4.4 Multimodal troubleshooting (`app/agents/troubleshoot.py`, `app/multimodal/`, `app/ml/`)

A technician can send any mix of the inputs below. Each one becomes **evidence** (symptom + confidence + source), which is fused with live sensors, the graph ranking and manual passages into a report: hypotheses with supporting and missing evidence, checks to confirm, safety notes, parts and citations. With an LLM the report is written by the LLM; offline it is built deterministically. The report can become a work order in one click.

- **Photo:**
  - OCR reads alarm codes (which identify the machine even when none was selected) and temperatures;
  - thermal-image hotspot analysis;
  - a **trainable image classifier** (normal, corrosion, oil leak, thermal hotspot);
  - an optional vision LLM.
- **Alarm text:** linked to ErrorCode nodes.
- **Sound:**
  - envelope analysis at the actual bearing's defect frequencies (BPFO, BPFI, BSF);
  - cavitation and misalignment rules;
  - the CWRU-trained bearing classifier, down-weighted because a phone microphone is not an accelerometer;
  - speech-to-text for voice notes.
- **Vibration capture** (`POST /api/sensors/{asset}/waveform`, WAV or CSV from a data collector): spectrum, envelope spectrum with defect markers, classifier and rules → a stored capture and an alert.

### 4.5 Maintenance management (`app/maintenance/`, `app/api/workorders.py`, `app/api/maintenance.py`)

- **Workflow:** open → approved (planner) → permit_issued → in_progress → done → verified (planner), or cancelled.
  - **Permit-to-work with LOTO:** each machine type lists its isolation points. The permit (`PTW-YYYYMMDD-NNN`) is issued only when every point is locked and has a lock number, and the asset is marked "maintenance".
  - **Completion** needs every checklist item ticked, notes, and stock for the parts used. Stock is issued automatically.
  - **Verification** returns the machine to service.
  - Photos, PDFs and short videos can be attached to the work order.
- **What happens on completion:**
  - the job is indexed for RAG;
  - it is added to the graph as an event;
  - it confirms the original alert, which becomes ground truth for model monitoring;
  - the PM plan is rescheduled;
  - the job is exported to the CMMS.
- **PM plans and calendar.** Plans come from the manuals. Due work orders are created `PM_LEAD_DAYS` ahead, with no duplicates.
- **Spare parts.** Stock levels, reorder points and lead times. Below the reorder point a purchase request is raised and planners are notified. A short RUL marks the request **urgent** and warns when the lead time is longer than the RUL ("expedite").
- **Assignment suggestions** rank technicians by skill match, whether they are on shift now (plant time zone), and current workload.
- **Reports.** MTBF, MTTR, availability, OEE, PM compliance and alert precision, exported to **CSV, Excel or PDF**.
- **Cost optimiser:**
  - expected breakdown cost = sum over the top-3 failure modes of likelihood × (repair + downtime + collateral);
  - preventive cost is lower inside planned **shutdown windows**;
  - urgent jobs are always included;
  - a **0/1 knapsack** fills the technician-hour budget (checked against brute force on 200 random cases).

### 4.6 Model monitoring – MLOps (`app/mlops/`, `app/jobs.py`)

- **Drift detection:** PSI plus a Kolmogorov–Smirnov test with effect-size gating, per asset and signal. It tells drift apart from real faults, so a failing machine does not "teach" the model that failure is normal.
- **Live performance:** alert precision from technician feedback, and RUL error measured against actual interventions.
- **Model registry:** versions with metrics, the training data used and a quality gate.
- **Retraining** runs as a **background job** (`/api/jobs/{id}`), and the new version goes to *staging*.
- A **manager** promotes or rolls back the model; nothing is promoted automatically.
- The same registry holds the **bearing-fault classifier** and the **image classifier**.
- Demo: the "summer heat wave" scenario shows drift, retraining and false alarms dropping from 12 % to 0 %.

### 4.7 Notifications (`app/maintenance/notifications.py`)

- **Channels:** in-app, e-mail (SMTP), SMS and WhatsApp (Twilio), webhook (Teams/Slack) and Web Push (VAPID keys generated automatically). Each channel is optional.
- **Who gets what:** alerts go to the technicians and planners concerned.
- **Escalation:** an unacknowledged critical alert escalates to managers after 15 minutes and to admins after 30.

### 4.8 Security and platform (`app/auth.py`, `app/main.py`, `app/db/`, `app/observability.py`)

- **Accounts and roles:** JWT sign-in and PBKDF2 password hashing. Four roles (technician < planner < manager < admin) are checked on every endpoint.
- **Machine access:** the gateway and data collectors use an `X-API-Key`.
- **Protection and audit:** rate limits on login and chat, and an **audit log** of every write.
- **Database:** Alembic migrations run on start. SQLite is the default; **PostgreSQL** is used via `DATABASE_URL`, and **TimescaleDB** hypertables plus compression switch on when the extension exists.
- **Background work:** a scheduler for monitoring, escalation, PM generation, reorder checks and drift checks.
- **Operations:** Prometheus `/metrics`, JSON logs and optional Sentry.
- **CMMS export:** IBM Maximo (OSLC), SAP PM (OData with a CSRF token) or a generic webhook. A CMMS failure never blocks a job.

### 4.9 Edge gateway (`gateway/`)

- **Sources:** MQTT (JSON per asset, or one value per topic), OPC-UA (polled nodes with scale and offset) and Modbus TCP (holding or input registers, int16, uint32, float32 and similar types).
- **Aggregation:** signals are combined into one reading per asset per period. Stale and NaN values are dropped.
- **Store-and-forward:** readings go to a **SQLite outbox**, which survives network outages and restarts.
- **Delivery:** batched HTTPS posts to the API.
  - If the API rejects a batch, rows are retried one at a time, so one bad row (for example an unknown asset) cannot block the queue.
  - A wrong API key keeps the data buffered instead of losing it.
- **Simulators** for all three protocols, including a pump that degrades over time.
- **Docker:** Docker Compose runs the gateway and the three simulators (`--profile gateway`).

### 4.10 Web app (`frontend/`)

- **Pages:**
  - Dashboard, Work orders (list and detail with the full workflow, LOTO form, checklist, parts, attachments)
  - AI Assistant (history, streaming, feedback, voice, read-aloud), Troubleshoot
  - Digital Twin (2D/3D, what-if), Assets (with waveform analysis), PM Calendar, Spare Parts, Knowledge Graph (with FMEA import), Knowledge Base
  - Team, Reports, Cost Optimizer, Model Monitoring (with background-job progress and the image dataset), Notifications, Admin (users, audit, scheduler, CMMS status)
  - Sign-in
- **Role-gated menus and buttons.** The server enforces the same rules.
- **9-language interface:** English, Hindi, Marathi, Malayalam, Tamil, Telugu, Kannada, Bengali, Gujarati. A native speaker should review the translations before go-live.
- **PWA:** installable, works offline for screens already opened, and receives push notifications. The layout is responsive for phones.
- **Voice:** voice input through the browser's speech recognition, falling back to server speech-to-text, and read-aloud of answers.
- **Accessibility:** skip link, landmarks, labelled controls and keyboard access. Every page is scanned with **axe (WCAG 2.1 AA)** in the browser tests.

---

## 5. Two flows end to end

**A pump starts to fail.**

1. The gateway posts readings.
2. Monitoring sees DE-bearing vibration rising (ISO zone C/D) and raises an alert.
3. The technician on shift is notified (push/SMS). If nobody acknowledges within 15 minutes, the manager is notified.
4. On the alert, *Diagnose with AI*:
   - the graph ranks "rolling bearing wear" first (sensor symptoms plus the same failure on this pump in 2024);
   - the agent retrieves the manual's bearing procedure and the LOTO SOP;
   - it drafts a work order with steps, parts and citations.
5. Part AF-BRG-150 is out of stock and its 3-day lead time is longer than the 1.7-day RUL, so an **urgent** purchase request is raised.
6. The planner approves the work order and assigns Ravi (mechanical, on shift, low workload).
7. The planner issues the permit after locking 3 isolation points.
8. Ravi starts the job on his phone, ticks the checklist, attaches photos, records the parts used and completes the job.
9. The planner verifies and the pump returns to service.
10. The job becomes searchable knowledge and a graph event, the alert is confirmed, the PM plan is rescheduled and the work order is exported to SAP PM.

**A technician asks in Hindi:** "6309 बेयरिंग में कितना ग्रीस डालना है?" (how much grease goes into the 6309 bearing)

1. The question is detected as Hindi and translated to English ("how much grease … 6309 bearing").
2. The pump manual's greasing section ranks first.
3. The answer is "15 g for the DE bearing [1]", in Hindi with an LLM or with an English note offline, and it can be read aloud.

---

## 6. How to run it

**Local** (see README for detail):

1. `cp .env.example .env`
2. Start the API: `cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000`
3. Start the web app: `cd frontend && npm install && npm run dev`
4. Open http://localhost:3000 and sign in as `admin / admin@123` or a technician such as `ravi / tech@123`.

**Options:**

| Want | Do |
|---|---|
| Real LLM | `LLM_PROVIDER=ollama` (local, private) or `groq` / `openai` / `anthropic` / `gemini` with a key; `make live-check` |
| Neo4j | `docker compose --profile graph up -d neo4j`, `GRAPH_BACKEND=neo4j`, `python -m scripts.build_graph` |
| PostgreSQL / TimescaleDB | `docker compose --profile timescale up -d timescale`, set `DATABASE_URL` |
| Live data from PLCs | Set `GATEWAY_API_KEY` on the API. Edit `gateway/gateway.example.yaml` and run `python -m factorymind_gateway`, or use `docker compose --profile gateway up` with the simulators |
| Real-data validation | `make validate` (downloads CWRU + C-MAPSS once, about 150 MB) |
| Image classifier | Upload labelled photos on *Model Monitoring*, then *Train → staging*, then review and promote |
| Notifications | Fill in SMTP / Twilio / webhook in `.env`, then `make live-check` with `--send-test you@example.com` |

**Before real use:**

- set `JWT_SECRET` and `GATEWAY_API_KEY`;
- change every demo password;
- serve the API over HTTPS;
- restrict `CORS_ORIGINS`;
- replace the sample documents, costs, PM plans and users with the plant's own.

---

## 7. Demo script (about 10 minutes)

1. **Sign in as planner.** On the Dashboard, PUMP-101 is critical (5.2 mm/s, RUL about 2 days).
2. **Digital twin:**
   - switch to **3D** and drag the forecast to +14 days;
   - open PUMP-101: the DE bearing is the weak component;
   - in **what-if**, set load to 120 % and ambient to +15 °C (wear about 3.5×), then tick "maintain today".
3. **Diagnose with AI** on the alert. The work order cites the manual and the LOTO SOP. The planner **approves**, assigns using the suggestions, and issues the **permit** (locks plus lock numbers).
4. **On a phone, sign in as the technician.** Start the job, tick the checklist, take a photo, record the part and complete. Back as planner, **verify**.
5. **Spare parts:** the urgent purchase request and the stock movement are visible.
6. **Troubleshoot:**
   - bearing-fault sound → BPFO match;
   - HMI photo with no machine selected → OCR reads A-102 → compressor;
   - on PUMP-101 *Assets*, upload a vibration CSV → envelope spectrum with defect markers and the classifier result.
7. **Assistant:** ask in Hindi, then ask an off-topic question to show the refusal. Give a 👎 with a comment.
8. **Knowledge graph:** import `data/graph/fmea_sample.csv` → RPN table; the diagnosis now shows the "FMEA RPN" path.
9. **Model monitoring:** heat-wave demo → retrain (job progress) → quality gate → promote.
10. **Reports:** export a PDF. Switch the UI to Tamil. On **Admin**, show the audit trail.

---

## 8. Testing, validation and evidence

| What | Result |
|---|---|
| Backend + gateway tests (pytest) | **85 passed** on SQLite; the full suite also passes on **PostgreSQL** (84 at the time of that run, before the what-if test was added) |
| Browser tests (Playwright) | **22 passed**: every page scanned with axe (WCAG 2.1 AA, no serious/critical issues), the full work-order flow across two users (desktop + phone), streaming chat with feedback, role gating, Hindi UI, mobile menu, 3D twin + what-if |
| Retrieval (offline embedder) | English: Hit@5 **100 %**, MRR **0.81** (18 questions). 9-language set: Hit@5 **100 %**, MRR **0.91** (15 questions) |
| Answer quality (offline) | Fact recall **0.86**; citation coverage **1.0**; citation support **1.0**; out-of-scope refusals **1.0** (14 questions) |
| Bearing faults (real CWRU data) | Random forest: **90 %** accuracy on an unseen load, **65 %** on an unseen fault size. At the app's alarm threshold, 99–100 % of faults are flagged with no false alarms on the 10 healthy test segments per split. Rule-based envelope only: 58 % |
| Remaining life (real NASA C-MAPSS FD001) | RMSE **11.9 cycles** (predict-the-mean baseline 41.9); **13.3** without the engine-age feature; PHM08 score 217.5; 92 % of engines within ±20 cycles |
| LLM providers | Wire-format contract tests for OpenAI, Groq, Anthropic, Gemini and Ollama covering chat, JSON mode, streaming and vision, plus error/fallback, transcription and embeddings. These run against a recorded-format fake server |
| Generative code paths | Translation, question condensing, streamed answers, LLM work-order JSON, LLM troubleshooting synthesis and vision parsing are all exercised through a real provider class against the fake server |
| Connectors | Real MQTT broker, OPC-UA server and Modbus server run in-process. Tests cover data reaching the database, outage buffering, restart recovery, bad-row isolation and a wrong API key |
| CMMS | Maximo, SAP PM and webhook request formats, tested with mocked HTTP |
| Code quality | ruff, ESLint (with jsx-a11y rules) and TypeScript are clean. `alembic check` reports the migrations match the models |
| CI | `.github/workflows/ci.yml` runs backend (SQLite), backend (PostgreSQL + TimescaleDB), frontend, e2e, Docker builds and compose validation |

Two things in the validation are worth knowing:

- **Absolute-RMS feature rejected.** An absolute-RMS feature gave about 6 points more on CWRU, but it mostly separated healthy recordings by level, which would not carry over to other sensors. It was dropped, and the trade-off is documented.
- **What the C-MAPSS number depends on.** The C-MAPSS result was checked with and without the engine-age feature, so it is not a single lucky number.

---

## 9. What is NOT yet proven

- **Paid LLM APIs:** never called live. Only their documented wire formats were tested. Run `make live-check` with real keys.
- **Not run in this build environment:**
  - a real Neo4j server (the driver code is tested with a mock);
  - `docker compose up` (the configuration was validated, but no Docker daemon was available here);
  - TimescaleDB (the hypertable migration activates only when the extension exists; CI runs it on the TimescaleDB image);
  - actual SMS, WhatsApp, e-mail or push delivery (the send logic was tested with mock transports).
- **Self-authored test data:** the evaluation question sets, the multilingual lexicon and the UI translations were written for this project. They need review by native speakers and plant engineers.
- **Fictional plant data:** the manuals, parts, prices, PM plans and sensor history are fictional (but technically realistic). Only the CWRU and C-MAPSS results use real data.
- **Image classifier:** demo-only until it is trained on real plant photos.
- **Not built yet:** SSO (SAML/OIDC), OPC-UA certificate security, and PII scrubbing of free text.

---

## 10. Folder map

```
backend/app/
  api/            REST routes: auth, chat, knowledge, assets (+waveform), operations, workorders, maintenance, models, insights (twin, graph, FMEA, costs), troubleshoot
  agents/         monitoring loop, diagnostic agent, multimodal troubleshooting agent
  auth.py         JWT, roles, API key, rate limits
  costs/          cost optimiser (failure modes, shutdown windows, knapsack)
  db/             models (24 tables), session + migrations, seed
  graph/          store (memory / Neo4j), builder, service (linking, ranking), FMEA import
  integrations/   CMMS adapters (Maximo, SAP PM, webhook)
  jobs.py         background jobs + scheduler
  llm/            providers (OpenAI-compatible, Anthropic, Gemini, Ollama, extractive), router, streaming
  maintenance/    workflow + LOTO, PM, inventory, assignment, notifications, reports
  ml/             anomaly, health, bearings (geometry), vibration features, bearing + image classifiers, waveform
  mlops/          registry, anomaly + RUL models, drift, performance, demo
  multimodal/     audio (envelope, STT), vision (OCR, thermal, vision LLM)
  observability.py Prometheus metrics, JSON logs
  rag/            loaders (OCR, tables), chunker, embeddings, vector store, retriever, multilingual, pipeline
  twin/           machine + plant twin, what-if
backend/migrations/  Alembic (initial schema, TimescaleDB hypertable)
backend/scripts/     ingest, build_graph, evaluate_rag, evaluate_answers, validate_public_datasets, train_image_classifier, check_live_setup, simulate_stream, make_samples
backend/tests/       85 tests (+ fake LLM upstream, synthetic vibration)
frontend/app/        20 routes; components/ (Nav, AppShell, Voice, Twin3D, WhatIf, Waveform, FMEA, ImageDataset…); lib/ (api, auth, i18n); public/ (PWA manifest, icons, service worker); e2e/ (Playwright)
gateway/             factorymind_gateway (sources, aggregator, outbox, poster), simulators, Dockerfile, example config
data/                knowledge base, ontology, FMEA sample, PM plans, users, costs, eval sets, samples, models/bearing_fault_classifier.joblib, public/results.json
docs/                this guide, architecture, API, validation, problem statement, SIH pitch, Cypher queries
```

---

## 11. Project description for a resume

**FactoryMind – AI Maintenance Co-pilot (SIH) | Python, FastAPI, Next.js, RAG, GraphRAG/Neo4j, LLMs, scikit-learn, PostgreSQL/TimescaleDB, MQTT/OPC-UA/Modbus | Dec 2026**

- Built a full-stack AI maintenance platform (FastAPI + Next.js PWA) that turns OEM manuals, SOPs, FMEA and work history into cited answers in 9 Indian languages. It uses hybrid dense + BM25 retrieval with reciprocal rank fusion, GraphRAG over a Neo4j failure-mode graph, and a multi-provider LLM router with offline fallback, reaching 100 % Hit@5 and 100 % citation support on its evaluation sets.
- Designed predictive-maintenance and multimodal diagnosis pipelines: a bearing-fault classifier on scale-free envelope features (90 % accuracy on unseen loads of the real CWRU dataset), an RUL model (RMSE 11.9 cycles on NASA C-MAPSS), OCR + vision-LLM photo analysis and a 3D digital twin with what-if simulation. Models are versioned in a registry with drift detection and quality-gated, human-approved retraining.
- Implemented the plant workflow end to end: role-based access with JWT and an audit log, digital permit-to-work with lockout/tagout, PM scheduling, spare-parts auto-reorder, escalating SMS/e-mail/push alerts, SAP PM/Maximo export, and an MQTT/OPC-UA/Modbus edge gateway with store-and-forward. It is verified by 85 backend tests, 22 Playwright tests with WCAG 2.1 AA scans, and CI on PostgreSQL/TimescaleDB.

Short version (2 lines):
*Built FactoryMind, an AI maintenance co-pilot (FastAPI, Next.js, RAG + GraphRAG, LLMs, scikit-learn). It combines cited multilingual answers, real-data-validated fault prediction (CWRU, C-MAPSS), a 3D digital twin, and a safe work-order workflow with permit-to-work and PLC connectivity.*

---

## 12. Likely judge questions (and honest answers)

- **"Is it just a ChatGPT wrapper?"** No. Retrieval, graph reasoning, anomaly and RUL models, bearing physics and the whole maintenance workflow run with no LLM at all; offline mode is the default. The LLM only improves wording, translation and free-form photo understanding, and it always has a fallback.
- **"How do you stop hallucination?"**
  - Answers may only use numbered context and must cite it.
  - The system refuses when retrieval confidence is low.
  - Citation support is measured automatically.
  - Spec questions prefer manuals over job notes.
- **"Your data is synthetic."** The plant data is a fictional sample. The fault models are validated on real public datasets (CWRU, C-MAPSS) with unseen-condition splits, and the FMEA import and photo labelling let a plant bring its own data on day one.
- **"Is it safe to act on?"**
  - Work cannot start without a permit that locks every isolation point.
  - The AI never promotes a model on its own.
  - Low-confidence answers say so.
  - Every change is audited.
- **"Will it work on our PLCs?"** The gateway speaks MQTT, OPC-UA and Modbus TCP and buffers through outages. It was tested against real protocol servers, not yet against plant hardware.
- **"Cost to run?"** It runs on one 8 GB server with no GPU in offline mode. Ollama with an 8B model on a modest on-prem GPU adds fluent multilingual answers without sending data outside the plant.
