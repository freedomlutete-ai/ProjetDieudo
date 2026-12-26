"""Vectorisation : pré-traitement, vtracer, rendu PNG (resvg) et PDF (reportlab)."""

import io
import re
import time
from typing import Callable

import cv2
import numpy as np
import resvg_py
import vtracer
from PIL import Image
from reportlab.pdfgen import canvas

from . import config

PRESETS = {
    "logo": dict(colors=12, smooth=True, trace=dict(filter_speckle=8, color_precision=8,
                 layer_difference=16, corner_threshold=60, simplify=1.5, path_precision=2)),
    "illustration": dict(colors=32, smooth=True, trace=dict(filter_speckle=4, color_precision=7,
                         layer_difference=12, corner_threshold=60, path_precision=2)),
    "lineart": dict(colors=None, smooth=False, trace=dict(clustering="bw", filter_speckle=6,
                    corner_threshold=55, adaptive=True, path_precision=2)),
    "poster": dict(colors=6, smooth=True, trace=dict(filter_speckle=24, color_precision=6,
                   layer_difference=24, corner_threshold=90, simplify=1.2, path_precision=1)),
}


def drop_edge_blends(centers: np.ndarray, share: np.ndarray) -> np.ndarray:
    """Retire les teintes qui ne sont qu'un mélange de deux couleurs déjà retenues.

    Des plus fréquentes aux plus rares : une petite zone d'une couleur propre (texte,
    détail) est conservée, les pixels d'anticrénelage des bords disparaissent.
    """
    keep: list[np.ndarray] = []
    for index in np.argsort(-share):
        color = centers[index]

        def near_segment(a, b) -> bool:
            t = np.dot(color - a, b - a) / max(float(np.dot(b - a, b - a)), 1e-6)
            return 0 < t < 1 and np.linalg.norm(color - (a + t * (b - a))) < 24

        duplicate = any(np.linalg.norm(color - k) < 12 for k in keep)
        blend = share[index] < 0.05 and any(
            near_segment(a, b) for i, a in enumerate(keep) for b in keep[i + 1 :])
        if not duplicate and not blend:
            keep.append(color)
    return np.array(keep, np.float32)


