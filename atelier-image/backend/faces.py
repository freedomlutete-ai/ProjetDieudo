"""Détection des visages (YuNet, repli Haar) et restauration avec mixage."""

from dataclasses import dataclass

import cv2
import numpy as np

from . import models_manager as mm

# Points de référence FFHQ 512×512 (facexlib, face_restoration_helper.py).
FFHQ_TEMPLATE = np.array(
    [[192.98138, 239.94708], [318.90277, 240.1936], [256.63416, 314.01935],
     [201.26117, 371.41043], [313.08905, 371.15118]],
    np.float32,
)
DETECT_SIDE = 1024
MAX_FACES = 30


@dataclass
class Face:
    box: tuple[int, int, int, int]  # x, y, largeur, hauteur
    landmarks: np.ndarray | None  # 5×2, ou None avec le détecteur de repli

    def scaled(self, factor: int) -> "Face":
        points = None if self.landmarks is None else self.landmarks * factor
        return Face(tuple(v * factor for v in self.box), points)


def detect(rgb: np.ndarray) -> tuple[list[Face], str]:
    h, w = rgb.shape[:2]
    ratio = min(1.0, DETECT_SIDE / max(h, w))
    small = cv2.resize(rgb, (max(1, round(w * ratio)), max(1, round(h * ratio))),
                       interpolation=cv2.INTER_AREA)
    path = mm.find_model("detect")
    if path is not None:
        try:
            return _yunet(small, path, ratio), "yunet"
        except cv2.error:
            pass
    return _haar(small, ratio), "haar"


def _yunet(small, path, ratio) -> list[Face]:
    buffer = np.frombuffer(path.read_bytes(), np.uint8)
    detector = cv2.FaceDetectorYN.create(
        "onnx", buffer, np.empty(0, np.uint8), (small.shape[1], small.shape[0]), 0.7, 0.3, MAX_FACES
    )
    _, found = detector.detect(cv2.cvtColor(small, cv2.COLOR_RGB2BGR))
    faces = []
    for row in found if found is not None else []:
        box = tuple(int(round(v / ratio)) for v in row[:4])
        faces.append(Face(box, row[4:14].reshape(5, 2).astype(np.float32) / ratio))
    return faces


def _haar(small, ratio) -> list[Face]:
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    if cascade.empty():
        return []
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))
    found = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(40, 40))
    return [Face(tuple(int(round(v / ratio)) for v in box), None) for box in list(found)[:MAX_FACES]]


def restore(rgb: np.ndarray, faces: list[Face], mix: float,
            source: np.ndarray | None = None) -> tuple[np.ndarray, str]:
    """Restaure chaque visage ; `mix` (0..1) dose le résultat contre `rgb`.

    `source` : image avant agrandissement, lue par le modèle à la place de `rgb`."""
    if not faces or mix <= 0:
        return rgb, "aucune"
    model = mm.face_restorer()
    out, used_model = rgb.copy(), False
    for face in faces:
        if model is not None and face.landmarks is not None:
            used_model |= _restore_aligned(out, face.landmarks, model, mix,
                                           rgb if source is None else source)
        else:
            _enhance_box(out, face.box, mix)
    return out, "modèle IA" if used_model else "renforcement classique (sans modèle IA)"


def _restore_aligned(image, landmarks, model, mix, source) -> bool:
    matrix, _ = cv2.estimateAffinePartial2D(landmarks, FFHQ_TEMPLATE, method=cv2.LMEDS)
    if matrix is None:
        return False
    scale = image.shape[0] // source.shape[0]
    from_source = matrix.copy()
    from_source[:, 2] += matrix[:, :2].sum(1) * (scale - 1) / 2  # centres de pixels
    from_source[:, :2] *= scale
    aligned = cv2.warpAffine(source, from_source, (512, 512), flags=cv2.INTER_LANCZOS4,
                             borderMode=cv2.BORDER_REFLECT_101)
    restored = model(aligned)
    mask = np.zeros((512, 512), np.float32)
    mask[32:-32, 32:-32] = 1.0
    mask = cv2.GaussianBlur(mask, (0, 0), 14)

    inverse = cv2.invertAffineTransform(matrix)
    corners = cv2.transform(np.array([[[0, 0], [512, 0], [512, 512], [0, 512]]], np.float32), inverse)[0]
    h, w = image.shape[:2]
    x0, y0 = np.maximum(np.floor(corners.min(0)).astype(int), 0)
    x1, y1 = np.minimum(np.ceil(corners.max(0)).astype(int), [w, h])
    if x1 <= x0 or y1 <= y0:
        return False
    local = inverse.copy()
    local[:, 2] -= (x0, y0)
    size = (int(x1 - x0), int(y1 - y0))
    back = cv2.warpAffine(restored, local, size, flags=cv2.INTER_LANCZOS4)
    weight = cv2.warpAffine(mask, local, size)[..., None] * mix
    region = image[y0:y1, x0:x1]
    region[:] = np.clip(region * (1 - weight) + back * weight + 0.5, 0, 255).astype(np.uint8)
    return True


def _enhance_box(image, box, mix) -> None:
    """Repli sans IA : micro-contraste et netteté doux, fondus dans une ellipse."""
    x, y, bw, bh = box
    h, w = image.shape[:2]
    x0, y0 = max(0, x - bw // 8), max(0, y - bh // 8)
    x1, y1 = min(w, x + bw + bw // 8), min(h, y + bh + bh // 8)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return
    region = image[y0:y1, x0:x1]
    lab = cv2.cvtColor(region, cv2.COLOR_RGB2LAB)
    light = lab[:, :, 0].astype(np.float32)
    sigma = max(1.0, (x1 - x0) / 220)
    detail = light - cv2.GaussianBlur(light, (0, 0), sigma)
    lab[:, :, 0] = np.clip(light + 0.7 * detail, 0, 255).astype(np.uint8)
    enhanced = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    mask = np.zeros(region.shape[:2], np.float32)
    center = ((x1 - x0) // 2, (y1 - y0) // 2)
    cv2.ellipse(mask, center, (int(center[0] * 0.85), int(center[1] * 0.9)), 0, 0, 360, 1.0, -1)
    weight = cv2.GaussianBlur(mask, (0, 0), max(1.0, (x1 - x0) / 25))[..., None] * mix
    region[:] = np.clip(region * (1 - weight) + enhanced * weight + 0.5, 0, 255).astype(np.uint8)
