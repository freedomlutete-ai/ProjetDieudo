"""Chaîne de restauration : analyse, débruitage, netteté, agrandissement, visages,
couleurs et grain. Chaque étape a un réglage 0..1 (0 = désactivée)."""

from typing import Callable

import cv2
import numpy as np

from . import config, faces
from . import models_manager as mm

BLOCKY = 1.35
TYPES = ("portrait", "archive", "scene", "compression")
STRENGTHS = ("denoise", "deblock", "deblur", "face", "grain", "color")

PRESETS = {
    "portrait": dict(denoise=0.35, deblock=0.3, deblur=0.35, face=0.6, grain=0.2, color=0.35),
    "archive": dict(denoise=0.45, deblock=0.2, deblur=0.45, face=0.5, grain=0.3, color=0.6),
    "scene": dict(denoise=0.3, deblock=0.2, deblur=0.4, face=0.4, grain=0.1, color=0.4),
    "compression": dict(denoise=0.5, deblock=0.8, deblur=0.25, face=0.4, grain=0.15, color=0.2),
}


# --- Analyse ------------------------------------------------------------------

def noise_sigma(gray: np.ndarray) -> float:
    """Écart-type du bruit (méthode d'Immerkaer), sur les zones peu texturées."""
    g = gray.astype(np.float32)
    kernel = np.array([[1, -2, 1], [-2, 4, -2], [1, -2, 1]], np.float32)
    response = np.abs(cv2.filter2D(g, -1, kernel))
    flat = response[response <= np.percentile(response, 75)]
    return float(flat.mean() * np.sqrt(np.pi / 2) / 6) if flat.size else 0.0


def blockiness(gray: np.ndarray) -> float:
    """> 1 : les sauts aux frontières 8×8 dépassent les autres (blocs JPEG)."""
    g = gray.astype(np.float32)
    ratios = []
    for axis in (0, 1):
        diff = np.abs(np.diff(g, axis=axis))
        profile = diff.mean(axis=1 - axis)
        edges = profile[7::8]
        if edges.size == 0 or profile.size <= edges.size:
            continue
        others = np.delete(profile, np.arange(7, profile.size, 8))
        ratios.append(edges.mean() / (others.mean() + 0.5))
    return float(np.mean(ratios)) if ratios else 1.0


def analyze(rgb: np.ndarray) -> dict:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB).astype(np.float32)
    # Chromie lissée : le bruit coloré du JPEG ne doit pas masquer un noir et blanc.
    a, b = (cv2.GaussianBlur(lab[:, :, c], (0, 0), 6) - 128 for c in (1, 2))
    chroma = float(np.hypot(a, b).mean())
    # Sépia : chroma variable mais teinte quasi unique (vecteurs a,b alignés).
    concentration = float(np.hypot(a.mean(), b.mean()) / (chroma + 1e-6))
    monochrome = chroma < 6 or (chroma < 40 and concentration > 0.98)  # noir et blanc ou sépia
    found, detector = faces.detect(rgb)
    largest = max((f.box[2] * f.box[3] for f in found), default=0) / (rgb.shape[0] * rgb.shape[1])
    block = blockiness(gray)

    # Une photo ancienne numérisée est souvent aussi compressée : l'archive prime.
    if monochrome:
        kind, reason = "archive", "image noir et blanc ou sépia"
    elif block > BLOCKY:
        kind, reason = "compression", "blocs de compression visibles"
    elif largest > 0.05:
        kind, reason = "portrait", "visage occupant une part notable de l'image"
    else:
        kind, reason = "scene", "aucun critère spécifique"
    return {
        "type": kind,
        "reason": reason,
        "faces": len(found),
        "face_boxes": [list(f.box) for f in found],
        "detector": detector,
        "noise": round(noise_sigma(gray), 2),
        "blockiness": round(block, 2),
        "monochrome": bool(monochrome),
    }


# --- Étapes -------------------------------------------------------------------

def deblock(rgb: np.ndarray, strength: float) -> np.ndarray:
    """Lissage préservant les contours, concentré sur la grille 8×8, et anti-banding."""
    smooth = cv2.bilateralFilter(rgb, 7, 20 + 30 * strength, 4)
    h, w = rgb.shape[:2]
    weight = np.full((h, w), 0.35, np.float32)
    for offset in (7, 0):
        weight[offset::8, :] = 1.0
        weight[:, offset::8] = 1.0
    weight = (cv2.GaussianBlur(weight, (0, 0), 0.8) * strength)[..., None]
    out = rgb + (smooth.astype(np.float32) - rgb) * weight

    # Banding : dans les aplats seulement, adoucit puis ajoute un tramage d'un niveau.
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
    variance = cv2.blur(gray * gray, (9, 9)) - cv2.blur(gray, (9, 9)) ** 2
    flat = cv2.GaussianBlur((variance < 6).astype(np.float32), (0, 0), 3)[..., None] * strength
    soft = cv2.GaussianBlur(out, (0, 0), 3)
    dither = np.random.default_rng(0).uniform(-0.7, 0.7, (h, w, 1)).astype(np.float32)
    out = out + (soft - out + dither) * flat
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


