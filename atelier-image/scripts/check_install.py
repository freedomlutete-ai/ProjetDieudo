"""Vérifie l'installation : bibliothèques, fournisseurs ONNX et traitement d'essai.

    python scripts/check_install.py
"""

import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import models_manager as mm  # noqa: E402
from backend import photo_pipeline, vector_pipeline  # noqa: E402

status = mm.status()
print(f"onnxruntime        : {status['onnxruntime'] or 'absent'}")
print(f"fournisseurs dispo : {', '.join(status['providers_available']) or '-'}")
print(f"fournisseurs actifs: {', '.join(status['providers_selected']) or '-'}")
for kind, info in status["models"].items():
    print(f"modèle {kind:8}    : {info['file'] or 'aucun (repli interne)'}")

image = np.full((128, 128, 3), 120, np.uint8)
image[32:96, 32:96] = (200, 60, 60)
started = time.perf_counter()
out, report = photo_pipeline.restore_photo(image, {"type": "scene", "scale": 4})
print(f"restauration ×4    : OK {out.shape[1]}×{out.shape[0]} en {time.perf_counter() - started:.2f} s")
for step in report["steps"]:
    print(f"   - {step}")

model = mm.upscaler()
if model:
    print(f"   modèle exécuté sur : {model.session.get_providers()[0]} (×{model.scale})")

svg, stats = vector_pipeline.vectorize(Image.fromarray(image), {"preset": "logo"})
png = vector_pipeline.render_png(svg, 128, 128, 2)
pdf = vector_pipeline.to_pdf(svg)
print(f"vectorisation      : OK {stats['paths']} tracés, PNG {len(png)} o, PDF {len(pdf)} o")
