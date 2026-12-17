# FactoryMind REST API

Interactive docs with request/response schemas: **http://localhost:8000/docs** (Swagger) and `/redoc`.

## Assistant (RAG + LLM)
| Method | Path | Description |
|---|---|---|
| POST | `/api/chat` | `{question, asset_id?, language?, history?}` → `{answer, citations[], used_citations[], confidence, standalone_question, provider, model}` |
| GET | `/api/search?q=&asset_type=&doc_type=&k=` | Raw hybrid retrieval results (debug / knowledge-base search) |

## Knowledge base
| Method | Path | Description |
|---|---|---|
| GET | `/api/documents` | Indexed documents |
| GET | `/api/documents/stats` | Chunk counts by type, embedder signature |
| POST | `/api/documents/upload` | multipart: `file`, `doc_type` (manual/sop/log/other), `asset_type` |
| DELETE | `/api/documents/{filename}` | Remove a document and its chunks |
| POST | `/api/documents/reindex` | Rebuild the index from `data/` |

## Assets & telemetry
| Method | Path | Description |
|---|---|---|
| GET | `/api/assets` | Equipment register with status, health, RUL |
| GET | `/api/assets/{id}` | Asset + limits + alerts + work orders + maintenance history |
| GET | `/api/assets/{id}/telemetry?hours=168` | Sensor time series |
| POST | `/api/assets/{id}/evaluate` | Re-run anomaly detection / RUL for one asset |
| POST | `/api/sensors/ingest` | Batch of readings from a gateway; triggers evaluation |
| POST | `/api/monitoring/run` | Evaluate all assets |

## Alerts & work orders
| Method | Path | Description |
|---|---|---|
| GET | `/api/alerts?open_only=true` | Alerts |
| POST | `/api/alerts/{id}/ack` | Acknowledge |
| POST | `/api/alerts/{id}/diagnose` | Run diagnostic agent → `{work_order, trace[]}` |
| GET | `/api/work-orders?status=` | List |
| GET | `/api/work-orders/{id}` | Detail with parsed citations |
| POST | `/api/work-orders` | Create manually |
| PATCH | `/api/work-orders/{id}` | Update status / assignee / notes. `status=done` writes maintenance history and indexes the fix |

## Digital twin
| Method | Path | Description |
|---|---|---|
| GET | `/api/twin` | Plant twin: floor plan, machines with health, RUL, 30-day health forecast |
| GET | `/api/twin/{asset_id}` | Machine twin: signals vs baseline/limits, component health, degradation history + forecast, likely failure modes |

## Knowledge graph (GraphRAG)
| Method | Path | Description |
|---|---|---|
| GET | `/api/graph/stats` | Backend, node/edge counts by label/type |
| GET | `/api/graph?asset_id=&asset_type=` | Subgraph for visualisation |
| GET | `/api/graph/node/{id}` | Node properties + incoming/outgoing relationships |
| GET | `/api/graph/symptoms?asset_type=` | Symptoms relevant to an equipment type |
| POST | `/api/graph/diagnose` | `{asset_id?, asset_type?, symptoms[], text?, use_sensors}` → ranked failure modes with paths, parts, SOPs |
| POST | `/api/graph/cypher` | Read-only Cypher (GRAPH_BACKEND=neo4j) |
| POST | `/api/graph/rebuild` | Rebuild from ontology + database |

## Multimodal troubleshooting
| Method | Path | Description |
|---|---|---|
| POST | `/api/troubleshoot` | multipart: `asset_id?`, `description?`, `error_text?`, `image?`, `audio?` → evidence per modality, ranked failure modes, report, citations, trace |
| GET | `/api/troubleshoot` · `/api/troubleshoot/{id}` | Case history / case |
| POST | `/api/troubleshoot/{id}/work-order` | Create a work order from a case |
| GET | `/api/troubleshoot/samples[/{name}]` | Demo media |

## Cost optimisation
| Method | Path | Description |
|---|---|---|
| GET | `/api/costs/optimize?horizon_days=30&labour_hours=40` | Per-asset PM vs breakdown economics, recommendations, labour-constrained schedule, part warnings |
| PUT | `/api/costs/profile/{asset_id}` | Edit downtime ₹/h, labour rate, crew size, planned-downtime factor |

## Model monitoring (MLOps)
| Method | Path | Description |
|---|---|---|
| GET | `/api/models` | Registry: versions, status, metrics, quality gates |
| GET | `/api/models/monitoring` | Drift report, alert precision, RUL live error, prediction volume |
| POST | `/api/models/{name}/retrain` | Train a staging candidate + gate report (`anomaly-detector`, `rul-model`) |
| POST | `/api/models/{name}/versions/{v}/promote?force=` | Human-approved promotion (409 if the gate failed and not forced) |
| POST | `/api/models/{name}/versions/{v}/reject` · `/api/models/{name}/rollback` | Lifecycle |
| POST | `/api/alerts/{id}/feedback` | `{label: confirmed | false_alarm}` - ground truth |
| POST | `/api/models/demo/heat-wave` | Demo: fleet-wide seasonal drift |

