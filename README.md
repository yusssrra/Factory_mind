~ FactoryMind ~

Maintenance assistant for industrial plants. Smart India Hackathon, theme Smart Automation / Industry 4.0, software category.

FactoryMind predicts machine failures from sensor data and explains them using the plant's own manuals, SOPs, FMEA sheets and work history. It guides the repair through a safe work-order process and adds every completed job back to its knowledge base.

~ The problem ~

Indian plants run thousands of pumps, motors, compressors, CNC spindles and conveyors. Most unplanned downtime does not come from a lack of data. It comes from knowledge not reaching the technician when a machine fails:

- Manuals are long PDFs, usually only in English.
- Experienced technicians' knowledge is rarely written down.
- Sensor alarms say a value is high but not what to do about it.
- Work history sits on paper or in a CMMS that nobody searches.
- Many technicians work in Hindi, Tamil, Malayalam and other languages.
- Many plants cannot send data to public cloud services, and shop-floor internet is often poor.

~ What it does ~

FactoryMind combines the plant's documents and work history with live machine data. Technicians get answers with citations, early warnings and ready-to-use work orders on their phone, in their own language, with or without internet. It also runs the maintenance process: approval, permit-to-work with lockout/tagout, checklists, spare parts, preventive maintenance and reports.

~ Features ~

| Feature | Description |
|---|---|
| Question answering (RAG + LLM) | Answers come with citations from manuals, SOPs and work history, found by hybrid retrieval (dense embeddings, BM25 and reciprocal rank fusion). Answers stream as they are generated, and the system refuses when the documents do not contain the answer. Supports 9 Indian languages, saves chat history and records feedback on answers. |
| Knowledge graph (GraphRAG, Neo4j) | Links machines to components, failure modes, symptoms and sensors, along with fixes, spare parts, SOPs and each machine's history, to show why a failure is likely. The plant's FMEA sheet (with RPN) can be imported. |
| Digital twin | 2D or 3D (three.js) view of the plant with component health and a 30-day degradation forecast. A what-if panel shows the effect of changing load, ambient temperature or running hours, or of doing maintenance today. |
| Multimodal troubleshooting | Accepts a photo, alarm text, voice or sound recording, or a vibration capture. Photos are analysed with OCR, thermal analysis, a trainable image classifier and an optional vision LLM. Sound is analysed with bearing-frequency envelope analysis and a bearing classifier trained on the CWRU dataset. All of this is combined with sensor data, the knowledge graph and the manuals. |
| Predictive maintenance | Anomaly detection per asset (ISO 10816 limits, baseline drift, IsolationForest), a health index and remaining useful life, validated on NASA C-MAPSS. |
| Maintenance management | Work-order workflow with permit-to-work and lockout/tagout, checklists and photo attachments. Also covers preventive maintenance plans with a calendar, spare parts with automatic reorder, and job assignment by skill and shift. KPI reports (MTBF, MTTR, OEE) export to CSV, Excel and PDF. |
| Cost optimisation | Compares preventive cost with expected breakdown cost across the top three failure modes. Takes planned shutdown windows into account and schedules jobs within a technician-hour budget (0/1 knapsack). |
| Model monitoring | Detects data drift (PSI and KS tests) and tracks live model performance. Models are versioned, and retraining runs as a background job. A new model is promoted only after it passes a quality check and a manager approves it. |
| Notifications | In-app, e-mail, SMS, WhatsApp, webhook (Teams or Slack) and Web Push. Critical alerts that nobody acknowledges are escalated to managers and then to admins. |
| Edge gateway | Reads data over MQTT, OPC-UA and Modbus TCP, stores it on disk during network outages and sends it to the API in batches. Simulators for all three protocols are included. |
| Platform | JWT sign-in with four roles and an audit log. Database migrations with Alembic on SQLite or PostgreSQL/TimescaleDB. Prometheus metrics and work-order export to SAP PM or Maximo. The web app can be installed on a phone as a PWA and supports voice input and read-aloud. |

~ Architecture ~

```mermaid
flowchart LR
    subgraph Shop floor
        PLC[PLC, Modbus TCP]
        OPC[OPC-UA server]
        MQ[MQTT broker]
        VIB[Vibration collector]
    end

    GW[Edge gateway<br/>aggregation and SQLite buffer]
    PLC --> GW
    OPC --> GW
    MQ --> GW

    subgraph Server [FastAPI backend]
        API[REST and SSE API<br/>JWT, roles, audit log]
        ML[Monitoring and ML<br/>anomaly, health, RUL, bearing classifier]
        KG[(Knowledge graph<br/>in-memory or Neo4j)]
        RAG[(Search index<br/>dense and BM25)]
        LLM[LLM router<br/>cloud, Ollama or offline]
        AG[Agents<br/>diagnosis and troubleshooting]
        MM[Maintenance<br/>workflow, LOTO, PM, inventory, reports]
        NT[Notifications<br/>and escalation]
        DB[(SQLite or PostgreSQL<br/>with TimescaleDB)]
    end

    GW -- HTTPS with API key --> API
    VIB -- WAV or CSV --> API
    API --> ML & AG & MM
    AG --> KG & RAG & LLM
    ML --> DB
    MM --> DB & NT
    MM -- export --> CMMS[SAP PM or Maximo]
    API <--> WEB[Next.js web app<br/>desktop and phone]
```

