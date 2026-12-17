"""Concrete LLM providers. All use plain HTTP (httpx) so there are no vendor SDK dependencies.

Supported:
  * OpenAICompatibleProvider  -> OpenAI, Groq, vLLM, LM Studio, Together, any /v1/chat/completions server
  * AnthropicProvider         -> Claude models via the Messages API
  * GeminiProvider            -> Google Gemini via generateContent
  * OllamaProvider            -> local open-weight models (llama3.1, mistral, qwen2.5, phi3 ...)
  * ExtractiveProvider        -> fully offline fallback; no model, picks the best sentences from retrieved context
"""
from __future__ import annotations

import base64
import json
import re

import httpx

from app.config import settings
from app.llm.base import LLMError, LLMProvider, LLMResponse, Message

_stream_transport: httpx.BaseTransport | None = None  # test hook: every provider call goes through this transport


def _http() -> httpx.Client:
    return httpx.Client(transport=_stream_transport) if _stream_transport else httpx.Client()


def _post(url: str, **kw) -> httpx.Response:
    with _http() as c:
        return c.post(url, **kw)


def _sse_lines(resp: httpx.Response):
    for line in resp.iter_lines():
        if line.startswith("data:"):
            yield line[5:].strip()


class OpenAICompatibleProvider(LLMProvider):
    name = "openai"

    def __init__(self, model: str, api_key: str, base_url: str, name: str = "openai", **kw):
        super().__init__(model, **kw)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.name = name

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        if not self.api_key:
            raise LLMError(f"{self.name}: API key missing")
        payload: dict = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            r = _post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=payload,
                timeout=self.timeout,
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"{self.name} request failed: {e}") from e
        data = r.json()
        usage = data.get("usage", {})
        return LLMResponse(
            text=data["choices"][0]["message"]["content"],
            provider=self.name,
            model=self.model,
            prompt_tokens=usage.get("prompt_tokens"),
            completion_tokens=usage.get("completion_tokens"),
        )


    def stream(self, messages: list[Message]):
        if not self.api_key:
            raise LLMError(f"{self.name}: API key missing")
        body = {"model": self.model, "messages": [{"role": m.role, "content": m.content} for m in messages],
                "temperature": self.temperature, "max_tokens": self.max_tokens, "stream": True}
        try:
            with _http() as c, c.stream("POST", f"{self.base_url}/chat/completions", json=body, timeout=self.timeout,
                                        headers={"Authorization": f"Bearer {self.api_key}"}) as r:
                r.raise_for_status()
                for data in _sse_lines(r):
                    if data == "[DONE]":
                        break
                    delta = (json.loads(data).get("choices") or [{}])[0].get("delta", {}).get("content")
                    if delta:
                        yield delta
        except httpx.HTTPError as e:
            raise LLMError(f"{self.name} stream failed: {e}") from e

    def vision(self, prompt: str, image: bytes, mime: str) -> LLMResponse:
        url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        msg = Message("user", "")
        model = settings.vision_model or self.model
        payload = {"model": model, "max_tokens": self.max_tokens, "temperature": 0.1, "response_format": {"type": "json_object"},
                   "messages": [{"role": msg.role, "content": [{"type": "text", "text": prompt},
                                                                {"type": "image_url", "image_url": {"url": url}}]}]}
        try:
            r = _post(f"{self.base_url}/chat/completions", headers={"Authorization": f"Bearer {self.api_key}"},
                           json=payload, timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"{self.name} vision failed: {e}") from e
        return LLMResponse(r.json()["choices"][0]["message"]["content"], self.name, model)


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, model: str, api_key: str, **kw):
        super().__init__(model, **kw)
        self.api_key = api_key

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        if not self.api_key:
            raise LLMError("anthropic: API key missing")
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        if json_mode:
            system += "\n\nRespond with a single valid JSON object and nothing else."
        convo = [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]
        try:
            r = _post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": self.model,
                    "system": system,
                    "messages": convo,
                    "max_tokens": self.max_tokens,
                    "temperature": self.temperature,
                },
                timeout=self.timeout,
            )
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"anthropic request failed: {e}") from e
        data = r.json()
        text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResponse(text, self.name, self.model, usage.get("input_tokens"), usage.get("output_tokens"))


    def vision(self, prompt: str, image: bytes, mime: str) -> LLMResponse:
        model = settings.vision_model or self.model
        try:
            r = _post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                json={"model": model, "max_tokens": self.max_tokens, "temperature": 0.1,
                      "messages": [{"role": "user", "content": [
                          {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(image).decode()}},
                          {"type": "text", "text": prompt + "\nRespond with a single JSON object."}]}]},
                timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"anthropic vision failed: {e}") from e
        text = "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
        return LLMResponse(text, self.name, model)


    def stream(self, messages: list[Message]):
        if not self.api_key:
            raise LLMError("anthropic: API key missing")
        yield from self._anthropic_stream(messages)

    def _anthropic_stream(self, messages: list[Message]):
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        body = {"model": self.model, "system": system, "max_tokens": self.max_tokens, "temperature": self.temperature, "stream": True,
                "messages": [{"role": m.role, "content": m.content} for m in messages if m.role != "system"]}
        try:
            with _http() as c, c.stream("POST", "https://api.anthropic.com/v1/messages", json=body, timeout=self.timeout,
                                        headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}) as r:
                r.raise_for_status()
                for data in _sse_lines(r):
                    ev = json.loads(data)
                    if ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                        yield ev["delta"]["text"]
                    elif ev.get("type") == "message_stop":
                        break
        except httpx.HTTPError as e:
            raise LLMError(f"anthropic stream failed: {e}") from e


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, model: str, api_key: str, **kw):
        super().__init__(model, **kw)
        self.api_key = api_key

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        if not self.api_key:
            raise LLMError("gemini: API key missing")
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
            if m.role != "system"
        ]
        gen_cfg: dict = {"temperature": self.temperature, "maxOutputTokens": self.max_tokens}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body: dict = {"contents": contents, "generationConfig": gen_cfg}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        try:
            r = _post(url, params={"key": self.api_key}, json=body, timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"gemini request failed: {e}") from e
        data = r.json()
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
        except (KeyError, IndexError) as e:
            raise LLMError(f"gemini: unexpected response {data}") from e
        return LLMResponse(text, self.name, self.model)


    def stream(self, messages: list[Message]):
        if not self.api_key:
            raise LLMError("gemini: API key missing")
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        body: dict = {"contents": [{"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
                                   for m in messages if m.role != "system"],
                      "generationConfig": {"temperature": self.temperature, "maxOutputTokens": self.max_tokens}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:streamGenerateContent"
        try:
            with _http() as c, c.stream("POST", url, params={"key": self.api_key, "alt": "sse"}, json=body, timeout=self.timeout) as r:
                r.raise_for_status()
                for data in _sse_lines(r):
                    for cand in json.loads(data).get("candidates", []):
                        for part in cand.get("content", {}).get("parts", []):
                            if part.get("text"):
                                yield part["text"]
        except httpx.HTTPError as e:
            raise LLMError(f"gemini stream failed: {e}") from e

    def vision(self, prompt: str, image: bytes, mime: str) -> LLMResponse:
        model = settings.vision_model or self.model
        body = {"contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode()}},
                                                        {"text": prompt}]}],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"}}
        try:
            r = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                           params={"key": self.api_key}, json=body, timeout=self.timeout)
            r.raise_for_status()
            text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
        except (httpx.HTTPError, KeyError, IndexError) as e:
            raise LLMError(f"gemini vision failed: {e}") from e
        return LLMResponse(text, self.name, model)


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, model: str, base_url: str, **kw):
        super().__init__(model, **kw)
        self.base_url = base_url.rstrip("/")

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        body: dict = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
            "options": {"temperature": self.temperature, "num_predict": self.max_tokens},
        }
        if json_mode:
            body["format"] = "json"
        try:
            r = _post(f"{self.base_url}/api/chat", json=body, timeout=self.timeout)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"ollama request failed (is `ollama serve` running?): {e}") from e
        data = r.json()
        return LLMResponse(
            data["message"]["content"], self.name, self.model, data.get("prompt_eval_count"), data.get("eval_count")
        )

    def stream(self, messages: list[Message]):
        body = {"model": self.model, "messages": [{"role": m.role, "content": m.content} for m in messages], "stream": True,
                "options": {"temperature": self.temperature, "num_predict": self.max_tokens}}
        try:
            with _http() as c, c.stream("POST", f"{self.base_url}/api/chat", json=body, timeout=self.timeout) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if ev.get("message", {}).get("content"):
                        yield ev["message"]["content"]
                    if ev.get("done"):
                        break
        except httpx.HTTPError as e:
            raise LLMError(f"ollama stream failed (is `ollama serve` running?): {e}") from e

    def vision(self, prompt: str, image: bytes, mime: str) -> LLMResponse:
        model = settings.vision_model or "llava"
        try:
            r = _post(f"{self.base_url}/api/chat", timeout=self.timeout, json={
                "model": model, "stream": False, "format": "json", "options": {"temperature": 0.1},
                "messages": [{"role": "user", "content": prompt, "images": [base64.b64encode(image).decode()]}]})
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"ollama vision failed (pull a vision model, e.g. `ollama pull llava`): {e}") from e
        return LLMResponse(r.json()["message"]["content"], self.name, model)

    def health(self) -> bool:
        try:
            return httpx.get(f"{self.base_url}/api/tags", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False


def _terms(text: str) -> set[str]:
    from app.rag.embeddings import normalise  # shares stopwords + shop-floor synonyms with retrieval

    return {w for w in normalise(text) if len(w) > 2}


class ExtractiveProvider(LLMProvider):
    """Offline fallback: no generative model. Builds an answer from the most relevant
    sentences in the <context> block of the prompt, keeping [n] citations.
    Lets the whole stack run on a laptop with no GPU, no internet and no API key."""

    name = "extractive"

    def stream(self, messages: list[Message]):
        yield from re.findall(r"\S+\s*", self.chat(messages).text)

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        if json_mode:
            # Structured generation needs a real model; callers fall back to rule-based output.
            return LLMResponse(json.dumps({"_extractive": True}), self.name, "none")

        ctx_match = re.search(r"<context>(.*?)</context>", user, re.S)
        q_match = re.search(r"<question>(.*?)</question>", user, re.S)
        question = (q_match.group(1) if q_match else user).strip()
        context = ctx_match.group(1) if ctx_match else ""
        q_terms = _terms(question)

        scored: list[tuple[float, int, str]] = []
        blocks = list(re.finditer(r"\[(\d+)\][^\n]*\n(.*?)(?=\n\n\[\d+\]|\Z)", context, re.S))
        for block in blocks:
            idx, body = int(block.group(1)), block.group(2)
            for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])|\n+", body):
                sent = re.sub(r"^\s*(?:\d+[.)]|[-*#])\s*", "", sent).strip()
                if len(sent) < 25 or re.fullmatch(r"[\w ]{1,25}:\s*\S+", sent):
                    continue
                overlap = len(q_terms & _terms(sent))
                if overlap:
                    scored.append((overlap / (1 + len(_terms(sent)) ** 0.5) + 0.08 / idx, idx, sent))

        if re.search(r"\b(steps?|procedure|how (?:to|do)|process|method)\b", question, re.I):
            # procedural question: return the numbered procedure from the best passage that has one
            for block in blocks[:3]:
                steps = re.findall(r"^\s*(\d+)[.)]\s+(.+)$", block.group(2), re.M)
                if len(steps) >= 3:
                    lines = [f"{n}. {t.strip()}" for n, t in steps[:10]]
                    text = (
                        f"Procedure from the plant documentation [{block.group(1)}] (offline extractive mode):\n"
                        + "\n".join(lines)
                    )
                    return LLMResponse(text, self.name, "none")

        if not scored and blocks:
            # nothing matched word-for-word: return the opening of the best-ranked passage
            first = [l.strip(" -*#") for l in blocks[0].group(2).splitlines() if len(l.strip()) > 20][:5]
            scored = [(1.0, int(blocks[0].group(1)), l) for l in first]

        graph_lead = ""
        for block in blocks:
            if "Knowledge-graph reasoning" in block.group(2):
                gl = [l.strip() for l in block.group(2).splitlines()]
                top = next((l for l in gl if l.startswith("- ") and "likelihood" in l), None)
                fix = next((l for l in gl if l.startswith("Fix:")), None)
                code = next((l for l in gl if l.startswith("- Error code")), None)
                lead = [x.lstrip("- ") for x in (code, top, fix) if x]
                if lead:
                    graph_lead = "**Knowledge-graph diagnosis:** " + " | ".join(lead) + f" [{block.group(1)}]\n\n"
                scored = [x for x in scored if x[1] != int(block.group(1))]
                break

        if not scored:
            text = (
                "I could not find this in the plant knowledge base. Please check the OEM manual "
                "or escalate to the maintenance engineer."
            )
        else:
            if scored[0][0] != 1.0:
                scored.sort(key=lambda s: s[0], reverse=True)
            seen: set[str] = set()
            lines = []
            for _, idx, sent in scored:
                if sent in seen:
                    continue
                seen.add(sent)
                lines.append(f"- {sent} [{idx}]")
                if len(lines) == 6:
                    break
            text = "Here is what the plant documentation says (offline extractive mode):\n" + "\n".join(lines)
        return LLMResponse(graph_lead + text, self.name, "none")
