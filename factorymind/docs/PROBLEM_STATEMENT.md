# Problem Statement – FactoryMind: Industrial Maintenance

> Replace this section with the exact wording and PS ID from the official SIH portal. The solution below is
> designed to the common shape of SIH industrial-maintenance / smart-automation problem statements:
> AI-assisted maintenance knowledge retrieval, predictive maintenance, and offline-capable RAG + LLM systems.

## Background

Indian manufacturing plants (MSMEs and large PSUs alike) run thousands of rotating assets – pumps, motors,
compressors, conveyors, CNC machines. Unplanned downtime is the single largest controllable loss, and it
is driven less by a lack of data than by a lack of *access* to knowledge at the moment of failure:

- **Knowledge is scattered and unsearchable.** OEM manuals (hundreds of PDF pages, often English-only),
  plant SOPs, and years of work-order history sit in cupboards, shared drives and the CMMS.
- **Expertise is retiring.** Senior technicians carry tribal knowledge ("this pump runs hot if you over-grease
  it") that is never written down in a form the next person can find.
- **Reactive maintenance dominates.** Condition data (vibration, temperature, current) is either not
  analysed or only raises raw threshold alarms with no guidance on what to do.
- **Language barrier.** Many shop-floor technicians are more comfortable in Hindi or their regional language
  than in English technical documentation.
- **Connectivity and data-privacy constraints.** Many plants cannot send operational data to public cloud
  APIs, and shop floors often have poor internet.

## Problem

Design and build an AI system that:

1. Ingests heterogeneous maintenance documents (PDF, DOCX, text, CSV work-order exports) into a searchable
   knowledge base.
2. Lets technicians ask questions in natural language (and in Indian languages) and receive **accurate,
   source-cited, safety-aware** answers using Retrieval-Augmented Generation with an LLM.
3. Monitors equipment sensor data to detect anomalies early and estimate remaining useful life.
4. Converts alerts into actionable, grounded maintenance work orders.
5. Maintains a **digital twin** of each machine (current health, sensor readings, predicted degradation).
6. Models relationships between machines, components, failure types, spare parts and procedures in a **knowledge graph (GraphRAG, Neo4j)**.
7. Supports **multimodal troubleshooting** from images, error messages and audio recordings.
8. **Optimises maintenance cost** by comparing preventive maintenance against expected breakdown cost.
9. **Continuously monitors its own models**: data drift, prediction performance, versioning and controlled retraining.
10. Can run **fully on-premise / offline**.

## Expected outcomes / KPIs

| KPI | Target in pilot |
|---|---|
| Mean time to diagnose (MTTD) | –50% (minutes instead of hours searching manuals / calling experts) |
| Mean time to repair (MTTR) | –20–30% |
| Unplanned downtime on monitored assets | –25% through early warning |
| Answer groundedness | 100% of factual statements cited; refusal when not in knowledge base |
| Retrieval quality | Hit-rate@5 ≥ 90% on plant-specific question set |

## Stakeholders

Maintenance technicians · maintenance planners/engineers · plant heads · EHS (safety) officers · OEMs
