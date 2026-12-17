"""Image evidence.

1. Offline, always on: OCR (Tesseract, if installed) for HMI screens, nameplates, alarm codes and temperatures
   overlaid on thermal images; thermal-image hotspot analysis; rust/corrosion colour analysis.
2. Vision LLM, when configured (GPT-4o-mini, Claude, Gemini, or a local Ollama vision model such as llava /
   qwen2.5vl): free-form visual inspection returned as structured JSON (observations, visible text, symptoms).
"""
from __future__ import annotations

import io
import logging
import re

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.llm import get_llm
from app.llm.base import LLMError
from app.llm.router import parse_json_loose

log = logging.getLogger(__name__)

TEMP_RE = re.compile(r"(\d{2,3}(?:[.,]\d)?)\s*°?\s*C\b")
VISION_PROMPT = """You are a reliability engineer inspecting a photo taken by a technician in an Indian factory.
Equipment: {equipment}. Technician's note: {note}
Return JSON: {{"observations": [short factual findings visible in the image],
 "visible_text": "any text, alarm codes, readings or part numbers you can read",
 "symptoms": [zero or more of: {allowed}],
 "confidence": 0-1}}
Only report what is actually visible. Do not guess hidden causes."""


def _region(cx: float, cy: float) -> str:
    h = "left" if cx < 0.33 else "right" if cx > 0.66 else "centre"
    v = "top" if cy < 0.33 else "bottom" if cy > 0.66 else "middle"
    return f"{v}-{h}"


def ocr(img: Image.Image) -> str | None:
    try:
        import pytesseract

        g = ImageOps.grayscale(img)
        g = g.resize((g.width * 2, g.height * 2))
        text = pytesseract.image_to_string(g)
        if len(text.strip()) < 12 or np.mean(np.asarray(g)) < 110:  # light text on dark screens: try inverted
            inv = pytesseract.image_to_string(ImageOps.invert(g))
            if len(inv.strip()) > len(text.strip()):
                text = inv
        return " ".join(text.split()) or None
    except Exception as e:  # tesseract binary missing etc.
        log.info("OCR unavailable: %s", e)
        return None


def heuristics(img: Image.Image) -> dict:
    small = img.copy()
    small.thumbnail((320, 320))
    hsv = np.asarray(small.convert("HSV")).astype(float) / 255
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    out: dict = {"symptoms": [], "notes": []}

    warm_or_purple = ((h < 0.17) | (h > 0.72)) & (s > 0.35)
    greenish = (h > 0.2) & (h < 0.5) & (s > 0.3)
    thermal = warm_or_purple.mean() > 0.55 and greenish.mean() < 0.05
    out["looks_thermal"] = bool(thermal)
    if thermal:
        # ironbow/rainbow palettes: brighter = hotter. Blur first so thin overlay text (max-temp labels) is ignored.
        y = np.asarray(ImageOps.grayscale(small).filter(ImageFilter.GaussianBlur(6))).astype(float) / 255
        thr = np.quantile(y, 0.98)
        ys, xs = np.nonzero(y >= thr)
        contrast = float(y[y >= thr].mean() - np.median(y))
        where = _region(xs.mean() / y.shape[1], ys.mean() / y.shape[0])
        out["hotspot"] = {"region": where, "contrast": round(contrast, 2)}
        if contrast > 0.35:
            out["symptoms"].append(("overheating", 0.55, f"Thermal image: concentrated hotspot at {where} (contrast {contrast:.2f})"))
            out["symptoms"].append(("high_bearing_temp", 0.45, f"Hotspot at {where} - check whether it is at a bearing housing"))
    else:
        rust = ((h > 0.02) & (h < 0.11) & (s > 0.45) & (v > 0.2) & (v < 0.8)).mean()
        out["rust_fraction"] = round(float(rust), 3)
        if rust > 0.08:
            out["symptoms"].append(("visible_corrosion", 0.5, f"Rust-coloured area covers {rust:.0%} of the image"))
    return out


def analyse_image(data: bytes, mime: str, note: str = "", equipment: str = "", allowed_symptoms: list[str] | None = None) -> dict:
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    result = {"width": img.width, "height": img.height, "engines": [], "observations": [], "visible_text": "", "symptoms": []}

    h = heuristics(img)
    result["engines"].append("colour/thermal heuristics")
    result["thermal"] = {k: h[k] for k in ("looks_thermal", "hotspot") if k in h}
    result["symptoms"] += h["symptoms"]

    from app.ml.image_classifier import LABELS, SYMPTOMS, classify

    clf = classify(img)
    if clf:
        result["engines"].append(f"image classifier ({clf['model']})")
        result["classifier"] = clf
        if clf["label"] != "normal" and clf["confidence"] >= 0.6:
            result["observations"].append(f"Classifier: {LABELS.get(clf['label'], clf['label'])} ({clf['confidence']:.0%})")
            for sym in SYMPTOMS.get(clf["label"], []):
                if not allowed_symptoms or sym in allowed_symptoms:
                    result["symptoms"].append((sym, round(0.75 * clf["confidence"], 2), f"Image classifier: {LABELS[clf['label']]}"))

    text = ocr(img)
    if text:
        result["engines"].append("tesseract OCR")
        result["visible_text"] = text
        temps = [float(t.replace(",", ".")) for t in TEMP_RE.findall(text)]
        if temps:
            t = max(temps)
            result["observations"].append(f"Temperature reading in image: {t:g} °C")
            if t >= 80:
                result["symptoms"].append(("overheating", 0.7, f"Temperature {t:g} °C read from image"))

    llm = get_llm()
    if llm.is_generative:
        try:
            resp = llm.primary.vision(
                VISION_PROMPT.format(equipment=equipment or "unknown", note=note or "-", allowed=", ".join(allowed_symptoms or [])),
                data, mime or "image/jpeg")
            parsed = parse_json_loose(resp.text) or {}
            result["engines"].append(f"vision LLM ({resp.provider}:{resp.model})")
            result["observations"] += [str(o) for o in parsed.get("observations", [])][:8]
            if parsed.get("visible_text"):
                result["visible_text"] = (result["visible_text"] + " | " + str(parsed["visible_text"])).strip(" |")
            conf = float(parsed.get("confidence", 0.6) or 0.6)
            for sym in parsed.get("symptoms", []):
                if not allowed_symptoms or sym in allowed_symptoms:
                    result["symptoms"].append((sym, min(0.85, conf), "Vision model"))
        except (LLMError, ValueError, TypeError) as e:
            result["vision_error"] = str(e)
    return result
