# FactoryMind – Architecture

```mermaid
flowchart LR
  subgraph Plant
    S[Sensors / PLC / SCADA] -->|OPC-UA / MQTT gateway| ING[/POST /api/sensors/ingest/]
    D[OEM manuals · SOPs · CMMS work orders] -->|upload / batch ingest| LOAD
    T[Technician: photo · alarm text · audio · voice] --> MM
  end

  subgraph Backend [FastAPI backend]
    ING --> DB[(SQL: assets, readings, alerts,\nwork orders, model registry, predictions)]
    DB --> MON[Monitoring loop\nproduction anomaly + RUL models]
    REG[(Model registry\nversions · gates)] --> MON
    MON --> AL[Alerts] & PL[Prediction log]
    PL & AL --> MLOPS[Model monitoring\nPSI/KS drift · alert precision · RUL error]
    MLOPS -->|retrain → staging → human approval| REG

    LOAD --> CH[Chunker] --> EMB[Embedder] --> VS[(Vector + BM25 index)]
    ONTO[Ontology + work history\n+ LLM triples] --> KG[(Knowledge graph\nNeo4j / in-memory)]

    Q[Question + asset + language] --> RET[Hybrid retriever] --> LLM[LLM router\ncloud · Ollama · offline]
    VS --> RET
    KG -->|entity linking · failure-mode ranking\ngraph-linked sections| RET
    LLM --> ANS[Cited answer]

    MM[Multimodal agent\nOCR · thermal · vision LLM\nenvelope analysis · STT] --> KG
    MM --> RET
    AL --> AG[Diagnostic agent] --> KG
    AG --> WO[Work order] -->|closed| VS & KG & MLOPS

    MON --> TWIN[Digital twin\ncomponent health · forecast]
    KG --> TWIN
    KG --> COST[Cost optimiser\nPM vs breakdown · schedule]
    MON --> COST
  end

  subgraph Frontend [Next.js]
    UI[Dashboard · Twin · Assistant · Troubleshoot · Graph · Work orders · Costs · Models · Knowledge]
  end
  Frontend <--> Backend
```

## 1. RAG pipeline

| Stage | Design choice | Why |
|---|---|---|
| Loading | PDF (pypdf, per page), DOCX (headings preserved), Markdown front-matter metadata, CSV work orders → one document per record | Past work orders are the most valuable and most ignored knowledge; one-record-per-doc makes each fix individually retrievable |
| Chunking | Split on headings first, keep `Chapter > Section > Subsection` path, pack paragraphs to ~700 chars with 120-char overlap, split long lists at line/sentence boundaries | Manuals are hierarchical; the section path ("Troubleshooting > Bearing overheating") is strong retrieval signal and is shown to the user |
| Embedding | Pluggable. Default **feature-hashing embedder** (word uni/bi-grams + char tri-grams, domain synonym expansion) – zero download, deterministic. Production: `BAAI/bge-small-en-v1.5` or `nomic-embed-text` via Ollama | Must run on a plant PC with no internet; neural embedders are a config switch away |
| Index | numpy cosine index + BM25, persisted to disk, embedder signature stored to detect stale indexes | Dependency-free, milliseconds for 100k chunks; swap for Qdrant / pgvector at scale |
| Retrieval | Dense + BM25 fused with **Reciprocal Rank Fusion**, filtered by asset type (general SOPs always included), optional cross-encoder re-ranker | Dense handles "pump is shaking"; BM25 handles exact part numbers (`PX-OF-75`), error codes and bearing designations (`6309`) |
| Relevance gate | Passage kept only if it shares keywords or passes a dense-similarity floor; confidence = high/medium/low/none | Out-of-scope questions get an honest "not in knowledge base" instead of a hallucination |
| Generation | System prompt enforces: answer only from context, cite `[n]` for every claim, LOTO/PPE first for physical work, structured output, respond in chosen language | Safety-critical domain: groundedness and traceability over fluency |
| Conversation | Follow-ups condensed into a standalone question before retrieval | "What about the NDE one?" retrieves correctly |
| Feedback loop | Closed work orders are chunked and indexed immediately | The system gets smarter with every repair |