def denoise(rgb: np.ndarray, strength: float) -> np.ndarray:
    """Non-local means dont la force suit le bruit mesuré."""
    sigma = noise_sigma(cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY))
    h = float(np.clip(sigma * 1.1, 1.0, 15.0) * (0.4 + 1.2 * strength))
    cleaned = cv2.fastNlMeansDenoisingColored(rgb, None, h, h * 1.2, 7, 21)
    keep = 1.0 - min(1.0, 0.5 + strength)  # garde une part du détail original
    return cv2.addWeighted(rgb, keep, cleaned, 1.0 - keep, 0)


def unify_tint(rgb: np.ndarray) -> np.ndarray:
    """Noir et blanc / sépia : lisse fortement la chromie, sans toucher au détail."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    sigma = max(4.0, max(rgb.shape[:2]) / 60)
    for channel in (1, 2):
        lab[:, :, channel] = cv2.GaussianBlur(lab[:, :, channel], (0, 0), sigma)
    return cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)


def clamp_halos(sharpened: np.ndarray, reference: np.ndarray, radius: int = 3) -> np.ndarray:
    """Borne le résultat au minimum/maximum local de la référence : pas de halos."""
    kernel = np.ones((radius, radius), np.uint8)
    low = cv2.erode(reference, kernel).astype(np.float32)
    high = cv2.dilate(reference, kernel).astype(np.float32)
    return np.clip(sharpened, low - 2, high + 2)


def deblur(rgb: np.ndarray, strength: float) -> np.ndarray:
    """Déconvolution de Richardson-Lucy légère sur la luminance."""
    ycc = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)
    observed = ycc[:, :, 0].astype(np.float32) + 1.0
    sigma, estimate = 0.6 + 0.8 * strength, observed.copy()
    for _ in range(int(3 + 9 * strength)):
        ratio = observed / (cv2.GaussianBlur(estimate, (0, 0), sigma) + 1e-6)
        estimate *= cv2.GaussianBlur(ratio, (0, 0), sigma)
    bounded = clamp_halos(estimate - 1.0, ycc[:, :, 0], radius=5)
    ycc[:, :, 0] = np.clip(bounded + 0.5, 0, 255).astype(np.uint8)
    return cv2.cvtColor(ycc, cv2.COLOR_YCrCb2RGB)


def classic_upscale(tile: np.ndarray, scale: int) -> np.ndarray:
    """Repli sans IA : Lanczos, rétroprojection (fidélité à la source), netteté bornée."""
    h, w = tile.shape[:2]
    size = (w * scale, h * scale)
    base = cv2.resize(tile, size, interpolation=cv2.INTER_LANCZOS4)
    result = base.astype(np.float32)
    source = tile.astype(np.float32)
    for _ in range(3):
        error = source - cv2.resize(result, (w, h), interpolation=cv2.INTER_AREA)
        result += cv2.resize(error, size, interpolation=cv2.INTER_CUBIC)
    result += 0.35 * (result - cv2.GaussianBlur(result, (0, 0), scale * 0.5))
    result = clamp_halos(result, base, radius=scale + 1)
    return np.clip(result + 0.5, 0, 255).astype(np.uint8)


def upscale(rgb, scale: int, progress=lambda _: None) -> tuple[np.ndarray, str]:
    model = mm.upscaler()
    if model is not None:
        out = mm.process_tiled(rgb, model, model.scale, scale, fixed_input=model.fixed,
                               progress=progress)
        return out, f"modèle {model.path.name}"
    out = mm.process_tiled(rgb, lambda t: classic_upscale(t, scale), scale, scale, progress=progress)
    return out, "interne (Lanczos + rétroprojection, sans IA)"


def color_correct(rgb: np.ndarray, strength: float, keep_tint: bool) -> np.ndarray:
    """Niveaux automatiques, contraste local doux, ombres et hautes lumières."""
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    light = lab[:, :, 0].astype(np.float32)
    low, high = np.percentile(light, (0.5, 99.5))
    if high - low > 20:
        light = np.clip((light - low) * 255.0 / (high - low), 0, 255)
    x = light / 255.0
    x += 0.12 * ((1 - x) ** 2 * x * 4 - x ** 2 * (1 - x) * 4) * 0.5  # ombres ↑, hautes lumières ↓
    light8 = np.clip(x * 255.0 + 0.5, 0, 255).astype(np.uint8)
    contrast = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(8, 8)).apply(light8)
    lab[:, :, 0] = cv2.addWeighted(light8, 0.7, contrast, 0.3, 0)
    if not keep_tint:  # balance des blancs prudente (jamais sur noir et blanc / sépia)
        for channel in (1, 2):
            values = lab[:, :, channel].astype(np.float32)
            values -= 0.5 * (values.mean() - 128)
            lab[:, :, channel] = np.clip(values + 0.5, 0, 255).astype(np.uint8)
    corrected = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    return cv2.addWeighted(rgb, 1 - strength, corrected, strength, 0)


def add_grain(rgb: np.ndarray, strength: float, seed: int = 7) -> np.ndarray:
    """Grain de luminance, plus présent dans les tons moyens ; reproductible."""
    h, w = rgb.shape[:2]
    rng = np.random.default_rng(seed)
    out = rgb.copy()
    for y in range(0, h, 1024):  # par bandes : mémoire bornée
        band = out[y : y + 1024]
        grain = rng.standard_normal((band.shape[0], w)).astype(np.float32)
        grain = cv2.GaussianBlur(grain, (0, 0), 0.6) * (strength * 14.0)
        light = cv2.cvtColor(band, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255.0
        grain *= 0.35 + 2.6 * light * (1 - light)
        band[:] = np.clip(band + grain[..., None] + 0.5, 0, 255).astype(np.uint8)
    return out


# --- Chaîne complète ----------------------------------------------------------

def resolve_options(options: dict, analysis: dict) -> dict:
    kind = options.get("type", "auto")
    if kind not in TYPES:
        kind = analysis["type"]
    resolved = {"type": kind, **PRESETS[kind]}
    if analysis.get("blockiness", 1.0) > BLOCKY:  # blocs visibles : quel que soit le type
        resolved["deblock"] = max(resolved["deblock"], 0.8)
    for key in STRENGTHS:
        if options.get(key) is not None:
            resolved[key] = float(np.clip(options[key], 0.0, 1.0))
    scale = options.get("scale", 2)
    resolved["scale"] = scale if scale in (1, 2, 4) else 2
    return resolved


def safe_scale(width: int, height: int, wanted: int) -> int:
    for scale in (4, 2, 1):
        if scale <= wanted and width * height * scale * scale <= config.MAX_OUTPUT_PIXELS:
            return scale
    return 1


def restore_photo(
    rgb: np.ndarray, options: dict, progress: Callable[[float, str], None] = lambda *_: None
) -> tuple[np.ndarray, dict]:
    progress(0.02, "Analyse")
    analysis = analyze(rgb)
    o = resolve_options(options, analysis)
    steps, warnings = [], []
    out = rgb

    if analysis["monochrome"]:
        out = unify_tint(out)
        steps.append("teinte unifiée (taches colorées)")
    if o["deblock"] > 0:
        progress(0.08, "Artefacts de compression")
        out = deblock(out, o["deblock"])
        steps.append("artefacts JPEG / banding")
    if o["denoise"] > 0:
        progress(0.15, "Débruitage")
        out = denoise(out, o["denoise"])
        steps.append("débruitage adaptatif")
    scale = safe_scale(out.shape[1], out.shape[0], o["scale"])
    if options.get("deblur") is None and scale > 1 and mm.upscaler() is not None:
        o["deblur"] = 0.0  # le modèle IA rend déjà net : l'accentuer avant déforme les visages
    if o["deblur"] > 0:
        progress(0.3, "Netteté")
        out = deblur(out, o["deblur"])
        steps.append("récupération de netteté")

    # Visages repérés avant agrandissement : mêmes visages que dans l'analyse, sans
    # faux positifs créés par le renforcement des textures.
    found, detector = faces.detect(out) if o["face"] > 0 else ([], "")

    source = out
    if scale != o["scale"]:
        warnings.append(f"×{o['scale']} dépasserait la taille sûre : ×{scale} appliqué.")
    if scale > 1:
        progress(0.4, f"Agrandissement ×{scale}")
        out, engine = upscale(out, scale, lambda f: progress(0.4 + 0.35 * f, f"Agrandissement ×{scale}"))
        steps.append(f"agrandissement ×{scale} : {engine}")

    face_count = 0
    if o["face"] > 0:
        progress(0.78, "Visages")
        found = [f.scaled(scale) for f in found] if found else faces.detect(out)[0]
        face_count = len(found)
        if found:
            out, engine = faces.restore(out, found, o["face"], source)
            steps.append(f"{face_count} visage(s), {engine}, mixage {round(o['face'] * 100)} % ({detector})")

    if o["color"] > 0:
        progress(0.88, "Couleurs")
        out = color_correct(out, o["color"], keep_tint=analysis["monochrome"])
        steps.append("niveaux et contraste")
    if o["grain"] > 0:
        progress(0.95, "Grain")
        out = add_grain(out, o["grain"])
        steps.append("grain naturel")

    report = {
        "analysis": analysis, "options": o, "steps": steps, "warnings": warnings,
        "faces": face_count, "width": out.shape[1], "height": out.shape[0],
    }
    return out, report
