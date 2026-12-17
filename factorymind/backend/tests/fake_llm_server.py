"""A fake upstream that speaks the OpenAI / Groq, Anthropic, Gemini and Ollama wire formats (as documented by
each vendor). Used through providers._stream_transport, so the real provider code - URLs, headers, payloads,
SSE/NDJSON parsing - runs unchanged. `reply(prompt_text, json_wanted)` decides the content."""
from __future__ import annotations

import json

import httpx


def default_reply(text: str, json_wanted: bool) -> str:
    t = text.lower()
    if "translate the maintenance technician" in t:
        return "How much grease is needed for the 6309 bearing?"
    if "standalone question" in t or "rephrase" in t or "follow-up" in t:
        return "How much grease for the NDE 6311 bearing of the pump?"
    if json_wanted and "work order" in t:
        return json.dumps({"title": "LLM: replace DE bearing on pump", "probable_cause": "Outer-race spalling",
                           "steps": ["Isolate and lock out (LOTO)", "Replace 6309 C3 bearing", "Regrease 15 g"],
                           "safety_notes": "LOTO per SOP-SAF-001", "spare_parts": ["AF-BRG-150"], "priority": "high",
                           "estimated_hours": 5, "citations": [1]})
    if json_wanted and ("senior maintenance engineer" in t or "hypotheses" in t):
        return json.dumps({"summary": "LLM synthesis: bearing wear most likely.", "hypotheses": [
            {"failure_mode": "Rolling bearing wear", "likelihood": "high", "supporting_evidence": ["vibration"],
             "contradicting_or_missing": [], "checks_to_confirm": ["envelope spectrum"]}],
            "recommended_actions": ["Isolate (LOTO) then inspect DE bearing"], "safety": "LOTO", "parts": ["AF-BRG-150"],
            "confidence": "medium", "citations": [1]})
    if json_wanted and ("image" in t or "photo" in t):
        return json.dumps({"observations": ["Oil film on pump casing below seal"], "visible_text": "",
                           "symptoms": ["leakage"], "confidence": 0.7})
    if json_wanted:
        return json.dumps({"ok": True})
    return "Use 15 g of lithium-complex grease for the 6309 DE bearing [1]."


class FakeUpstream:
    def __init__(self, reply=default_reply, fail_with: int | None = None):
        self.reply, self.fail_with = reply, fail_with
        self.requests: list[httpx.Request] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req)
        if self.fail_with:
            return httpx.Response(self.fail_with, json={"error": "boom"})
        host, path = req.url.host, req.url.path
        body = json.loads(req.content or b"{}") if req.headers.get("content-type", "").startswith("application/json") else {}
        if path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": "pump is making a grinding noise"})
        if path.endswith("/embeddings"):
            return httpx.Response(200, json={"data": [{"embedding": [0.1] * 8} for _ in body["input"]]})
        if path.endswith("/api/embed"):
            return httpx.Response(200, json={"embeddings": [[0.1] * 8 for _ in body["input"]]})
        if path.endswith("/chat/completions"):  # OpenAI / Groq
            assert req.headers["authorization"].startswith("Bearer ")
            text = json.dumps(body["messages"])
            out = self.reply(text, body.get("response_format", {}).get("type") == "json_object")
            if body.get("stream"):
                chunks = [out[i:i + 12] for i in range(0, len(out), 12)]
                sse = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': c}}]})}\n\n" for c in chunks) + "data: [DONE]\n\n"
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": out}}],
                                             "usage": {"prompt_tokens": 10, "completion_tokens": 5}})
        if host == "api.anthropic.com" and path == "/v1/messages":
            assert req.headers["x-api-key"] and req.headers["anthropic-version"]
            text = body.get("system", "") + json.dumps(body["messages"])
            out = self.reply(text, "json" in body.get("system", "").lower() or "json object" in text.lower())
            if body.get("stream"):
                ev = [("message_start", {"type": "message_start"})] + \
                     [("content_block_delta", {"type": "content_block_delta", "delta": {"type": "text_delta", "text": out[i:i + 12]}})
                      for i in range(0, len(out), 12)] + [("message_stop", {"type": "message_stop"})]
                sse = "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in ev)
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={"content": [{"type": "text", "text": out}],
                                             "usage": {"input_tokens": 10, "output_tokens": 5}})
        if host == "generativelanguage.googleapis.com":
            assert req.url.params.get("key")
            text = json.dumps(body.get("systemInstruction", {})) + json.dumps(body["contents"])
            out = self.reply(text, body.get("generationConfig", {}).get("responseMimeType") == "application/json")
            cand = lambda s: {"candidates": [{"content": {"parts": [{"text": s}]}}]}  # noqa: E731
            if path.endswith(":streamGenerateContent"):
                sse = "".join(f"data: {json.dumps(cand(out[i:i + 12]))}\n\n" for i in range(0, len(out), 12))
                return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
            return httpx.Response(200, json={**cand(out), "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})
        if path == "/api/chat":  # Ollama
            text = json.dumps(body["messages"])
            out = self.reply(text, body.get("format") == "json")
            if body.get("stream", True):
                lines = [json.dumps({"message": {"content": out[i:i + 12]}, "done": False}) for i in range(0, len(out), 12)]
                lines.append(json.dumps({"message": {"content": ""}, "done": True}))
                return httpx.Response(200, text="\n".join(lines) + "\n")
            return httpx.Response(200, json={"message": {"role": "assistant", "content": out}, "done": True,
                                             "prompt_eval_count": 10, "eval_count": 5})
        return httpx.Response(404, json={"error": f"unexpected {req.method} {req.url}"})
