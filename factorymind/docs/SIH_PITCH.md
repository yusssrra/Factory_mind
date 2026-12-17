# SIH Presentation Outline – FactoryMind

Use this as the skeleton for the idea-submission PPT (the official SIH template) and the final-round pitch.

## Slide 1 – Title
FactoryMind: An offline-capable AI co-pilot for industrial maintenance · PS ID · Team name · Institute

## Slide 2 – Problem
- Technicians spend hours searching 300-page English manuals during a breakdown
- Tribal knowledge retires with senior staff; past fixes are buried in CMMS free text
- Sensor alarms say *that* something is wrong, never *what to do*
- Language and connectivity barriers on Indian shop floors

## Slide 3 – Solution (one sentence + 6 icons)
"Ask your plant anything – show it a photo, let it hear the machine – and get a cited, explained diagnosis, an early
warning, the cheapest time to act, and a ready work order."
RAG + GraphRAG assistant · Digital twin · Multimodal troubleshooting · Cost optimisation · Self-monitoring ML · Multilingual & offline

## Slide 4 – Architecture
Use the diagram from `docs/ARCHITECTURE.md`. Highlight: hybrid retrieval, LLM router with offline fallback,
diagnostic agent, closed learning loop.

## Slide 5 – Technical approach
- RAG: heading-aware chunking, dense + BM25 + Reciprocal Rank Fusion, asset-type scoping, cross-encoder re-ranking
- GraphRAG on Neo4j: machine → component → failure mode → symptom → sensor; parts, SOPs, history; entity linking,
  explainable failure-mode ranking, graph-guided retrieval
- LLM: Llama 3.1 / Qwen 2.5 via Ollama on-prem (+ llava for images); any cloud LLM pluggable; citations enforced; refusal when ungrounded
- Multimodal: OCR + thermal hotspot + vision LLM; acoustic envelope analysis matched to bearing defect frequencies; Whisper STT
- Predictive maintenance: ISO 10816-3 + robust drift + IsolationForest → health index → RUL (GBR)
- Digital twin: component health via the graph, degradation forecast, predicted failure date
- Cost optimiser: lognormal failure risk from RUL × breakdown economics vs preventive cost, labour-constrained schedule
- MLOps: model registry, PSI/KS drift with fault-vs-drift disambiguation, alert precision, quality-gated human-approved retraining
- Stack: FastAPI, SQLModel, scikit-learn, SciPy, Neo4j, Tesseract, Next.js, Docker

## Slide 6 – Demo screenshots
Plant twin with forecast slider → machine schematic with the failing DE bearing → knowledge-graph explanation →
troubleshooting from a phone recording (BPFO match) and an HMI photo (OCR A-102) → cost optimiser (expedite the bearing kit)
→ heat-wave drift → retrain → gate → promote

## Slide 7 – Feasibility & results
- Runs on an 8 GB laptop with no internet (offline mode) – shown live
- Retrieval Hit-rate@5 = 100%, MRR 0.80 on the 18-question test set with the offline embedder (add your numbers with bge-small)
- RUL: gradient-boosting v2 cuts the error in the last week before failure from 9.7 to 1.9 days vs the v1 heuristic (held-out run-to-failure backtest)
- Drift retraining: false alarms on healthy machines after a +7 °C heat wave drop from 12 % to 0 % while injected-fault detection stays at 100 %
- Audio: outer-race bearing defect recognised from its envelope-spectrum peak at 3.05× shaft speed
- Answer latency: < 1 s offline, 2–5 s with an 8B local LLM on CPU/GPU
- Real data: bearing classifier trained on CWRU - 90 % accuracy on an unseen load, 65 % on an unseen fault size; at the alarm threshold 99-100 % of faults flagged with no false alarms on the 10 healthy test segments per split
- NASA C-MAPSS FD001 remaining-life RMSE 11.9 cycles (predict-the-mean baseline 41.9)
- Multilingual retrieval: Hit-rate@5 100 %, MRR 0.91 on 15 questions in 9 languages (offline lexicon)
- Answer quality (offline mode): 86 % fact recall, 100 % of answer lines cited and supported, 100 % correct refusals
- 85 backend/gateway tests (also on PostgreSQL) + 22 browser tests including WCAG 2.1 AA scans
- Full maintenance loop: work order → permit-to-work with LOTO → checklist → parts issued → verification

## Slide 8 – Impact
- MTTD –50%, MTTR –20–30%, unplanned downtime –25% (pilot targets)
- Money: the cost optimiser shows expected savings in ₹ per month and which spares to stock / expedite
- Trust: every diagnosis is explained (graph paths), cited (manuals) and monitored (drift + precision)
- Safety: every physical task starts with the plant's LOTO procedure
- Knowledge retention: every repair becomes searchable
- Inclusive: 9 Indian languages

## Slide 9 – Business model / scalability
On-prem licence per plant for MSMEs · OEM partnerships (ship the assistant with the manual) · CMMS integrations
(SAP PM, Maximo) · Path to voice-first app and edge deployment.

## Slide 10 – Risks & mitigations
| Risk | Mitigation |
|---|---|
| LLM hallucination in safety-critical work | Grounding-only prompt, mandatory citations, relevance gate & refusal, human approval of work orders |
| Poor-quality scanned manuals | OCR stage (roadmap), human-in-the-loop document QA |
| Data privacy | Fully on-prem with Ollama; no cloud dependency |
| Sensor data gaps | Rule + statistical layers degrade gracefully; works with manual readings |

## Slide 11 – Roadmap
Permanent accelerometers + trained acoustic classifiers (CWRU/IMS) · OCR of scanned/handwritten logs · FMEA import
into the graph · SAP PM / Maximo connectors · mobile PWA for technicians · MLflow + scheduled drift jobs · AR overlay of the twin

## Slide 12 – Team & references
ISO 10816-3 (vibration severity) · Lewis et al. 2020 (RAG) · Cormack et al. 2009 (Reciprocal Rank Fusion) ·
Liu et al. 2008 (Isolation Forest) · BAAI bge embeddings
