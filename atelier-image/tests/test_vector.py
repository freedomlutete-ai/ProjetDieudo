import io

import cv2
import numpy as np
import pypdfium2
import pytest
from PIL import Image

from backend import vector_pipeline as vp


def logo(alpha=False):
    img = np.zeros((300, 400, 4), np.uint8)
    if not alpha:
        img[:] = 255
    cv2.circle(img, (130, 150), 90, (200, 30, 30, 255), -1)
    cv2.circle(img, (130, 150), 40, (255, 255, 255, 255), -1)
    cv2.rectangle(img, (250, 60), (370, 240), (20, 60, 190, 255), -1)
    return Image.fromarray(img, "RGBA")


def rgb_on_white(png: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(png)).convert("RGBA")
    base = Image.new("RGBA", img.size, "white")
    return np.array(Image.alpha_composite(base, img).convert("RGB")).astype(float)


@pytest.mark.parametrize("preset", list(vp.PRESETS))
def test_every_preset_produces_svg_png_pdf(preset):
    svg, stats = vp.vectorize(logo(), {"preset": preset})
    assert stats["paths"] >= 1 and stats["bytes"] == len(svg.encode())
    png = vp.render_png(svg, 400, 300, 2)
    assert Image.open(io.BytesIO(png)).size == (800, 600)
    assert vp.to_pdf(svg).startswith(b"%PDF")


def test_pdf_matches_svg_rendering():
    svg, _ = vp.vectorize(logo(), {"preset": "logo"})
    page = pypdfium2.PdfDocument(vp.to_pdf(svg))[0]
    assert page.get_size() == (400, 300)
    pdf = np.array(page.render(scale=1).to_pil().convert("RGB")).astype(float)
    assert np.abs(pdf - rgb_on_white(vp.render_png(svg, 400, 300, 1))).mean() < 3
    assert b"/Subtype /Image" not in vp.to_pdf(svg)  # réellement vectoriel


def test_render_is_close_to_source_and_keeps_transparency():
    source = logo(alpha=True)
    svg, _ = vp.vectorize(source, {"preset": "logo"})
    png = vp.render_png(svg, 400, 300, 1)
    assert Image.open(io.BytesIO(png)).getpixel((5, 5))[3] == 0
    buffer = io.BytesIO()
    source.save(buffer, "PNG")
    assert np.abs(rgb_on_white(png) - rgb_on_white(buffer.getvalue())).mean() < 4


def test_path_parser_handles_relative_commands():
    segments = list(vp.path_segments("M10,10l5,0h5v.5c1,1,2,2,3,3s1,1,2,2Z"))
    assert segments[0] == ("M", 10, 10) and segments[2] == ("L", 20, 10) and segments[3] == ("L", 20, 10.5)
    assert segments[4] == ("C", 21, 11.5, 22, 12.5, 23, 13.5)
    assert segments[5] == ("C", 24, 14.5, 24, 14.5, 25, 15.5)
    assert segments[-1] == ("Z",)


def test_small_coloured_detail_survives_quantisation():
    """Régression : un petit texte bleu ne doit pas être absorbé par le rouge voisin."""
    img = np.full((400, 600, 3), 255, np.uint8)
    cv2.circle(img, (180, 200), 130, (200, 40, 40), -1)
    cv2.rectangle(img, (400, 195), (460, 205), (25, 60, 150), -1)  # 0,25 % de l'image
    svg, stats = vp.vectorize(Image.fromarray(img), {"preset": "logo"})
    pixel = rgb_on_white(vp.render_png(svg, 600, 400, 1))[200, 430]
    assert np.abs(pixel - (25, 60, 150)).max() < 30
    assert stats["colors"] <= 4
