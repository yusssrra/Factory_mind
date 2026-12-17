"""Builds the configured LLM and transparently falls back (e.g. cloud -> local -> extractive)."""
from __future__ import annotations

import json
import logging
import re
from functools import lru_cache

from app.config import settings
from app.llm.base import LLMError, LLMProvider, LLMResponse, Message
from app.llm.providers import (
    AnthropicProvider,
    ExtractiveProvider,
    GeminiProvider,
    OllamaProvider,
    OpenAICompatibleProvider,
)

log = logging.getLogger(__name__)

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "groq": "llama-3.1-8b-instant",
    "anthropic": "claude-haiku-4-5",
    "gemini": "gemini-2.0-flash",
    "ollama": "llama3.1:8b",
    "extractive": "none",
}


def build_provider(name: str, model: str | None = None) -> LLMProvider:
    name = name.lower()
    model = model or DEFAULT_MODELS.get(name, "")
    common = dict(temperature=settings.llm_temperature, max_tokens=settings.llm_max_tokens, timeout=settings.llm_timeout)
    if name == "openai":
        return OpenAICompatibleProvider(model, settings.openai_api_key, settings.openai_base_url, name="openai", **common)
    if name == "groq":
        return OpenAICompatibleProvider(model, settings.groq_api_key, "https://api.groq.com/openai/v1", name="groq", **common)
    if name == "anthropic":
        return AnthropicProvider(model, settings.anthropic_api_key, **common)
    if name == "gemini":
        return GeminiProvider(model, settings.gemini_api_key, **common)
    if name == "ollama":
        return OllamaProvider(model, settings.ollama_base_url, **common)
    if name == "extractive":
        return ExtractiveProvider(model, **common)
    raise ValueError(f"Unknown LLM provider '{name}'")


class LLMRouter:
    def __init__(self, primary: LLMProvider, fallback: LLMProvider | None):
        self.primary = primary
        self.fallback = fallback

    @property
    def is_generative(self) -> bool:
        return self.primary.name != "extractive"

    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        import time

        from app.observability import LLM_CALLS, LLM_LATENCY

        t = time.perf_counter()
        try:
            r = self.primary.chat(messages, json_mode=json_mode)
            LLM_CALLS.labels(self.primary.name, "json" if json_mode else "chat", "ok").inc()
            LLM_LATENCY.labels(self.primary.name, "chat").observe(time.perf_counter() - t)
            return r
        except LLMError as e:
            LLM_CALLS.labels(self.primary.name, "json" if json_mode else "chat", "error").inc()
            if not self.fallback or self.fallback.name == self.primary.name:
                raise
            log.warning("Primary LLM failed (%s); falling back to %s", e, self.fallback.name)
            return self.fallback.chat(messages, json_mode=json_mode)

    def stream(self, messages: list[Message]):
        """Yields (delta, provider, model). Falls back only if the primary fails before producing any text."""
        from app.observability import LLM_CALLS

        started = False
        try:
            for delta in self.primary.stream(messages):
                started = True
                yield delta, self.primary.name, self.primary.model
            LLM_CALLS.labels(self.primary.name, "stream", "ok").inc()
        except LLMError as e:
            LLM_CALLS.labels(self.primary.name, "stream", "error").inc()
            if started or not self.fallback or self.fallback.name == self.primary.name:
                yield f"\n\n[stream interrupted: {e}]", self.primary.name, self.primary.model
                return
            log.warning("Primary LLM stream failed (%s); falling back to %s", e, self.fallback.name)
            for delta in self.fallback.stream(messages):
                yield delta, self.fallback.name, self.fallback.model

    def chat_json(self, messages: list[Message]) -> dict | None:
        """Ask for JSON; tolerate models that wrap it in prose or code fences. None if unusable."""
        resp = self.chat(messages, json_mode=True)
        return parse_json_loose(resp.text)


def parse_json_loose(text: str) -> dict | None:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    candidate = fenced.group(1) if fenced else text
    if not candidate.startswith("{"):
        brace = re.search(r"\{.*\}", candidate, re.S)
        candidate = brace.group(0) if brace else candidate
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or data.get("_extractive"):
        return None
    return data


@lru_cache(maxsize=1)
def get_llm() -> LLMRouter:
    primary = build_provider(settings.llm_provider, settings.llm_model or None)
    fallback = build_provider(settings.llm_fallback) if settings.llm_fallback else None
    return LLMRouter(primary, fallback)