~ Tech stack ~

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI, SQLModel, SQLAlchemy, Alembic, NumPy, SciPy, scikit-learn, Tesseract OCR, pdfplumber, pypdfium2, PyJWT |
| Retrieval and LLMs | Hybrid search (embeddings with BM25 and RRF), GraphRAG, LLM providers OpenAI, Groq, Anthropic, Gemini and Ollama with an offline fallback, vision models, Whisper speech-to-text |
| Data | SQLite, PostgreSQL, TimescaleDB, Neo4j |
| Frontend | Next.js 15, React 19, TypeScript, three.js, service worker and Web Push |
| Edge | paho-mqtt, asyncua, pymodbus, httpx |
| Operations | Docker Compose, GitHub Actions, Prometheus, JSON logging, Sentry (optional) |
| Testing | pytest, Playwright, axe-core, ruff, ESLint |

~ Getting started ~

The default configuration runs offline and needs no API keys.

Requirements: Python 3.10 or later and Node 20 or later. Optional: [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) for photos and scanned PDFs, and ffmpeg for audio formats other than WAV.

```bash
git clone <your-repo-url> factorymind
cd factorymind
cp .env.example .env
```

Start the backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

The first start creates the database and loads a demo plant. API documentation is at http://localhost:8000/docs.

Start the web app in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Then open http://localhost:3000.

~ Demo accounts ~

| Username | Password | Role |
|---|---|---|
| admin | admin@123 | Admin |
| manager | manager@123 | Manager |
| planner | planner@123 | Planner |
| ravi, sana, prakash, jose, kiran, meera | tech@123 | Technician (each with different skills, shifts and languages) |

The accounts are defined in `data/users.json`. Change every password before real use.

~ Docker ~

```bash
docker compose up --build                          # API and web app
docker compose --profile graph up --build          # adds Neo4j (set GRAPH_BACKEND=neo4j)
docker compose --profile timescale up --build      # adds TimescaleDB (set DATABASE_URL)
docker compose --profile local-llm up --build      # adds Ollama (set LLM_PROVIDER=ollama)
docker compose --profile gateway up --build        # adds the edge gateway and protocol simulators (set GATEWAY_API_KEY)
```

~ Configuration ~

All settings are in `.env`. See `.env.example` for the full list.

| Goal | Settings |
|---|---|
| Local LLM | `LLM_PROVIDER=ollama`, `LLM_MODEL=llama3.1:8b`, `VISION_MODEL=llava` |
| Cloud LLM | `LLM_PROVIDER` set to `groq`, `openai`, `anthropic` or `gemini`, plus the matching API key |
| Neo4j | `GRAPH_BACKEND=neo4j`, then run `python -m scripts.build_graph` |
| PostgreSQL or TimescaleDB | `DATABASE_URL=postgresql+psycopg://user:pass@host:5432/factorymind` |
| Live data from PLCs | `GATEWAY_API_KEY` on the API, then edit `gateway/gateway.example.yaml` |
| Notifications | `SMTP_*`, `TWILIO_*`, `NOTIFY_WEBHOOK_URL` (each one optional) |
| CMMS export | `CMMS_PROVIDER` set to `sap_pm`, `maximo` or `webhook`, plus `CMMS_URL` and credentials |

If the configured LLM is unavailable, the system falls back to offline mode and still answers. After configuring real services, run `make live-check` to test them.

~ Tests and results ~

```bash
make test        # backend and gateway tests
make e2e         # browser tests with accessibility checks
make eval        # retrieval quality
make answers     # answer quality
make validate    # results on the CWRU and NASA C-MAPSS datasets
make lint        # ruff, ESLint and TypeScript checks
```

| Check | Result |
|---|---|
| Backend and gateway tests | 85 passed, also run on PostgreSQL |
| Browser tests | 22 passed. They cover the full work-order process on desktop and phone, streaming chat, role permissions, the 9-language interface and the 3D twin, plus a WCAG 2.1 AA scan of every page |
| Retrieval (offline) | Hit@5 100% and MRR 0.81 in English. Hit@5 100% and MRR 0.91 across 9 languages |
| Answer quality (offline) | Fact recall 0.86, citation coverage 1.0, citation support 1.0, correct refusals 1.0 |
| Bearing faults (CWRU dataset) | 90% accuracy on an unseen load and 65% on an unseen fault size. At the alarm threshold, 99 to 100% of faults were flagged, with no false alarms on the 10 healthy test segments in each split. |
| Remaining life (NASA C-MAPSS FD001) | RMSE of 11.9 cycles, against 41.9 for predicting the mean |

