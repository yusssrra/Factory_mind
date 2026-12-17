"""Provider-agnostic LLM interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass
class LLMResponse:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None


class LLMError(RuntimeError):
    pass


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self, model: str, temperature: float = 0.2, max_tokens: int = 900, timeout: float = 60):
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout

    @abstractmethod
    def chat(self, messages: list[Message], *, json_mode: bool = False) -> LLMResponse:
        """Return a single completion for the conversation."""

    def stream(self, messages: list[Message]):
        """Yield text deltas. Default: one chunk with the full completion."""
        yield self.chat(messages).text

    def vision(self, prompt: str, image: bytes, mime: str) -> LLMResponse:
        """Describe an image. Providers with multimodal models override this."""
        raise LLMError(f"{self.name}: no vision support")

    def health(self) -> bool:
        return True
