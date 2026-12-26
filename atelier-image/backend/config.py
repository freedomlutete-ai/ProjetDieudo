"""Limites et chemins. Chaque limite peut être ajustée par variable d'environnement."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
MODELS_DIR = Path(os.environ.get("ATELIER_MODELS_DIR", ROOT / "models"))


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


MAX_UPLOAD_BYTES = _int("ATELIER_MAX_UPLOAD_MB", 80) * 1024 * 1024
MAX_INPUT_PIXELS = _int("ATELIER_MAX_INPUT_MP", 40) * 1_000_000
MAX_OUTPUT_PIXELS = _int("ATELIER_MAX_OUTPUT_MP", 80) * 1_000_000
TILE_SIZE = _int("ATELIER_TILE", 256)
TILE_PAD = 16
# Côté maximal de l'image envoyée au traceur vectoriel.
MAX_TRACE_SIDE = _int("ATELIER_MAX_TRACE_SIDE", 3200)
MAX_QUEUED_JOBS = 200
