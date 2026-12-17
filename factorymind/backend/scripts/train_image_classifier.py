"""Train the equipment-image classifier and register it in the model registry.

  python -m scripts.train_image_classifier --data path/to/photos      # <dir>/<label>/*.jpg, labels: normal corrosion oil_leak thermal_hotspot
  python -m scripts.train_image_classifier --synthetic --promote     # demo: procedural images, promoted to production
"""
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from sqlmodel import Session

from app.db.session import engine, init_db
from app.ml import image_classifier as ic


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, help="folder with one sub-folder per label")
    ap.add_argument("--synthetic", action="store_true", help="generate a synthetic demo set")
    ap.add_argument("--per-class", type=int, default=60)
    ap.add_argument("--promote", action="store_true", help="promote straight to production (otherwise staging)")
    a = ap.parse_args()
    init_db()
    root = a.data
    if a.synthetic:
        root = Path(tempfile.mkdtemp(prefix="fm-img-"))
        print(f"generated {ic.synth_dataset(root, a.per_class)} synthetic images in {root}")
    if not root:
        ap.error("--data or --synthetic required")
    with Session(engine) as s:
        print(json.dumps(ic.train(s, root, promote=a.promote), indent=2))


if __name__ == "__main__":
    main()
