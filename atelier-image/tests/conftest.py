import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def scene() -> np.ndarray:
    """Image de synthèse : dégradé, formes nettes et un peu de bruit."""
    h, w = 120, 160
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = np.linspace(40, 210, w, dtype=np.uint8)[None, :, None]
    cv2.circle(img, (50, 60), 30, (190, 40, 40), -1)
    cv2.rectangle(img, (95, 30), (140, 90), (30, 90, 180), -1)
    noise = np.random.default_rng(1).normal(0, 6, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)
