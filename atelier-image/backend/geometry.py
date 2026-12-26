"""Rotation, redressement et recadrage, appliqués avant tout traitement."""

import cv2
import numpy as np
from PIL import Image


def suggest_angle(rgb: np.ndarray) -> float:
    """Angle (degrés, sens antihoraire pour Pillow) qui redresse les lignes dominantes."""
    ratio = min(1.0, 1000 / max(rgb.shape[:2]))
    small = cv2.resize(rgb, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
    edges = cv2.Canny(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), 50, 150)
    lines = cv2.HoughLinesP(edges, 1, np.pi / 360, 80,
                            minLineLength=min(small.shape[:2]) // 4, maxLineGap=8)
    if lines is None:
        return 0.0
    angles, weights = [], []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
        angle = (angle + 45) % 90 - 45  # horizontales et verticales ensemble
        if abs(angle) <= 15:
            angles.append(angle)
            weights.append(np.hypot(x2 - x1, y2 - y1))
    if not angles:
        return 0.0
    order = np.argsort(angles)
    cumulative = np.cumsum(np.array(weights)[order])
    median = np.array(angles)[order][np.searchsorted(cumulative, cumulative[-1] / 2)]
    return round(float(median), 2)


def apply(img: Image.Image, geometry: dict) -> Image.Image:
    """geometry = {quarter: 0..3, angle: -45..45, crop: [x, y, l, h] en fractions}."""
    quarter = int(geometry.get("quarter") or 0) % 4
    if quarter:
        img = img.transpose([None, Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_180,
                             Image.Transpose.ROTATE_90][quarter])
    angle = float(np.clip(geometry.get("angle") or 0.0, -45, 45))
    if abs(angle) > 0.05:
        fill = (255, 255, 255, 0) if img.mode == "RGBA" else (255, 255, 255)
        img = img.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill)
    crop = geometry.get("crop")
    if crop and len(crop) == 4:
        x, y, w, h = (float(np.clip(v, 0, 1)) for v in crop)
        box = (round(x * img.width), round(y * img.height),
               round(min(1, x + w) * img.width), round(min(1, y + h) * img.height))
        if box[2] - box[0] >= 8 and box[3] - box[1] >= 8:
            img = img.crop(box)
    return img
