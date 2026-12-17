"""Embedding backends.

* hashing               - default. Feature-hashed unigrams+bigrams+char-trigrams, TF-IDF-like weighting.
                          Zero downloads, deterministic, works fully offline on any laptop.
* sentence-transformers - semantic embeddings (default model BAAI/bge-small-en-v1.5, ~130 MB).
* ollama                - e.g. nomic-embed-text served locally.
* openai                - text-embedding-3-small.
"""
from __future__ import annotations

import hashlib
import re
from abc import ABC, abstractmethod
from functools import lru_cache

import numpy as np

from app.config import settings

_TOKEN = re.compile(r"[a-z0-9]+")

# Domain synonyms help the lexical embedder bridge shop-floor slang and manual terminology.
SYNONYMS = {
    "hot": "overheating temperature",
    "heating": "overheating temperature",
    "shaking": "vibration",
    "vibrating": "vibration",
    "noisy": "noise",
    "leaking": "leak",
    "tripping": "trip overload",
    "trips": "trip overload",
    "loto": "lockout tagout",
    "isolate": "isolation lockout tagout",
    "isolating": "isolation lockout tagout",
    "bearing": "bearings",
    "seal": "mechanical seal",
}


STOPWORDS = set(
    ["a", "an", "the", "is", "are", "was", "were", "be", "been", "to", "of", "and", "or", "in", "on", "at", "for", "with", "by", "from", "as", "it", "its", "this", "that", "these", "those", "what", "how", "why", "when", "which", "who", "whom", "do", "does", "did", "can", "could", "should", "would", "will", "shall", "may", "might", "i", "we", "you", "he", "she", "they", "my", "our", "your", "me", "us", "them", "not", "no", "if", "then", "than", "so", "there", "here", "into", "out", "up", "down", "about", "over", "all", "any", "some", "please", "tell", "give", "show", "explain"]
)


def normalise(text: str) -> list[str]:
    toks = _TOKEN.findall(text.lower())
    out: list[str] = []
    for t in toks:
        if t in STOPWORDS:
            continue
        out.append(t)
        if t in SYNONYMS:
            out.extend(SYNONYMS[t].split())
    return out


class Embedder(ABC):
    name: str
    dim: int

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed([text])[0]

    @property
    def signature(self) -> str:
        return f"{self.name}:{self.dim}"


class HashingEmbedder(Embedder):
    name = "hashing"

    def __init__(self, dim: int = 2048):
        self.dim = dim

    def _h(self, feat: str) -> tuple[int, float]:
        h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
        return h % self.dim, (1.0 if (h >> 63) & 1 else -1.0)

    def embed(self, texts: list[str]) -> np.ndarray:
        mat = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            toks = normalise(text)
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
            for tok in toks:
                if len(tok) > 4:
                    feats += [f"#{tok[i:i+3]}" for i in range(len(tok) - 2)]
            counts: dict[str, int] = {}
            for f in feats:
                counts[f] = counts.get(f, 0) + 1
            for f, c in counts.items():
                idx, sign = self._h(f)
                weight = 0.5 if f.startswith("#") else 1.0
                mat[row, idx] += sign * weight * (1 + np.log(c))
        norms = np.linalg.norm(mat, axis=1, keepdims=True)
        norms[norms == 0] = 1
        return mat / norms


class SentenceTransformerEmbedder(Embedder):
    name = "sentence-transformers"

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5"):
        from sentence_transformers import SentenceTransformer  # optional dependency

        self.model_name = model
        self.model = SentenceTransformer(model)
        self.dim = self.model.get_sentence_embedding_dimension()

    @property
    def signature(self) -> str:
        return f"st:{self.model_name}:{self.dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True, batch_size=32), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        # BGE models recommend an instruction prefix for queries
        prefix = "Represent this sentence for searching relevant passages: " if "bge" in self.model_name else ""
        return self.embed([prefix + text])[0]


class OllamaEmbedder(Embedder):
    name = "ollama"

    def __init__(self, model: str = "nomic-embed-text"):
        self.model_name = model
        self.dim = len(self._call(["probe"])[0])

    @property
    def signature(self) -> str:
        return f"ollama:{self.model_name}:{self.dim}"

    def _call(self, texts: list[str]) -> list[list[float]]:
        r = _post(
            f"{settings.ollama_base_url}/api/embed", json={"model": self.model_name, "input": texts}, timeout=120
        )
        r.raise_for_status()
        return r.json()["embeddings"]

    def embed(self, texts: list[str]) -> np.ndarray:
        arr = np.asarray(self._call(texts), dtype=np.float32)
        return arr / np.clip(np.linalg.norm(arr, axis=1, keepdims=True), 1e-9, None)


class OpenAIEmbedder(Embedder):
    name = "openai"

    def __init__(self, model: str = "text-embedding-3-small"):
        self.model_name = model
        self.dim = 1536 if "small" in model else 3072

    @property
    def signature(self) -> str:
        return f"openai:{self.model_name}:{self.dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), 256):
            r = _post(
                f"{settings.openai_base_url}/embeddings",
                headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                json={"model": self.model_name, "input": texts[i : i + 256]},
                timeout=120,
            )
            r.raise_for_status()
            out += [d["embedding"] for d in r.json()["data"]]
        return np.asarray(out, dtype=np.float32)


def _post(url, **kw):
    from app.llm.providers import _post as post  # one HTTP hook for all providers (tests use it)

    return post(url, **kw)


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    p, m = settings.embedding_provider, settings.embedding_model
    if p == "sentence-transformers":
        return SentenceTransformerEmbedder(m or "BAAI/bge-small-en-v1.5")
    if p == "ollama":
        return OllamaEmbedder(m or "nomic-embed-text")
    if p == "openai":
        return OpenAIEmbedder(m or "text-embedding-3-small")
    return HashingEmbedder()
