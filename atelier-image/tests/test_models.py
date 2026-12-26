"""Chaîne ONNX vérifiée avec de petits modèles de synthèse (aucun poids à télécharger)."""

import numpy as np
import onnx
import pytest
from onnx import TensorProto, helper

from backend import config, faces
from backend import models_manager as mm
from backend import photo_pipeline as pp


def save_model(path, nodes, in_shape, out_shape, initializers=()):
    graph = helper.make_graph(
        nodes, "g",
        [helper.make_tensor_value_info("x", TensorProto.FLOAT, in_shape)],
        [helper.make_tensor_value_info("y", TensorProto.FLOAT, out_shape)],
        list(initializers),
    )
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 9
    path.parent.mkdir(parents=True, exist_ok=True)
    onnx.save(model, path)


def upscale_model(path, scale=4, side="h"):
    scales = helper.make_tensor("s", TensorProto.FLOAT, [4], [1, 1, scale, scale])
    node = helper.make_node("Resize", ["x", "", "s"], ["y"], mode="nearest", nearest_mode="floor",
                            coordinate_transformation_mode="asymmetric")
    size = [1, 3, side, side] if isinstance(side, int) else [1, 3, "h", "w"]
    save_model(path, [node], size, None, [scales])


@pytest.fixture
def models_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MODELS_DIR", tmp_path)
    mm._upscaler_for.cache_clear()
    return tmp_path


@pytest.mark.parametrize("side", ["dynamic", 64])
def test_onnx_upscaler_dynamic_and_fixed(models_dir, side):
    upscale_model(models_dir / "upscale" / "x4.onnx", side=side)
    img = np.random.default_rng(0).integers(0, 255, (90, 70, 3), np.uint8)
    out, engine = pp.upscale(img, 4)
    assert "x4.onnx" in engine
    assert np.abs(out.astype(int) - img.repeat(4, 0).repeat(4, 1)).max() <= 1
    assert pp.upscale(img, 2)[0].shape == (180, 140, 3)


def test_corrupt_model_falls_back(models_dir):
    (models_dir / "upscale").mkdir()
    (models_dir / "upscale" / "broken.onnx").write_bytes(b"pas un modele")
    out, engine = pp.upscale(np.zeros((20, 20, 3), np.uint8), 2)
    assert out.shape == (40, 40, 3) and "interne" in engine
    assert mm.status()["models"]["upscale"]["error"]


def test_face_model_is_aligned_and_mixed(models_dir):
    negate = helper.make_node("Neg", ["x"], ["y"])  # inverse les couleurs : effet visible
    save_model(models_dir / "face" / "neg.onnx", [negate], [1, 3, 512, 512], [1, 3, 512, 512])
    img = np.full((600, 600, 3), 50, np.uint8)
    landmarks = faces.FFHQ_TEMPLATE * 0.5 + 150  # visage de 256 px placé en (150, 150)
    face = faces.Face((150, 150, 256, 256), landmarks)
    full, engine = faces.restore(img, [face], 1.0)
    half, _ = faces.restore(img, [face], 0.5)
    assert engine == "modèle IA"
    assert full[280, 280, 0] == pytest.approx(205, abs=2)
    assert half[280, 280, 0] == pytest.approx(128, abs=2)
    assert full[20, 20, 0] == 50  # hors du visage : intact
