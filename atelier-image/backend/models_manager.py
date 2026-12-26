"""Découverte des modèles ONNX optionnels, sessions ONNX Runtime et traitement par tuiles."""

import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

from . import config

log = logging.getLogger("atelier.models")

try:
    import onnxruntime as ort
except ImportError:  # l'application reste utilisable avec les seuls replis
    ort = None

_sessions: dict[Path, object] = {}
_failed: dict[Path, str] = {}


def available_providers() -> list[str]:
    return list(ort.get_available_providers()) if ort else []


def selected_providers() -> list[str]:
    """ATELIER_PROVIDER = auto (défaut) | cpu | dml | cuda."""
    wanted = os.environ.get("ATELIER_PROVIDER", "auto").lower()
    names = {"dml": "DmlExecutionProvider", "cuda": "CUDAExecutionProvider"}
    have = available_providers()
    if wanted == "cpu":
        chosen = []
    elif wanted in names:
        chosen = [names[wanted]] if names[wanted] in have else []
    else:
        chosen = [p for p in names.values() if p in have]
    return chosen + (["CPUExecutionProvider"] if have else [])


def find_model(kind: str) -> Path | None:
    """Premier .onnx (ordre alphabétique) du dossier models/<kind>/."""
    folder = config.MODELS_DIR / kind
    files = sorted(folder.glob("*.onnx")) if folder.is_dir() else []
    return files[0] if files else None


def get_session(path: Path, providers: list[str] | None = None):
    """Session mise en cache ; None si le modèle est illisible (le repli prend le relais)."""
    if ort is None or path in _failed:
        return None
    if path in _sessions and providers is None:
        return _sessions[path]
    providers = providers or selected_providers()
    options = ort.SessionOptions()
    if "DmlExecutionProvider" in providers:
        # Exigences de DirectML : pas de motif mémoire, exécution séquentielle.
        options.enable_mem_pattern = False
        options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    try:
        # Lecture en mémoire : évite les soucis de chemins non ASCII.
        session = ort.InferenceSession(path.read_bytes(), sess_options=options, providers=providers)
    except Exception as exc:
        if providers != ["CPUExecutionProvider"]:
            log.warning("%s : échec sur %s, essai CPU (%s)", path.name, providers[0], exc)
            return get_session(path, ["CPUExecutionProvider"])
        log.error("%s : modèle inutilisable (%s)", path.name, exc)
        _failed[path] = str(exc)
        return None
    _sessions[path] = session
    return session


def run_session(path: Path, session, feeds: dict) -> np.ndarray:
    """Exécute ; si le GPU échoue (mémoire, opérateur), recommence une fois sur CPU."""
    try:
        return session.run(None, feeds)[0]
    except Exception:
        if session.get_providers()[0] == "CPUExecutionProvider":
            raise
        log.warning("%s : échec GPU, reprise sur CPU", path.name)
        return get_session(path, ["CPUExecutionProvider"]).run(None, feeds)[0]


def _dtype(node) -> type:
    return np.float16 if "float16" in node.type else np.float32


def _fixed_side(node) -> int | None:
    side = node.shape[-1]
    return side if isinstance(side, int) else None


class OnnxUpscaler:
    """Modèle de super-résolution NCHW RGB, valeurs 0..1 (convention Real-ESRGAN)."""

    def __init__(self, path: Path, session):
        self.path, self.session = path, session
        self.node = session.get_inputs()[0]
        self.fixed = _fixed_side(self.node)
        probe = self.fixed or 32
        out = self._infer(np.zeros((probe, probe, 3), np.uint8))
        self.scale = out.shape[0] // probe
        if self.scale < 1:
            raise ValueError("facteur d'échelle incohérent")

    def _infer(self, rgb: np.ndarray) -> np.ndarray:
        x = rgb.astype(np.float32).transpose(2, 0, 1)[None] / 255.0
        y = run_session(self.path, self.session, {self.node.name: x.astype(_dtype(self.node))})
        y = np.clip(y[0].astype(np.float32).transpose(1, 2, 0), 0, 1)
        return (y * 255.0 + 0.5).astype(np.uint8)

    def __call__(self, tile: np.ndarray) -> np.ndarray:
        return self._infer(tile)