def preprocess(img: Image.Image, preset: dict, bw: bool) -> tuple[Image.Image, list[str] | None]:
    rgba = np.array(img.convert("RGBA"))
    h, w = rgba.shape[:2]
    longest = max(h, w)
    factor = 1
    if longest < 1600:  # agrandir les petites sources lisse les courbes
        factor = min(4, int(np.ceil(2400 / longest)))
        rgba = cv2.resize(rgba, (w * factor, h * factor), interpolation=cv2.INTER_CUBIC)
    elif longest > config.MAX_TRACE_SIDE:
        ratio = config.MAX_TRACE_SIDE / longest
        rgba = cv2.resize(rgba, (round(w * ratio), round(h * ratio)), interpolation=cv2.INTER_AREA)
    rgb, alpha = rgba[:, :, :3].copy(), rgba[:, :, 3].copy()
    alpha = np.where(alpha >= 128, 255, 0).astype(np.uint8)  # bords nets pour le tracé
    if bw:  # le mode noir et blanc a besoin d'un fond blanc opaque
        rgb[alpha == 0] = 255
        alpha[:] = 255
    if preset["smooth"]:
        rgb = cv2.bilateralFilter(rgb, 7, 35, 5)
        if factor > 1:  # efface les marches de pixels de la source agrandie
            rgb = cv2.GaussianBlur(rgb, (0, 0), factor * 0.45)
    palette = None
    if preset["colors"]:
        sample = rgb[alpha > 0].astype(np.float32)
        k = min(preset["colors"], len(np.unique(sample.astype(np.uint8), axis=0)))
        if k >= 2:
            step = max(1, len(sample) // 60_000)
            cv2.setRNGSeed(0)
            _, _, centers = cv2.kmeans(sample[::step], k, None,
                                       (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5),
                                       3, cv2.KMEANS_PP_CENTERS)
            # Les teintes marginales (anticrénelage des bords) rejoignent une couleur franche.
            nearest = ((sample[::step][:, None, :] - centers[None]) ** 2).sum(2).argmin(1)
            share = np.bincount(nearest, minlength=k) / len(nearest)
            centers = drop_edge_blends(centers, share)
            palette = ["#%02X%02X%02X" % tuple(int(v) for v in c) for c in centers]
            flat = rgb.reshape(-1, 3)
            for start in range(0, len(flat), 500_000):  # par blocs : mémoire bornée
                block = flat[start : start + 500_000].astype(np.float32)
                distance = ((block[:, None, :] - centers[None]) ** 2).sum(2)
                flat[start : start + 500_000] = centers[distance.argmin(1)].astype(np.uint8)
    return Image.fromarray(np.dstack([rgb, alpha]), "RGBA"), palette


def vectorize(
    img: Image.Image, options: dict, progress: Callable[[float, str], None] = lambda *_: None
) -> tuple[str, dict]:
    started = time.perf_counter()
    name = options.get("preset") if options.get("preset") in PRESETS else "logo"
    preset = PRESETS[name]
    trace = dict(preset["trace"])
    if options.get("speckle") is not None:
        trace["filter_speckle"] = int(np.clip(options["speckle"], 0, 100))
    colors = options.get("colors")
    if colors:
        preset = {**preset, "colors": int(np.clip(colors, 2, 64))}

    progress(0.1, "Pré-traitement")
    prepared, palette = preprocess(img, preset, trace.get("clustering") == "bw")
    if palette and trace.get("clustering") != "bw":
        trace["palette"] = palette  # vtracer s'en tient exactement à ces couleurs
    progress(0.45, "Tracé des courbes")
    svg = vtracer.convert_pixels(prepared.tobytes(), prepared.width, prepared.height,
                                 vtracer.Config(**trace))
    # Dimensions d'affichage = image source ; viewBox = taille tracée.
    svg = re.sub(
        r'(<svg\b[^>]*?) width="\d+" height="\d+"',
        rf'\1 width="{img.width}" height="{img.height}" viewBox="0 0 {prepared.width} {prepared.height}"',
        svg, count=1,
    )
    stats = {
        "preset": name,
        "paths": svg.count("<path"),
        "colors": len(set(re.findall(r'fill="(#[0-9A-Fa-f]{6})"', svg))),
        "bytes": len(svg.encode("utf-8")),
        "seconds": round(time.perf_counter() - started, 2),
        "width": img.width,
        "height": img.height,
    }
    return svg, stats


def render_png(svg: str, width: int, height: int, scale: float) -> bytes:
    scale = max(0.1, min(scale, (config.MAX_OUTPUT_PIXELS / (width * height)) ** 0.5))
    return bytes(resvg_py.svg_to_bytes(svg_string=svg, width=max(1, round(width * scale)),
                                       height=max(1, round(height * scale))))


# --- PDF vectoriel ------------------------------------------------------------

_TOKEN = re.compile(r"[MmLlHhVvCcSsQqZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4}
_PATH = re.compile(r"<path\b([^>]*)/>")
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


def path_segments(d: str):
    """Traduit un attribut `d` en segments absolus : ('M',x,y) ('L',x,y) ('C',…) ('Z',)."""
    tokens = _TOKEN.findall(d)
    i, command = 0, None
    x = y = sx = sy = 0.0
    last_c2 = None
    while i < len(tokens):
        if tokens[i].isalpha():
            command = tokens[i]
            i += 1
        if command is None:
            raise ValueError("chemin SVG invalide")
        upper, relative = command.upper(), command.islower()
        if upper == "Z":
            yield ("Z",)
            x, y, last_c2, command = sx, sy, None, None
            continue
        n = _ARITY[upper]
        v = [float(t) for t in tokens[i : i + n]]
        if len(v) != n:
            raise ValueError("chemin SVG tronqué")
        i += n
        ox, oy = (x, y) if relative else (0.0, 0.0)
        c2 = None
        if upper == "M":
            x, y = v[0] + ox, v[1] + oy
            sx, sy = x, y
            yield ("M", x, y)
            command = "l" if relative else "L"  # paires suivantes : lignes
        elif upper in "LHV":
            if upper == "L":
                x, y = v[0] + ox, v[1] + oy
            elif upper == "H":
                x = v[0] + ox
            else:
                y = v[0] + oy
            yield ("L", x, y)
        else:
            if upper == "C":
                p1, p2 = (v[0] + ox, v[1] + oy), (v[2] + ox, v[3] + oy)
                end, c2 = (v[4] + ox, v[5] + oy), p2
            elif upper == "S":
                p1 = (2 * x - last_c2[0], 2 * y - last_c2[1]) if last_c2 else (x, y)
                p2 = (v[0] + ox, v[1] + oy)
                end, c2 = (v[2] + ox, v[3] + oy), p2
            else:  # Q : conversion exacte en cubique
                q = (v[0] + ox, v[1] + oy)
                end = (v[2] + ox, v[3] + oy)
                p1 = (x + 2 / 3 * (q[0] - x), y + 2 / 3 * (q[1] - y))
                p2 = (end[0] + 2 / 3 * (q[0] - end[0]), end[1] + 2 / 3 * (q[1] - end[1]))
            yield ("C", *p1, *p2, *end)
            x, y = end
        last_c2 = c2


def to_pdf(svg: str) -> bytes:
    """Convertit le SVG produit par vtracer (chemins pleins) en PDF vectoriel."""
    root = dict(_ATTR.findall(re.search(r"<svg\b([^>]*)>", svg).group(1)))
    width, height = float(root["width"]), float(root["height"])
    view = [float(v) for v in root.get("viewBox", f"0 0 {width} {height}").split()]
    out = io.BytesIO()
    pdf = canvas.Canvas(out, pagesize=(width, height))
    pdf.translate(0, height)
    pdf.scale(width / view[2], -height / view[3])  # repère SVG : y vers le bas
    for match in _PATH.finditer(svg):
        attrs = dict(_ATTR.findall(match.group(1)))
        fill = attrs.get("fill", "#000000")
        if fill == "none":
            continue
        shift = re.match(r"translate\(([-\d.]+)[ ,]+([-\d.]+)\)", attrs.get("transform", ""))
        dx, dy = (float(shift.group(1)), float(shift.group(2))) if shift else (0.0, 0.0)
        path = pdf.beginPath()
        for segment in path_segments(attrs.get("d", "")):
            kind, c = segment[0], segment[1:]
            points = [v + (dx if i % 2 == 0 else dy) for i, v in enumerate(c)]
            if kind == "M":
                path.moveTo(*points)
            elif kind == "L":
                path.lineTo(*points)
            elif kind == "C":
                path.curveTo(*points)
            else:
                path.close()
        pdf.setFillColorRGB(*(int(fill[i : i + 2], 16) / 255 for i in (1, 3, 5)))
        pdf.drawPath(path, stroke=0, fill=1, fillMode=1)  # règle « nonzero » comme en SVG
    pdf.showPage()
    pdf.save()
    return out.getvalue()