Full details are in [docs/VALIDATION.md](docs/VALIDATION.md). The GitHub Actions workflow in `.github/workflows/ci.yml` runs these checks on every push, including a PostgreSQL and TimescaleDB job and the Docker builds.

## Demo walkthrough

1. On the dashboard, PUMP-101 is critical, with vibration at 5.2 mm/s and about two days of remaining life.
2. In the digital twin, switch to 3D, move the forecast slider and open PUMP-101. The drive-end bearing is the weakest component. In the what-if panel, try 120% load.
3. Run the diagnosis on the alert. It produces a work order that cites the manual and the lockout procedure. As the planner, approve it, assign it, and issue the permit once every isolation point is locked.
4. Sign in as a technician on a phone. Start the job, complete the checklist, attach a photo and close the job. Then sign in as the planner again and verify it.
5. In troubleshooting, the bearing sound sample matches the outer-race defect frequency. The HMI photo is read by OCR as alarm A-102, which identifies the compressor.
6. In the assistant, ask a question in Hindi, then ask an unrelated question to see it refuse.
7. In model monitoring, run the heat-wave scenario to cause drift, then retrain, review the quality check and promote the new model.
8. Export a PDF report, and review the audit log on the admin page.

The full demo script is in [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md).

~ Project structure ~

```
factorymind/
  backend/
    app/
      api/            REST and SSE routes
      agents/         monitoring, diagnosis and troubleshooting agents
      rag/            document loading (OCR, tables), chunking, embeddings, retrieval, multilingual support
      graph/          knowledge graph (in-memory or Neo4j), failure ranking, FMEA import
      llm/            LLM providers with fallback and streaming
      ml/, mlops/     anomaly detection, health, RUL, bearing and image classifiers, model registry, drift
      maintenance/    workflow and lockout/tagout, PM plans, inventory, assignment, notifications, reports
      twin/           digital twin and what-if
      multimodal/     audio and image analysis
      integrations/   SAP PM, Maximo and webhook export
      db/             schema, migrations, seed data
    migrations/       Alembic
    scripts/          ingestion, evaluation, validation, training, service checks
    tests/
  frontend/           Next.js web app (app, components, lib, public, e2e)
  gateway/            edge gateway and protocol simulators
  data/               manuals, SOPs, work history, ontology, FMEA sample, PM plans, demo files
  docs/               project guide, architecture, API, validation, pitch
  docker-compose.yml
```

~ Documentation ~

| Document | Contents |
|---|---|
| [docs/PROJECT_GUIDE.md](docs/PROJECT_GUIDE.md) | Full explanation of every module, example flows, demo script, common questions |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System design and scaling options |
| [docs/API.md](docs/API.md) | REST API reference |
| [docs/VALIDATION.md](docs/VALIDATION.md) | Results on the CWRU and C-MAPSS datasets |
| [docs/PROBLEM_STATEMENT.md](docs/PROBLEM_STATEMENT.md) | Problem statement |
| [docs/SIH_PITCH.md](docs/SIH_PITCH.md) | Presentation outline |
| [gateway/README.md](gateway/README.md) | Edge gateway setup |

~ Limitations ~

- The manuals, parts, prices, PM plans and sensor history are sample data. They are realistic but fictional. Only the CWRU and C-MAPSS results use real data.
- Paid LLM APIs, a running Neo4j server and real SMS, WhatsApp and push delivery have only been tested against mocks. Run `make live-check` with real credentials to test them.
- The image classifier  is a demo until it is trained on real photos from the plant.
- The interface translations and the multilingual word list need review by native speakers.
- Not yet built: single sign-on (SAML or OIDC), OPC-UA certificate security, and removal of personal data from free-text notes.

~ Before production use ~

- Set `JWT_SECRET` and `GATEWAY_API_KEY`.
- Change all demo passwords.
- Serve the API over HTTPS.
- Restrict `CORS_ORIGINS`.
- Replace the sample data with the plant's own documents, costs and users.

~ Roadmap ~

- Pilot with a partner plant's manuals, FMEA and sensor data
- Single sign-on (SAML or OIDC) and OPC-UA certificate security
- Qdrant or pgvector for large document collections
- On-premises Indic language models served with vLLM
- Image classifier trained on real shop-floor photos

~ License ~

Add a license before publishing. MIT is a common choice for hackathon projects.
