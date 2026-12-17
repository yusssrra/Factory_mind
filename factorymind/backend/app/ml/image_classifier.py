"""Trainable equipment-image classifier (condition of a visible surface / thermal image).

Classes: normal, corrosion, oil_leak, thermal_hotspot. Features are hand-crafted and cheap (CPU, no GPU, no
downloads): HSV colour histograms, saturation/value statistics, gradient-magnitude statistics, edge density,
dark-glossy-area fraction and thermal-palette statistics (88 numbers per image). A random forest on top.

The intended loop is: technicians label photos as they close jobs (POST /api/vision/dataset), a manager starts
training (job kind "train_image_classifier"), the candidate is registered as *staging* in the model registry with
cross-validated accuracy and is promoted by a person. scripts/train_image_classifier.py does the same from a folder
(<dir>/<label>/*.jpg) and can generate a synthetic demo set (--synthetic) so the pipeline runs out of the box.
A model trained only on the synthetic set is a demo, not a validated detector - retrain on your own photos.
"""
from __future__ import annotations

import io
import json
import logging
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from sqlmodel import Session

from app.config import settings

log = logging.getLogger(__name__)
NAME = "image-classifier"
CLASSES = ["normal", "corrosion", "oil_leak", "thermal_hotspot"]
SYMPTOMS = {"corrosion": ["visible_corrosion"], "oil_leak": ["leakage"], "thermal_hotspot": ["overheating"]}
LABELS = {"normal": "no visible defect", "corrosion": "corrosion / rust", "oil_leak": "oil or fluid leak",
          "thermal_hotspot": "thermal hotspot"}


def dataset_dir() -> Path:
    d = settings.storage_dir / "image_dataset"
    d.mkdir(parents=True, exist_ok=True)
    return d