## 2. LLM layer

`app/llm/` exposes one interface – `chat(messages, json_mode)` – over six backends using plain HTTP (no vendor SDKs).
The router adds automatic fallback and tolerant JSON parsing (handles code fences / prose around JSON).

**Offline extractive provider**: when no generative model is available, answers are assembled from the
highest-overlap sentences of the retrieved passages (or the numbered procedure for "how to" questions), keeping
citations. The demo therefore works on any laptop, and the shop floor keeps working during an internet outage.

## 3. Predictive maintenance

- **Standards-based limits** – ISO 10816-3 vibration zones and OEM temperature alarm/trip limits per asset type.
- **Drift detection** – robust z-score (median/MAD) of the last 6 h against the asset's own healthy baseline;
  catches a motor going from 1.2 → 2.8 mm/s long before any absolute alarm.
- **Multivariate outliers** – IsolationForest trained per asset on its baseline window.
- **Health index** – weighted, limit-normalised deviation of each signal (0–100).
- **RUL** – linear trend of the smoothed health index over the last 7 days extrapolated to the failure
  threshold (40). Explainable for judges; drop-in replaceable with an LSTM/GBM trained on run-to-failure data
  (e.g. NASA C-MAPSS, CWRU bearing dataset, or the partner plant's history).

## 4. Diagnostic agent

Tool sequence (each step is logged and shown in the UI as an "agent trace"):

1. `read_asset_state` – master data, live vs baseline readings, health, RUL
2. `build_queries` – symptom query from *all* co-occurring open alerts (vibration + temperature ⇒ bearing)
3. `retrieve` – OEM troubleshooting + past work orders scoped to the asset type, plus the plant LOTO SOP
4. `plan` – LLM returns a JSON work order (title, cause, priority, steps, safety, parts, hours, citations)
5. `fallback` – deterministic planner builds the same structure from retrieved numbered steps and part numbers
6. `create_work_order` – persisted with citations; priority from alert severity × asset criticality

## 5. Knowledge graph & GraphRAG

**Schema** (`app/graph/builder.py`)

```
(Machine)-[:INSTANCE_OF]->(AssetType)-[:HAS_COMPONENT]->(Component)-[:HAS_FAILURE_MODE]->(FailureMode)
(FailureMode)-[:MANIFESTS_AS {weight}]->(Symptom)-[:DETECTED_BY {direction}]->(Signal)
(Component)-[:INSTRUMENTED_BY]->(Signal)            (ErrorCode)-[:INDICATES]->(Symptom), -[:RAISED_BY]->(AssetType)
(FailureMode)-[:RESOLVED_BY]->(Procedure)-[:REQUIRES_PART]->(SparePart {cost, stock, lead_time})
(Procedure)-[:FOLLOWS]->(SOP)     (Procedure|SOP)-[:DOCUMENTED_IN]->(Document section)
(MaintenanceEvent)-[:ON_MACHINE]->(Machine), -[:DIAGNOSED_AS]->(FailureMode), -[:USED_PART]->(SparePart)
```

**Sources:** curated ontology (5 asset types, 30 components, 29 failure modes, 22 symptoms, 15 alarm codes, 28 procedures,
20 spare parts), machines and work history from the database (each record auto-linked to its failure mode by keyword
evidence), every closed work order, and optional LLM triple extraction from manuals (validated against the schema before merge).

**Storage:** `MemoryGraphStore` (JSON-persisted, zero setup) or `Neo4jGraphStore` – Neo4j is the system of record
(Browser/Bloom, Cypher, read-only `/api/graph/cypher`), writes go through parameterised `MERGE`s with label/relationship
names whitelisted, and an in-process mirror serves the hot reasoning path.

**GraphRAG pipeline** (used by the assistant, diagnostic agent, troubleshooting agent, twin and cost optimiser):
1. *Entity linking* – symptom aliases (incl. shop-floor words like "shaking"), component names, part numbers, alarm codes.
2. *Sensor evidence* – anomaly findings → symptoms via `Symptom-[:DETECTED_BY]->Signal` with direction.
3. *Ranking* – for each failure mode of the asset type: Σ weight × confidence over matched symptoms, scaled by symptom
   coverage, plus a bonus for the same failure mode in this machine's history; normalised to relative likelihoods.
   Every result carries explanation paths, the missing symptoms to check, and the procedure with parts (stock, lead time) and SOPs.
4. *Graph-guided retrieval* – manual sections linked to the top procedures are added to the vector/BM25 hits.
5. *Citable graph context* – a compact facts passage is added to the prompt as its own numbered source.

## 6. Digital twin

- **Plant twin:** floor plan with every machine coloured by health; a slider shows forecast health at +N days (aligned with the
  production RUL model where it predicts a failure).
- **Machine twin:** schematic from the graph's component layout, live sensor badges at their mount points, sensors vs
  baseline and limits, **per-component health** (the machine's health loss apportioned by the graph likelihood of each
  component's failure modes; components no sensor can observe are shown as "not instrumented" rather than guessed),
  daily health history, 30-day linear forecast with uncertainty band, predicted failure date, likely failure modes.

## 7. Multimodal troubleshooting

| Modality | Offline (always) | With models configured |
|---|---|---|
| Text / error message | entity linking, alarm-code lookup (identifies the equipment type if no machine is selected) | – |
| Photo | Tesseract OCR (alarm codes, temperatures on thermal images), thermal-palette detection + blurred hotspot localisation, rust-colour fraction | Vision LLM (GPT-4o-mini, Claude, Gemini, Ollama llava/qwen2.5vl) returns observations, visible text and symptoms as JSON |
| Audio | level, crest factor, kurtosis, spectral flatness, band energies; **envelope spectrum** of the 2–8 kHz resonance band matched to BPFO/BPFI/BSF at the machine's live running speed; 2×/1× ratio | Whisper speech-to-text (Groq/OpenAI or local faster-whisper) for voice notes in Indian languages |
| Sensors | live findings of the production anomaly model | – |

Evidence from all modalities (with provenance and confidence) → graph ranking → retrieval → LLM synthesis (hypotheses with
supporting/contradicting evidence and checks to confirm) or a deterministic graph-based report → one click to a work order.

## 8. Maintenance cost optimisation

For each asset over horizon H: likely failure mode (graph) → repair hours, breakdown hours, collateral-damage factor, parts
(cost, stock, lead time). P(failure ≤ t) is lognormal around the production model's RUL (σ = 0.5); assets with no trend get
a health-adjusted background hazard (MTBF ≈ 2 years).

- Preventive = parts + labour + planned downtime (fraction of hourly loss, done in a planned stop)
- Residual risk = P(fail before missing parts arrive) × breakdown cost
- Breakdown = parts × collateral + overtime labour + full downtime (repair + emergency parts wait, capped at 2 days)
- Net benefit = P(fail ≤ H) × breakdown − preventive − residual risk

Urgent jobs first, then greedy by net benefit per technician-hour within the labour budget. Part warnings when stock is 0,
escalated to *expedite* when lead time ≥ predicted RUL. All assumptions are editable per asset (`PUT /api/costs/profile/{id}`).

## 9. Continuous model monitoring (MLOps)

| Concern | Implementation |
|---|---|
| Versioning | `ModelVersion` registry + joblib artifacts; statuses staging / production / archived / rejected; rollback |
| Models | `anomaly-detector` (per-asset baseline: robust stats + IsolationForest + reference sample); `rul-model` (v1 heuristic trend; v2+ GradientBoostingRegressor on run-to-failure trajectories) |
| Data drift | PSI (5 quantile bins) + KS test + standardised shift per asset × signal vs the production model's training reference. *Significant* only if statistically **and** practically significant. Drift on machines with genuine faults (limit alerts, confirmed alerts or RUL < 30 d) is labelled *explained by fault*; ≥ 40 % of healthy machines drifting on one signal → retraining recommended |
| Prediction performance | Alert precision per model version from technician feedback (closing an AI work order confirms its alert); RUL error of every logged prediction vs the actual intervention time; prediction volume |
| Controlled retraining | Retrain always creates a *staging* candidate with a quality-gate report vs production (anomaly: false-alarm and injected-fault detection rates on recent healthy data; RUL: backtest MAE overall and in the ≤ 7-day critical window). **Fault-aware guard:** machines with genuine faults keep their old baseline, so a developing fault is never learned as normal. Promotion requires a human click (or `force=true` override); after promotion, statistical alerts the new model no longer reproduces are auto-closed |
| Demo | `POST /api/models/demo/heat-wave` injects a +7 °C seasonal shift across the fleet |

## 10. Maintenance management (v3)

- **Work-order state machine** (`app/maintenance/workflow.py`): `open → approved → permit_issued → in_progress → done → verified`
  (or `cancelled`). Every transition checks the user's role and the order's state (HTTP 409 otherwise).
- **Permit-to-work / LOTO:** each asset type has isolation points (e.g. a pump: MCC breaker, suction valve, discharge valve).
  A permit (`PTW-YYYYMMDD-NNN`) is issued only when every point is locked with a lock number recorded; the asset goes to
  `maintenance` and returns to `running` only on verification.
- **Checklist + completion:** completion needs every checklist item ticked, resolution notes, and stock for the parts used
  (stock is issued as a movement). Completion feeds the learning loop, reschedules the PM plan and exports to the CMMS.
- **PM plans** (`data/pm_plans.json`, taken from the manuals): interval-based, due jobs become work orders `PM_LEAD_DAYS`
  ahead, no duplicates; calendar endpoint.
- **Spare parts:** stock, reorder point/qty, lead time; below reorder → purchase request + notification; a short predicted RUL
  marks the request urgent and checks lead time against RUL ("expedite"). Stock levels are mirrored into the graph.
- **Assignment:** suggestions score skill match (+3), on shift now (+2, plant time zone) and current workload (-0.25/h).
- **Notifications:** in-app, e-mail (SMTP), SMS / WhatsApp (Twilio), webhook (Teams/Slack), Web Push (VAPID). Unacknowledged
  critical alerts escalate to managers after `ESCALATION_MINUTES`, then to admins at twice that.
- **Reports:** MTBF, MTTR, availability, OEE (from production records), PM compliance, alert precision; CSV / Excel / PDF.
- **CMMS export:** IBM Maximo (OSLC), SAP PM (OData with CSRF token) or a generic webhook; failures are logged, never block the job.

## 11. Data realism and validation (v3)

- **Bearing physics:** defect frequencies (BPFO, BPFI, BSF, FTF) from bearing geometry for the actual bearings on each
  machine (6309/6311 pump, 6319 motor, 7014 spindle…, stored on graph components). Envelope analysis and the classifier
  work in *orders* of running speed, so they transfer across speeds and bearing sizes.
- **CWRU-trained bearing classifier:** random forest on scale-free features (kurtosis, crest factor, envelope peaks at
  defect orders relative to the envelope floor). Validated across unseen loads and unseen fault sizes; alarms at
  P(fault) ≥ 0.7 (see `docs/VALIDATION.md`). An absolute-level feature was rejected because it does not transfer between sensors.
- **Waveform ingest:** `POST /api/sensors/{id}/waveform` (WAV/CSV) → spectrum, envelope spectrum with defect markers,
  classifier + rules → stored capture and an alert.
- **RUL on NASA C-MAPSS FD001:** gradient boosting, RMSE 11.9 cycles (13.3 without the engine-age feature).
- **FMEA import:** the plant's own FMEA (CSV) updates the graph with S/O/D and RPN; RPN is a small prior in ranking.
- **Image classifier:** colour/texture features + random forest, trained from technicians' labelled photos, versioned in
  the registry (staging → human promotion). A synthetic demo set exists only to exercise the pipeline.
- **Scanned PDFs:** pages without a text layer are rendered and OCR'd (Tesseract, Indian language packs if installed);
  tables become Markdown; text inside figures is OCR'd.
- **Multilingual retrieval:** script detection, LLM translation to English for retrieval (offline: a maintenance lexicon
  for 8 Indian languages + romanised Hindi/Malayalam/Tamil), equipment-type inference to scope the search.

## 12. Platform (v3)

- **Auth:** JWT (HS256), PBKDF2 password hashes, roles technician < planner < manager < admin enforced per endpoint;
  machine-to-machine `X-API-Key` for ingest; login and chat rate limits; audit log of every write (`/api/audit`).
- **Database:** Alembic migrations on start; SQLite by default, PostgreSQL via `DATABASE_URL`; TimescaleDB hypertable +
  compression when the extension exists.
- **Background work:** jobs table + thread pool for retraining/re-indexing/validation (`/api/jobs/{id}`), asyncio
  scheduler for monitoring, escalation, PM generation, reorder checks and drift checks.
- **Observability:** Prometheus `/metrics` (HTTP latency, LLM latency/fallbacks, alerts), JSON logs, optional Sentry.
- **Edge gateway** (`gateway/`): MQTT, OPC-UA and Modbus TCP sources → per-asset aggregation → SQLite outbox
  (store-and-forward) → batched HTTPS to the API. Simulators for all three protocols.
- **Frontend:** sign-in with role-gated navigation, 9-language UI, PWA (installable, offline read cache, push), responsive
  layout for phones, voice input and read-aloud, streaming chat with history and feedback, 3D plant twin (three.js) with
  what-if scenarios, keyboard and screen-reader support (axe WCAG 2.1 AA checks in the e2e tests).

## 13. Data model

`User` · `AuditLog` · `Asset` · `SensorReading` (index asset+ts) · `WaveformCapture` · `Alert` · `WorkOrder` · `WOAttachment` ·
`MaintenanceLog` · `PMPlan` · `SparePartStock` · `StockMovement` · `PurchaseRequest` · `Notification` · `PushSubscription` ·
`ProductionRecord` · `Conversation` · `ChatMessage` · `Job` · `Document` · `ModelVersion` · `PredictionLog` ·
`TroubleshootCase` · `CostProfile`.

## 14. Security & deployment

- On-prem by default: Ollama + local embeddings ⇒ no plant data leaves the network.
- Docker Compose: API, web, optional TimescaleDB, Neo4j, Ollama, and the edge gateway with simulators (profiles).
- Before go-live: set `JWT_SECRET` and `GATEWAY_API_KEY`, change every demo password, put the API behind HTTPS,
  restrict `CORS_ORIGINS`. Not yet built: SSO (SAML/OIDC), PII scrubbing of free text, OPC-UA certificate security.

## 15. Scaling path

| Concern | Now | Larger deployments |
|---|---|---|
| Vector store | numpy + BM25 on disk | Qdrant / pgvector with hybrid search |
| Knowledge graph | in-memory / single Neo4j, FMEA import | Neo4j cluster, ontology curated with reliability engineers |
| Model registry | SQL + joblib files, human-gated promotion | MLflow registry |
| Telemetry | SQLite / PostgreSQL / TimescaleDB, edge gateway | Kafka or MQTT cluster in front of TimescaleDB |
| LLM | Ollama 8B / cloud API with fallback | vLLM-served Llama/Qwen on an on-prem GPU, or Indic models |
| Background jobs | in-process thread pool + scheduler | Celery/RQ workers with a shared broker |
