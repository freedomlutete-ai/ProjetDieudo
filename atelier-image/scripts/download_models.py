"""Télécharge les modèles optionnels et vérifie leur empreinte SHA-256.

    python scripts/download_models.py            Real-ESRGAN rapide (5 Mo) + GFPGAN (170 Mo)
    python scripts/download_models.py --detail   Real-ESRGAN x4plus (34 Mo) à la place du rapide

Source : dépôt tiers https://huggingface.co/openpixels-app/browser-models, figé sur
un commit. Licences : Real-ESRGAN BSD-3 ; GFPGAN Apache-2.0 avec des composants non
commerciaux (voir LICENSES/GFPGAN.txt dans ce dépôt).
"""

import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

MODELS = Path(__file__).resolve().parent.parent / "models"
BASE = ("https://huggingface.co/openpixels-app/browser-models/resolve/"
        "ec1d34d7c217d83d825ccaa653a17d6c0dd8339b/")
FAST = ("upscale", "realesr_general_x4v3.onnx",
        "0e121299bf9b23a764d3f9e2120d0d0727d5ac5032e03a46cb78d28bcc7c6872")
DETAIL = ("upscale", "realesrgan_x4plus_w16.onnx",
          "29fbb9bc95708f9f63966804a389be77fe060dbdda882402bd1592a10908d364")
FACE = ("face", "gfpgan_1.4_w16.onnx",
        "008e67bccdcbdb611273f106dca6f88703cd02884b3ac35dbb8b3785c99a2831")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(kind: str, name: str, expected: str) -> None:
    target = MODELS / kind / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and sha256(target) == expected:
        print(f"déjà présent : {kind}/{name}")
        return
    print(f"téléchargement : {name} …", flush=True)
    partial = target.with_suffix(".part")
    urllib.request.urlretrieve(BASE + name, partial)
    if sha256(partial) != expected:
        partial.unlink()
        sys.exit(f"Empreinte incorrecte pour {name} : fichier supprimé.")
    partial.replace(target)
    print(f"vérifié : {kind}/{name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--detail", action="store_true", help="modèle d'agrandissement plus lourd")
    wanted, other = (DETAIL, FAST) if parser.parse_args().detail else (FAST, DETAIL)
    fetch(*wanted)
    fetch(*FACE)
    unused = MODELS / other[0] / other[1]
    if unused.exists():  # un seul modèle actif par dossier
        unused.replace(unused.with_suffix(".inactif"))
    print("Terminé. Redémarrez l'application.")


if __name__ == "__main__":
    main()