## Authentication and users (v3)
All `/api/*` routes need `Authorization: Bearer <token>` except `/api/health`, `/api/auth/login` and the troubleshoot samples.
Roles: technician < planner < manager < admin. Ingest routes also accept `X-API-Key: $GATEWAY_API_KEY`.
| Method | Path | Description |
|---|---|---|
| POST | `/api/auth/login` | `{username, password}` → `{access_token, user}` (rate limited) |
| GET/PATCH | `/api/auth/me` | profile; update language / e-mail / phone |
| POST | `/api/auth/change-password` | own password |
| GET | `/api/team` | technicians with skills, shift, on-shift now, workload |
| GET/POST/PATCH | `/api/users`, `/api/users/{username}` | admin: users, roles, reset password, deactivate |
| GET | `/api/audit` | admin: every write with user, path, status |

## Work-order workflow (v3)
| Method | Path | Role | Description |
|---|---|---|---|
| GET/POST | `/api/work-orders` | technician | list (`status`, `mine`, `asset_id`) / create |
| GET/PATCH | `/api/work-orders/{id}` | technician / planner | detail (checklist, isolation points, attachments) / edit, assign |
| GET | `/api/work-orders/{id}/suggest-assignee` | planner | ranked technicians with reasons |
| POST | `.../approve`, `.../permit`, `.../start`, `.../checklist`, `.../complete`, `.../verify`, `.../cancel` | see ARCHITECTURE | state transitions (409 if not allowed) |
| POST/GET | `.../attachments`, `.../attachments/{att_id}` | technician | photos / PDFs / MP4 up to 15 MB |

## Maintenance planning (v3)
| Method | Path | Description |
|---|---|---|
| GET/POST/PATCH | `/api/pm/plans` | preventive plans |
| POST | `/api/pm/generate` | create due PM work orders |
| GET | `/api/pm/calendar?start=&days=` | calendar entries (overdue flagged) |
| GET/PATCH | `/api/inventory/parts` | stock, reorder points |
| GET | `/api/inventory/movements` | issues and receipts |
| GET/POST | `/api/inventory/purchase-requests` | list / raise; `.../{id}/order` (manager), `.../{id}/receive` |
| GET | `/api/reports/kpis?start=&end=` | MTBF, MTTR, availability, OEE, PM compliance per asset |
| GET | `/api/reports/export?fmt=csv\|xlsx\|pdf` | downloadable report |
| GET | `/api/notifications`, POST `/read-all`, `/{id}/read`, `/test` | inbox |
| GET/POST | `/api/push/vapid-public-key`, `/api/push/subscribe` | Web Push |

## Data, models and integrations (v3)
| Method | Path | Description |
|---|---|---|
| POST | `/api/chat/stream` | SSE: `meta` → `delta`… → `done` |
| GET/DELETE | `/api/conversations`, `/api/conversations/{id}` | saved chats (owner only) |
| POST | `/api/chat/messages/{id}/feedback` | 👍/👎 with comment; `/api/chat/feedback-stats` |
| POST | `/api/stt` | speech-to-text for browsers without Web Speech |
| POST | `/api/sensors/{asset}/waveform` | vibration capture (WAV / CSV + sample_rate, rpm, DE/NDE) → spectra, classifier, alert |
| GET | `/api/sensors/{asset}/waveforms`, `/api/waveforms/{id}` | stored captures with spectra |
| POST | `/api/twin/{asset}/what-if` | load %, ambient ΔT, hours/day, maintain today → baseline vs scenario |
| GET/POST | `/api/graph/fmea` | RPN ranking / import FMEA CSV (planner) |
| GET/POST | `/api/vision/dataset` | labelled photos for the image classifier |
| POST | `/api/models/{name}/retrain` | background job (also `image-classifier`, `bearing-fault-classifier`) |
| GET | `/api/jobs`, `/api/jobs/{id}` | background job status and result |
| GET | `/api/system/status` | scheduler, notification channels, CMMS export history |
| GET | `/metrics` | Prometheus metrics |

## System
| Method | Path | Description |
|---|---|---|
| GET | `/api/dashboard` | KPIs, at-risk assets, knowledge stats |
| GET | `/api/health` | LLM provider/model/reachability, embedder, index size |

### Example

```bash
curl -s localhost:8000/api/chat -H 'Content-Type: application/json' \
  -d '{"question":"bearing temperature 78 C after greasing, normal?","asset_id":"PUMP-101","language":"hi"}' | jq
```
