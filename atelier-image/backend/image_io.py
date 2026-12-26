"""Lecture et écriture d'images avec Pillow (gère les chemins Windows accentués)."""

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps

from . import config

ALLOWED_FORMATS = {"PNG", "JPEG", "WEBP", "BMP", "TIFF", "MPO"}
Image.MAX_IMAGE_PIXELS = config.MAX_INPUT_PIXELS


class ImageError(ValueError):
    """Image refusée : le message est destiné à l'utilisateur."""


def load_upload(data: bytes) -> Image.Image:
    """Valide puis décode un fichier envoyé. Retourne une image RGB ou RGBA orientée."""
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise ImageError("Fichier trop volumineux.")
    try:
        img = Image.open(io.BytesIO(data))
        if img.format not in ALLOWED_FORMATS:
            raise ImageError("Format non pris en charge (PNG, JPEG, WebP, BMP, TIFF).")
        if img.width * img.height > config.MAX_INPUT_PIXELS:
            raise ImageError(
                f"Image de {img.width}×{img.height} : au-delà de la limite de "
                f"{config.MAX_INPUT_PIXELS // 1_000_000} mégapixels."
            )
        img.load()
    except ImageError:
        raise
    except Image.DecompressionBombError as exc:
        raise ImageError("Image trop grande (protection mémoire).") from exc
    except Exception as exc:
        raise ImageError("Fichier illisible ou corrompu.") from exc
    img = ImageOps.exif_transpose(img)
    return _to_srgb(img)


def _to_srgb(img: Image.Image) -> Image.Image:
    has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
    profile = img.info.get("icc_profile")
    if img.mode in ("I;16", "I;16B", "I"):
        arr = np.asarray(img, dtype=np.float64)
        top = 65535.0 if arr.max() > 255 else 255.0
        img = Image.fromarray((arr / top * 255).clip(0, 255).astype(np.uint8), "L")
    if profile and img.mode in ("RGB", "CMYK"):
        try:
            img = ImageCms.profileToProfile(
                img,
                ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                ImageCms.createProfile("sRGB"),
                outputMode="RGB",
            )
        except Exception:
            pass  # profil invalide : on garde les valeurs telles quelles
    return img.convert("RGBA" if has_alpha else "RGB")


def split_alpha(img: Image.Image) -> tuple[np.ndarray, np.ndarray | None]:
    arr = np.array(img)
    if arr.shape[2] == 4:
        return arr[:, :, :3].copy(), arr[:, :, 3].copy()
    return arr, None


def merge_alpha(rgb: np.ndarray, alpha: np.ndarray | None) -> Image.Image:
    if alpha is None:
        return Image.fromarray(rgb, "RGB")
    return Image.fromarray(np.dstack([rgb, alpha]), "RGBA")


def export_bytes(path: Path, fmt: str, quality: int = 92) -> bytes:
    """Convertit le PNG maître vers le format demandé."""
    if fmt == "png":
        return path.read_bytes()
    img = Image.open(path)
    img.load()
    out = io.BytesIO()
    if fmt == "jpg":
        if img.mode == "RGBA":
            background = Image.new("RGB", img.size, "white")
            background.paste(img, mask=img.getchannel("A"))
            img = background
        img.save(out, "JPEG", quality=int(np.clip(quality, 50, 100)), subsampling=0, optimize=True)
    elif fmt == "tiff":
        img.save(out, "TIFF", compression="tiff_adobe_deflate")
    else:
        raise ImageError("Format d'export inconnu.")
    return out.getvalue()
