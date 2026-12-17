"""Multimodal troubleshooting agent.

A technician submits any mix of: free-text description, error/alarm message, photo (incl. thermal image or HMI
screen), audio (machine sound or a voice note). The agent:
  1. extracts evidence from every modality -> symptoms with confidence and provenance
     (text/error codes: graph entity linking; image: OCR + thermal/colour heuristics + vision LLM;
      audio: envelope/bearing-frequency analysis + speech-to-text)
  2. adds live sensor evidence for the selected machine
  3. ranks failure modes on the knowledge graph (GraphRAG) - explanation paths, history, parts, SOPs
  4. retrieves manual/SOP passages (hybrid search + graph-linked sections)
  5. synthesises a diagnosis with an LLM (JSON), or deterministically from the graph when offline
"""
from __future__ import annotations

import json
import logging

from sqlmodel import Session

from app.agents.monitoring import analyse, load_history
from app.db.models import Asset, TroubleshootCase
from app.graph import Evidence, get_graph
from app.llm import Message
from app.multimodal import audio as audio_mod
from app.multimodal.vision import analyse_image
from app.rag.chunker import Chunk
from app.rag.pipeline import RAGService, get_rag
from app.rag.retriever import Hit

log = logging.getLogger(__name__)

SYNTH_SYSTEM = """You are a senior maintenance engineer. Combine the evidence from all modalities (sensor data, photo,
audio, error codes, technician description) with the knowledge-graph ranking and the manual passages to investigate
the problem. Do not overstate certainty; say which evidence supports or contradicts each hypothesis.
Return JSON: {"summary": str, "hypotheses": [{"failure_mode": str, "likelihood": "high|medium|low", "supporting_evidence": [str],
"contradicting_or_missing": [str], "checks_to_confirm": [str]}], "recommended_actions": [str], "safety": str,
"parts": [str], "confidence": "high|medium|low", "citations": [int]}
Use only facts from the provided material. Start any physical work with isolation / LOTO."""


