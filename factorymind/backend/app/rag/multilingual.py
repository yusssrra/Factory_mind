"""Indian-language support for retrieval.

detect_language()  - script-based detection (Devanagari -> hi/mr, Malayalam, Tamil, Telugu, Kannada, Bengali, Gujarati)
                     plus romanised Hindi/Malayalam/Tamil ("pump bahut hil raha hai") via marker words.
to_english_query() - translate the question into English maintenance terms for retrieval:
                     1. generative LLM translation when configured (best quality, any phrasing), else
                     2. offline lexicon (data/lexicon/maintenance_terms.json): native words + transliterated loanwords
                        -> English canonical terms; English tokens, numbers, part numbers and alarm codes are kept.
With EMBEDDING_PROVIDER=sentence-transformers and a multilingual model (e.g. BAAI/bge-m3 or
intfloat/multilingual-e5-small) the original question is ALSO embedded directly, so retrieval works cross-lingually
even for words not in the lexicon.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache

from app.config import settings

SCRIPTS = [("hi", 0x0900, 0x097F), ("bn", 0x0980, 0x09FF), ("gu", 0x0A80, 0x0AFF), ("ta", 0x0B80, 0x0BFF),
           ("te", 0x0C00, 0x0C7F), ("kn", 0x0C80, 0x0CFF), ("ml", 0x0D00, 0x0D7F)]
MARATHI_MARKERS = ("आहे", "नाही", "होत", "झाले", "किती", "कसे", "करा")
LATIN_MARKERS = {"hi": {"hai", "nahi", "kya", "kaise", "kyun", "kitna", "bahut", "raha", "rahi", "garam", "awaaz", "hil", "ho", "gaya", "mein", "aur", "ka", "ki", "ke"},
                 "ml": {"aanu", "anu", "illa", "engane", "ethra", "choodu", "kulukkam", "undu", "aayi"},
                 "ta": {"irukku", "illai", "eppadi", "evvalavu", "soodu", "athirvu", "aagudhu", "sattham"}}


@lru_cache(maxsize=1)
def lexicon() -> dict:
    p = settings.data_dir / "lexicon" / "maintenance_terms.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"terms": {}, "offline_note": {}}


def detect_language(text: str) -> str:
    counts = {lang: 0 for lang, _, _ in SCRIPTS}
    for ch in text:
        o = ord(ch)
        for lang, lo, hi in SCRIPTS:
            if lo <= o <= hi:
                counts[lang] += 1
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    if n >= 2:
        if lang == "hi" and any(m in text for m in MARATHI_MARKERS):
            return "mr"
        return lang
    words = set(re.findall(r"[a-z]+", text.lower()))
    scores = {k: len(words & v) for k, v in LATIN_MARKERS.items()}
    best = max(scores.items(), key=lambda kv: kv[1])
    return f"{best[0]}-Latn" if best[1] >= 2 else "en"


SCRIPT_GROUP = {"hi": ("hi", "mr"), "mr": ("hi", "mr"), "ml": ("ml",), "ta": ("ta",), "te": ("te",), "kn": ("kn",), "bn": ("bn",), "gu": ("gu",)}


def lexicon_translate(text: str, lang: str) -> str:
    terms = lexicon()["terms"]
    low = text.lower()
    found: list[tuple[int, str]] = []
    keys = SCRIPT_GROUP.get(lang.split("-")[0], ()) if not lang.endswith("Latn") else ()
    for english, by_lang in terms.items():
        words = [w for k in keys for w in by_lang.get(k, [])] + (by_lang.get("latn", []) if lang.endswith("Latn") or lang == "en" else [])
        for w in sorted(words, key=len, reverse=True):
            pos = low.find(w.lower()) if not w.isascii() else (m.start() if (m := re.search(rf"(?<![a-z]){re.escape(w.lower())}(?![a-z])", low)) else -1)
            if pos >= 0:
                found.append((pos, english))
                break
    # keep English words, numbers, part numbers and alarm codes typed in the question
    keep = re.findall(r"\b[A-Za-z]{1,4}-\d{2,4}[A-Za-z]?\b|\b[A-Z]{2,}-[A-Z0-9]{2,}(?:-[A-Z0-9]+)*\b|\b\d{3,5}\b|[A-Za-z]{3,}", text)
    latin_markers = set().union(*LATIN_MARKERS.values())
    keep = [k for k in keep if k.lower() not in latin_markers]
    ordered = [e for _, e in sorted(found)]
    words = [w for phrase in ordered for w in phrase.split()] + keep
    return " ".join(dict.fromkeys(words))


def to_english_query(text: str, lang: str, llm=None) -> tuple[str, str]:
    """Returns (english query, method)."""
    if lang == "en":
        return text, "none"
    if llm is not None and llm.is_generative:
        from app.llm import Message

        try:
            r = llm.chat([Message("system", "Translate the maintenance technician's question into concise English using standard "
                                            "maintenance terminology. Keep equipment tags, part numbers and alarm codes unchanged. "
                                            "Return only the translation."),
                          Message("user", text)])
            out = r.text.strip().strip('"')
            if 3 < len(out) < 500:
                return out, f"llm ({r.provider})"
        except Exception:
            pass
    q = lexicon_translate(text, lang)
    return (q or text), "lexicon"


def offline_note(lang: str) -> str:
    return lexicon().get("offline_note", {}).get(lang.split("-")[0], "")
