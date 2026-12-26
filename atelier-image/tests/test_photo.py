import cv2
import numpy as np
import pytest

from backend import config, faces, geometry
from backend import models_manager as mm
from backend import photo_pipeline as pp


def psnr(a, b):
    return cv2.PSNR(a.astype(np.uint8), b.astype(np.uint8))


def clean_reference():
    img = np.full((128, 128, 3), 90, np.uint8)
    cv2.circle(img, (64, 64), 40, (200, 160, 120), -1)
    cv2.rectangle(img, (10, 10), (40, 50), (40, 120, 200), -1)
    return img


def test_denoise_gets_closer_to_clean_image():
    clean = clean_reference()
    noisy = np.clip(clean + np.random.default_rng(0).normal(0, 15, clean.shape), 0, 255).astype(np.uint8)
    assert psnr(pp.denoise(noisy, 0.8), clean) > psnr(noisy, clean) + 3


def test_noise_estimate_follows_real_noise():
    flat = np.full((200, 200), 128, np.uint8)
    noisy = np.clip(flat + np.random.default_rng(0).normal(0, 10, flat.shape), 0, 255).astype(np.uint8)
    assert pp.noise_sigma(flat) < 0.5
    assert 6 < pp.noise_sigma(noisy) < 13


def test_jpeg_blocks_are_detected_and_reduced():
    ramp = np.dstack([np.tile(np.linspace(0, 255, 256, dtype=np.uint8), (256, 1))] * 3)
    _, encoded = cv2.imencode(".jpg", ramp, [cv2.IMWRITE_JPEG_QUALITY, 8])
    damaged = cv2.imdecode(encoded, cv2.IMREAD_COLOR)
    before = pp.blockiness(cv2.cvtColor(damaged, cv2.COLOR_BGR2GRAY))
    after = pp.blockiness(cv2.cvtColor(pp.deblock(damaged, 1.0), cv2.COLOR_BGR2GRAY))
    assert before > 1.35 and after < before


def test_deblur_sharpens_without_halos():
    step = np.zeros((64, 64, 3), np.uint8) + 60
    step[:, 32:] = 190
    blurred = cv2.GaussianBlur(step, (0, 0), 1.4)
    result = pp.deblur(blurred, 0.8)
    assert np.abs(np.diff(result[32, :, 0].astype(int))).max() > np.abs(np.diff(blurred[32, :, 0].astype(int))).max()
    assert result.min() >= 56 and result.max() <= 194  # pas de dépassement clair ni sombre


@pytest.mark.parametrize("scale", [2, 4])
def test_classic_upscale_beats_bicubic(scale):
    original = clean_reference()
    small = cv2.resize(original, None, fx=1 / scale, fy=1 / scale, interpolation=cv2.INTER_AREA)
    ours = pp.classic_upscale(small, scale)
    bicubic = cv2.resize(small, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    assert ours.shape == original.shape
    assert psnr(ours, original) > psnr(bicubic, original)


@pytest.mark.parametrize("size", [(37, 53), (256, 256), (300, 517)])
def test_tiling_has_no_seam(size):
    img = np.random.default_rng(2).integers(0, 255, (*size, 3), np.uint8)
    nearest = lambda t: t.repeat(2, 0).repeat(2, 1)
    out = mm.process_tiled(img, nearest, 2, 2, tile=64, pad=8)
    assert np.array_equal(out, nearest(img))


def test_output_size_is_bounded(monkeypatch):
    monkeypatch.setattr(config, "MAX_OUTPUT_PIXELS", 1_000_000)
    assert pp.safe_scale(200, 200, 4) == 4
    assert pp.safe_scale(400, 400, 4) == 2
    assert pp.safe_scale(2000, 2000, 4) == 1


def test_archive_keeps_its_tint():
    sepia = np.dstack([np.tile(np.linspace(60, 220, 200), (100, 1)) * k for k in (1.0, 0.86, 0.66)]).astype(np.uint8)
    assert pp.analyze(sepia)["type"] == "archive"
    out = pp.color_correct(sepia, 1.0, keep_tint=True)
    assert out[..., 0].mean() > out[..., 2].mean() + 25


def test_full_chain(scene):
    out, report = pp.restore_photo(scene, {"type": "scene", "scale": 2})
    assert out.shape == (240, 320, 3) and out.dtype == np.uint8
    assert any("agrandissement" in s for s in report["steps"])


def test_face_mix_zero_leaves_image_untouched(scene):
    face = faces.Face((20, 20, 60, 70), None)
    same, _ = faces.restore(scene, [face], 0.0)
    assert np.array_equal(same, scene)
    changed, engine = faces.restore(scene, [face], 1.0)
    assert not np.array_equal(changed, scene) and "classique" in engine or mm.find_model("face")


def test_no_automatic_sharpening_before_ai_upscale(scene, monkeypatch):
    """La netteté avant un modèle IA déforme les visages ; un réglage explicite reste respecté."""
    monkeypatch.setattr(mm, "upscaler", lambda: object())
    monkeypatch.setattr(pp, "upscale", lambda rgb, s, progress=None: (rgb.repeat(s, 0).repeat(s, 1), "test"))

    def sharpened(**options):
        return any("netteté" in s for s in pp.restore_photo(scene, {"type": "scene", "face": 0, **options})[1]["steps"])

    assert not sharpened(scale=4)
    assert sharpened(scale=4, deblur=0.4)
    assert sharpened(scale=1)


def test_face_model_reads_source_and_stays_aligned(monkeypatch):
    source = cv2.GaussianBlur(np.random.default_rng(3).integers(0, 255, (80, 80, 3), np.uint8), (0, 0), 3)
    enlarged = cv2.resize(source, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    monkeypatch.setattr(mm, "face_restorer", lambda: lambda face: face)
    face = faces.Face((80, 80, 160, 160), faces.FFHQ_TEMPLATE * 0.5 + 32)
    out, _ = faces.restore(np.zeros_like(enlarged), [face], 1.0, source)
    centre = np.s_[120:200, 120:200]
    assert psnr(out[centre], enlarged[centre]) > 35  # contenu de la source, sans décalage


def test_deskew_suggestion_corrects_rotation():
    page = np.full((600, 600, 3), 255, np.uint8)
    for y in range(120, 500, 60):
        cv2.line(page, (80, y), (520, y), (0, 0, 0), 3)
    tilt = cv2.getRotationMatrix2D((300, 300), -4, 1)  # incliné de 4° dans le sens horaire
    tilted = cv2.warpAffine(page, tilt, (600, 600), borderValue=(255, 255, 255))
    assert geometry.suggest_angle(tilted) == pytest.approx(4, abs=0.6)


def test_colour_scene_is_not_taken_for_archive(scene):
    assert pp.analyze(scene)["monochrome"] is False