def investigate(session: Session, *, asset_id: str | None, description: str = "", error_text: str = "",
                image: tuple[bytes, str, str] | None = None, audio: tuple[bytes, str] | None = None,
                rag: RAGService | None = None) -> dict:
    rag = rag or get_rag()
    g = get_graph()
    asset = session.get(Asset, asset_id) if asset_id else None
    asset_type = asset.asset_type if asset else None
    evidence: list[Evidence] = []
    modalities: dict = {}
    trace: list[str] = []

    # ---- text + error message
    text = " ".join(x for x in (description, error_text) if x).strip()
    if text:
        linked = g.link_entities(text, asset_type)
        if not asset_type and linked.codes:
            asset_type = linked.codes[0]["asset_type"]
        evidence += linked.symptoms
        modalities["text"] = {"codes": linked.codes, "symptoms": [e.__dict__ for e in linked.symptoms],
                              "components_mentioned": [g.g.get(c).name for c in linked.components]}
        trace.append(f"text: {len(linked.symptoms)} symptom mentions, {len(linked.codes)} error codes")

    allowed = sorted(g.symptoms_for_type(asset_type)) if asset_type else sorted(n.props["key"] for n in g.g.by_label("Symptom"))

    # ---- image
    if image:
        data, mime, name = image
        img = analyse_image(data, mime, note=description, equipment=asset_type or "", allowed_symptoms=allowed)
        img_ev = [Evidence(k, c, "image", d) for k, c, d in img["symptoms"]]
        if img.get("visible_text"):
            linked = g.link_entities(img["visible_text"], asset_type)
            if not asset_type and linked.codes:
                asset_type = linked.codes[0]["asset_type"]
            img_ev += [Evidence(e.symptom, e.confidence, "image", f"text in image: {e.detail}") for e in linked.symptoms]
            img["codes"] = linked.codes
        evidence += img_ev
        img["filename"] = name
        img["symptoms"] = [e.__dict__ for e in img_ev]
        modalities["image"] = img
        trace.append(f"image: {', '.join(img['engines'])} -> {len(img_ev)} findings")

    # ---- audio
    if audio:
        data, name = audio
        a: dict = {"filename": name}
        try:
            x, sr = audio_mod.load_audio(data, name)
            rpm = None
            if asset is not None:
                hist = load_history(session, asset.id)
                rpm = float(hist[-1, 4]) if len(hist) and hist[-1, 4] > 0 else None
            from app.ml import bearing_classifier as bc
            from app.ml.bearings import bearing_for_asset

            bearing = bearing_for_asset(asset_type) if asset_type else None
            feats = audio_mod.analyse(x, sr, rpm, bearing=bearing)
            a["acoustic"] = feats
            aud_ev = [Evidence(k, c, "audio", d) for k, c, d in audio_mod.symptoms_from_features(feats)]
            clf = bc.classify(x, sr, rpm, bearing, session) if rpm else None
            if clf:
                a["bearing_classifier"] = clf
                if clf["fault"]:
                    # phone microphones are not accelerometers: classifier evidence is down-weighted here
                    have = {e.symptom for e in aud_ev}
                    aud_ev += [Evidence(sym, round(0.7 * clf["p_fault"], 2), "audio",
                                        f"Bearing classifier ({clf['model']}): {bc.LABELS[clf['label']]}, P(fault) {clf['p_fault']:.0%}")
                               for sym in bc.SYMPTOMS[clf["label"]] if sym not in have]
        except ValueError as e:
            a["error"] = str(e)
            aud_ev = []
        transcript, engine = audio_mod.transcribe(data, name)
        a["transcription_engine"] = engine
        if transcript:
            a["transcript"] = transcript
            linked = g.link_entities(transcript, asset_type)
            aud_ev += [Evidence(e.symptom, e.confidence, "voice", e.detail) for e in linked.symptoms]
        evidence += aud_ev
        a["symptoms"] = [e.__dict__ for e in aud_ev]
        modalities["audio"] = a
        trace.append(f"audio: {len(aud_ev)} findings" + (" + transcript" if transcript else ""))

    if not asset_type:
        raise ValueError("Select the machine (or include an alarm code that identifies the equipment type)")

    # ---- live sensors
    if asset is not None:
        findings = analyse(session, asset)[0]
        sens = g.symptoms_from_findings(asset.asset_type, findings)
        evidence += sens
        modalities["sensors"] = {"findings": [f.message for f in findings if f.severity != "info"], "symptoms": [e.__dict__ for e in sens]}
        trace.append(f"sensors: {len(sens)} symptoms from live data")

    # ---- graph reasoning
    ranked = g.rank_failure_modes(asset_type, evidence, asset_id=asset.id if asset else None, top=5)
    trace.append("graph: " + "; ".join(f"{r['name']} {r['likelihood']:.0%}" for r in ranked[:3]))

    # ---- retrieval
    query = " ".join([description, error_text] + [r["name"] for r in ranked[:2]] + [modalities.get("audio", {}).get("transcript", "")]).strip()
    hits = rag.retrieve(query or asset_type.replace("_", " "), asset_type=asset_type, k=5) if query or ranked else []
    have = {h.chunk.id for h in hits}
    for src, section in g.doc_refs(ranked, top=2):
        c = next((c for c in rag.store.chunks if c.source == src and section.lower() in c.section.lower() and c.id not in have), None)
        if c:
            hits.append(Hit(c, 0.5, 0, 0))
            have.add(c.id)
    codes = (modalities.get("text", {}).get("codes") or []) + (modalities.get("image", {}).get("codes") or [])
    block = g.context_block(ranked, asset.id if asset else asset_type, codes)
    if block:
        hits.append(Hit(Chunk("graph", block, "knowledge-graph", "GraphRAG reasoning", {"title": "Maintenance knowledge graph", "doc_type": "graph"}), 1, 1, 1))
    citations = [{"n": i, "source": h.chunk.source, "section": h.chunk.section, "title": h.chunk.metadata.get("title", ""),
                  "doc_type": h.chunk.metadata.get("doc_type", ""), "snippet": h.chunk.text[:300]} for i, h in enumerate(hits, 1)]
    trace.append(f"retrieval: {len(hits)} passages")

    # ---- synthesis
    ev_lines = [f"- [{e.source}] {e.symptom.replace('_', ' ')} (confidence {e.confidence:.2f}): {e.detail}" for e in evidence]
    report = None
    if rag.llm.is_generative:
        user = (f"Machine: {asset.id + ' ' + asset.name if asset else asset_type}\nTechnician description: {description or '-'}\n"
                f"Error message: {error_text or '-'}\nEvidence:\n" + "\n".join(ev_lines) +
                f"\n\n<context>\n{RAGService._format_context(hits)}\n</context>")
        try:
            report = rag.llm.chat_json([Message("system", SYNTH_SYSTEM), Message("user", user)])
            if report:
                report["engine"] = f"LLM ({rag.llm.primary.name})"
        except Exception as e:  # network etc.
            trace.append(f"LLM synthesis failed: {e}")
    if not report:
        report = _deterministic_report(ranked, evidence, codes)
    trace.append(f"synthesis: {report['engine']}")

    out = {"asset_id": asset.id if asset else None, "asset_type": asset_type, "modalities": modalities,
           "evidence": [e.__dict__ for e in evidence], "ranked_failure_modes": ranked, "report": report,
           "citations": citations, "trace": trace}
    case = TroubleshootCase(asset_id=asset.id if asset else "", description=(description + " " + error_text).strip()[:500],
                            report=json.dumps(out, default=str))
    session.add(case)
    session.commit()
    session.refresh(case)
    out["case_id"] = case.id
    return out