@lru_cache(maxsize=4)
def _upscaler_for(path: Path, _mtime: float) -> OnnxUpscaler | None:
    session = get_session(path)
    if session is None:
        return None
    try:
        return OnnxUpscaler(path, session)
    except Exception as exc:
        log.error("%s : format non compatible (%s)", path.name, exc)
        _failed[path] = str(exc)
        return None


def upscaler() -> OnnxUpscaler | None:
    path = find_model("upscale")
    return _upscaler_for(path, path.stat().st_mtime) if path else None


def face_restorer() -> Callable[[np.ndarray], np.ndarray] | None:
    """GFPGAN / CodeFormer : visage aligné 512×512 RGB, valeurs -1..1."""
    path = find_model("face")
    session = get_session(path) if path else None
    if session is None:
        return None
    inputs = session.get_inputs()

    def restore(face: np.ndarray) -> np.ndarray:
        x = (face.astype(np.float32).transpose(2, 0, 1)[None] / 127.5) - 1.0
        feeds = {inputs[0].name: x.astype(_dtype(inputs[0]))}
        if len(inputs) > 1:  # CodeFormer : poids de fidélité (1 = proche de l'original)
            dtype = np.float64 if "double" in inputs[1].type else _dtype(inputs[1])
            feeds[inputs[1].name] = np.array([0.7], dtype=dtype)
        y = run_session(path, session, feeds)[0].astype(np.float32).transpose(1, 2, 0)
        return (np.clip((y + 1.0) / 2.0, 0, 1) * 255.0 + 0.5).astype(np.uint8)

    return restore


def process_tiled(
    rgb: np.ndarray,
    fn: Callable[[np.ndarray], np.ndarray],
    scale: int,
    out_scale: int,
    tile: int = config.TILE_SIZE,
    pad: int = config.TILE_PAD,
    fixed_input: int | None = None,
    progress: Callable[[float], None] = lambda _: None,
) -> np.ndarray:
    """Applique `fn` (agrandissement ×scale) tuile par tuile, sortie ×out_scale.

    Chaque tuile est traitée avec une marge puis recadrée : pas de coutures et
    mémoire bornée quelle que soit la taille de l'image.
    """
    if fixed_input:
        pad = min(pad, fixed_input // 4)
        tile = fixed_input - 2 * pad
    h, w = rgb.shape[:2]
    padded = cv2.copyMakeBorder(
        rgb, pad, pad + (-h % tile), pad, pad + (-w % tile), cv2.BORDER_REFLECT_101
    )
    out = np.empty((h * out_scale, w * out_scale, 3), np.uint8)
    positions = [(y, x) for y in range(0, h, tile) for x in range(0, w, tile)]
    for index, (y, x) in enumerate(positions):
        patch = padded[y : y + tile + 2 * pad, x : x + tile + 2 * pad]
        result = fn(patch)[pad * scale : (pad + tile) * scale, pad * scale : (pad + tile) * scale]
        if scale != out_scale:
            result = cv2.resize(result, (tile * out_scale,) * 2, interpolation=cv2.INTER_AREA
                                if out_scale < scale else cv2.INTER_LANCZOS4)
        th, tw = min(tile, h - y) * out_scale, min(tile, w - x) * out_scale
        out[y * out_scale : y * out_scale + th, x * out_scale : x * out_scale + tw] = result[:th, :tw]
        progress((index + 1) / len(positions))
    return out


def status() -> dict:
    def describe(kind: str) -> dict:
        path = find_model(kind)
        return {"file": path.name if path else None, "error": _failed.get(path) if path else None}

    return {
        "onnxruntime": getattr(ort, "__version__", None),
        "providers_available": available_providers(),
        "providers_selected": selected_providers(),
        "models": {kind: describe(kind) for kind in ("detect", "upscale", "face")},
    }