def features(img: Image.Image) -> np.ndarray:
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((224, 224))
    hsv = np.asarray(img.convert("HSV")).astype(float) / 255
    h, s, v = hsv[..., 0].ravel(), hsv[..., 1].ravel(), hsv[..., 2].ravel()
    colourful = s > 0.25
    hue_hist = np.histogram(h[colourful], bins=18, range=(0, 1))[0] / max(len(h), 1)
    sat_hist = np.histogram(s, bins=8, range=(0, 1))[0] / len(s)
    val_hist = np.histogram(v, bins=8, range=(0, 1))[0] / len(v)
    joint = np.histogram2d(h[colourful], v[colourful], bins=(6, 4), range=((0, 1), (0, 1)))[0].ravel() / max(len(h), 1)
    gray = np.asarray(ImageOps.grayscale(img)).astype(float) / 255
    gy, gx = np.gradient(gray)
    mag = np.hypot(gx, gy)
    edges = np.asarray(ImageOps.grayscale(img).filter(ImageFilter.FIND_EDGES)).astype(float) / 255
    blur = np.asarray(ImageOps.grayscale(img).filter(ImageFilter.GaussianBlur(6))).astype(float) / 255
    rust = ((h > 0.02) & (h < 0.11) & (s > 0.45) & (v > 0.2) & (v < 0.8)).mean()
    dark_gloss = ((v < 0.25) & (s < 0.5)).mean()
    warm = (((h < 0.17) | (h > 0.72)) & (s > 0.35)).mean()
    stats = [s.mean(), s.std(), v.mean(), v.std(), mag.mean(), mag.std(), np.quantile(mag, 0.95), (edges > 0.2).mean(),
             rust, dark_gloss, warm, float(np.quantile(blur, 0.98) - np.median(blur)), blur.std(),
             float(np.abs(np.diff(gray, axis=0)).mean()), float(np.abs(np.diff(gray, axis=1)).mean()),
             float(colourful.mean()), float(((h > 0.2) & (h < 0.5) & (s > 0.3)).mean()),
             float(np.corrcoef(gray[:, : gray.shape[1] // 2].mean(1), gray[:, gray.shape[1] // 2:].mean(1))[0, 1])
             if gray.shape[0] > 2 and gray.std() > 0 else 0.0,
             float(gray[: gray.shape[0] // 2].mean() - gray[gray.shape[0] // 2:].mean()),
             float((v > 0.9).mean()), float((v < 0.1).mean()), float(mag.max()),
             float(np.var(blur - gray)), float(edges.std()), float(np.median(s)), float(np.median(v)),
             float(np.quantile(v, 0.05)), float(np.quantile(v, 0.95)), float(np.quantile(s, 0.95)), float(h[colourful].std()) if colourful.any() else 0.0]
    return np.nan_to_num(np.concatenate([hue_hist, sat_hist, val_hist, joint, stats]).astype(float))


N_FEATURES = 18 + 8 + 8 + 24 + 30


# ------------------------------------------------------------------ synthetic demo data
def synth(label: str, rng: np.random.Generator, size: int = 160) -> Image.Image:
    """Procedural images of metal surfaces. Crude on purpose: they exercise the pipeline, they don't replace photos."""
    from PIL import ImageDraw

    yy, xx = np.mgrid[0:size, 0:size] / size
    if label == "thermal_hotspot":
        cx, cy, r = rng.uniform(0.2, 0.8), rng.uniform(0.2, 0.8), rng.uniform(0.08, 0.2)
        t = 0.25 + 0.15 * rng.random() + 0.2 * yy * rng.uniform(-1, 1)
        t = t + np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * r * r)) * rng.uniform(0.5, 0.75)
        t = np.clip(t + rng.normal(0, 0.02, t.shape), 0, 1)
        # ironbow-like palette: black -> purple -> red -> orange -> yellow -> white
        stops = np.array([[0, 0, 0], [70, 0, 120], [190, 20, 80], [240, 90, 0], [255, 200, 0], [255, 255, 230]]) / 255
        pos = t * (len(stops) - 1)
        i = np.clip(pos.astype(int), 0, len(stops) - 2)
        f = (pos - i)[..., None]
        rgb = stops[i] * (1 - f) + stops[i + 1] * f
        return Image.fromarray((rgb * 255).astype(np.uint8))
    base = rng.choice([[120, 125, 130], [70, 110, 80], [60, 80, 130], [150, 150, 145], [95, 95, 100]]) + rng.normal(0, 12, 3)
    tex = rng.normal(0, rng.uniform(4, 14), (size, size, 1)) + 25 * (xx[..., None] - 0.5) * rng.uniform(-1, 1)
    brushed = np.repeat(rng.normal(0, 5, (size, 1, 1)), size, axis=1)
    rgb = np.clip(base + tex + brushed, 0, 255)
    img = Image.fromarray(rgb.astype(np.uint8))
    d = ImageDraw.Draw(img)
    for _ in range(rng.integers(0, 4)):  # bolts, edges, plates - present in every class
        x, y, r = rng.integers(0, size, 2).tolist() + [int(rng.integers(4, 12))]
        d.ellipse([x - r, y - r, x + r, y + r], fill=tuple(int(c) for c in np.clip(base * 0.6, 0, 255)))
    if label == "corrosion":
        for _ in range(rng.integers(4, 14)):
            x, y = rng.integers(0, size, 2).tolist()
            r = int(rng.integers(6, 30))
            col = (int(rng.integers(120, 190)), int(rng.integers(50, 95)), int(rng.integers(10, 40)))
            d.ellipse([x - r, y - int(r * rng.uniform(0.5, 1.2)), x + r, y + r], fill=col)
        img = img.filter(ImageFilter.GaussianBlur(1.2))
        arr = np.asarray(img).astype(float)
        arr += rng.normal(0, 10, arr.shape)
        img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    elif label == "oil_leak":
        for _ in range(rng.integers(1, 4)):
            x0 = int(rng.integers(10, size - 10))
            y0 = int(rng.integers(0, size // 2))
            w = int(rng.integers(6, 22))
            L = int(rng.integers(size // 3, size))
            pts = [(x0 + int(8 * np.sin(k / 9.0 + rng.random())), y0 + k) for k in range(0, L, 4)]
            col = (int(rng.integers(15, 45)), int(rng.integers(12, 35)), int(rng.integers(5, 25)))
            d.line(pts, fill=col, width=w)
            d.ellipse([pts[-1][0] - w, pts[-1][1] - w // 2, pts[-1][0] + w, pts[-1][1] + w], fill=col)
            d.line([(p[0] - w // 4, p[1]) for p in pts], fill=(200, 200, 190), width=max(1, w // 6))  # specular glint
        img = img.filter(ImageFilter.GaussianBlur(0.8))
    return img


def synth_dataset(dest: Path, per_class: int = 60, seed: int = 0) -> int:
    rng = np.random.default_rng(seed)
    n = 0
    for c in CLASSES:
        (dest / c).mkdir(parents=True, exist_ok=True)
        for i in range(per_class):
            synth(c, rng).save(dest / c / f"synthetic_{i:03d}.jpg", quality=88)
            n += 1
    return n


# ------------------------------------------------------------------ training / inference
def load_folder(root: Path) -> tuple[np.ndarray, np.ndarray, dict]:
    X, y, counts = [], [], {}
    for c in CLASSES:
        files = [p for p in sorted((root / c).glob("*")) if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
        counts[c] = len(files)
        for p in files:
            try:
                X.append(features(Image.open(p)))
                y.append(c)
            except Exception as e:  # skip unreadable images
                log.warning("skip %s: %s", p, e)
    return np.array(X), np.array(y), counts


def train(session: Session, root: Path | None = None, promote: bool = False, notes: str = "") -> dict:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import accuracy_score, confusion_matrix, f1_score
    from sklearn.model_selection import StratifiedKFold, cross_val_predict

    from app.mlops import registry

    root = root or dataset_dir()
    X, y, counts = load_folder(root)
    present = [c for c in CLASSES if counts.get(c, 0) >= 5]
    if len(present) < 2:
        raise ValueError(f"Need at least 5 labelled images in 2+ classes; have {counts}")
    m = np.isin(y, present)
    X, y = X[m], y[m]
    folds = min(5, min(counts[c] for c in present))
    model = RandomForestClassifier(n_estimators=250, min_samples_leaf=1, class_weight="balanced", random_state=0, n_jobs=-1)
    pred = cross_val_predict(model, X, y, cv=StratifiedKFold(folds, shuffle=True, random_state=0))
    metrics = {"cv_accuracy": round(float(accuracy_score(y, pred)), 3),
               "cv_macro_f1": round(float(f1_score(y, pred, average="macro")), 3), "n_images": int(len(y))}
    model.fit(X, y)
    synthetic = sum(1 for _ in root.rglob("synthetic_*"))
    art = {"model": model, "classes": present, "n_features": N_FEATURES}
    prod = registry.production(session, NAME)
    gate = {"candidate_cv_accuracy": metrics["cv_accuracy"],
            "production_cv_accuracy": json.loads(prod.metrics).get("cv_accuracy") if prod else None}
    mv = registry.register(session, NAME, "rf-colour-texture", art, params={"n_estimators": 250, "features": N_FEATURES},
                           metrics=metrics, training_data=f"{len(y)} images {counts}" + (f" ({synthetic} synthetic)" if synthetic else ""),
                           gate=gate, notes=notes or ("synthetic demo set - retrain on plant photos" if synthetic else ""),
                           status="production" if promote else "staging")
    cm = confusion_matrix(y, pred, labels=present).tolist()
    return {"name": NAME, "version": mv.version, "status": mv.status, "metrics": metrics, "counts": counts,
            "confusion_matrix": {"labels": present, "rows": cm}}


def classify(data: bytes | Image.Image, session: Session | None = None) -> dict | None:
    from sqlmodel import Session as S

    from app.db.session import engine
    from app.mlops import registry

    own = session is None
    s = session or S(engine)
    try:
        mv, art = registry.load_production(s, NAME)
    except Exception as e:
        log.warning("image classifier load failed: %s", e)
        return None
    finally:
        if own:
            s.close()
    if art is None:
        return None
    img = data if isinstance(data, Image.Image) else Image.open(io.BytesIO(data))
    proba = art["model"].predict_proba(features(img)[None, :])[0]
    classes = [str(c) for c in art["model"].classes_]
    best = int(np.argmax(proba))
    return {"model": registry.tag(mv), "label": classes[best], "confidence": round(float(proba[best]), 3),
            "probabilities": {c: round(float(p), 3) for c, p in zip(classes, proba)}}