def _deterministic_report(ranked: list[dict], evidence: list[Evidence], codes: list[dict]) -> dict:
    if not ranked:
        return {"engine": "knowledge graph (offline)", "summary": "The evidence does not match any known failure mode for this equipment. Escalate to the maintenance engineer.",
                "hypotheses": [], "recommended_actions": [], "safety": "Apply LOTO (SOP-SAF-001) before any inspection.",
                "parts": [], "confidence": "low", "citations": []}
    level = lambda p: "high" if p >= 0.45 else "medium" if p >= 0.2 else "low"  # noqa: E731
    hyps = []
    for r in ranked[:3]:
        hyps.append({"failure_mode": f"{r['name']} ({r['component']})", "likelihood": level(r["likelihood"]),
                     "supporting_evidence": [f"{m['name']} via {', '.join(m['sources'])}" for m in r["matched"]] +
                                            ([f"same failure mode on this machine: {', '.join(r['history'])}"] if r["history"] else []),
                     "contradicting_or_missing": [f"not yet observed: {m['name']}" for m in r["missing"]],
                     "checks_to_confirm": [f"Check for {m['name'].lower()}" for m in r["missing"][:2]]})
    top = ranked[0]
    proc = top.get("procedure") or {}
    sources = {e.source for e in evidence}
    actions = ([f"{c['code']}: {c['text']}" for c in codes] +
               [f"Most likely: {top['name']} - {proc.get('name', 'inspect per OEM manual')}"] +
               [f"Follow {s}" for s in proc.get("sops", []) if s != "SOP-SAF-001"])
    return {
        "engine": "knowledge graph (offline)",
        "summary": f"{len(sources)} evidence source(s) ({', '.join(sorted(sources))}) point most strongly to {top['name'].lower()} "
                   f"on the {top['component']} (relative likelihood {top['likelihood']:.0%}).",
        "hypotheses": hyps, "recommended_actions": actions,
        "safety": "Isolate and apply LOTO per SOP-SAF-001; verify zero energy; allow hot parts to cool below 50 °C.",
        "parts": [p["part_no"] + ("" if p["stock"] else f" (order - {p['lead_time_days']} d lead time)") for p in proc.get("parts", [])],
        "confidence": "high" if len(sources) >= 3 and top["likelihood"] >= 0.4 else "medium" if top["likelihood"] >= 0.3 else "low",
        "citations": [],
    }
