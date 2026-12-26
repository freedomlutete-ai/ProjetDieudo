# Atelier Image

Application web **locale** pour Windows 11 : vectorisation (SVG / PDF / PNG) et restauration de photos.
Rien n'est envoyé sur Internet : le serveur n'écoute que sur `127.0.0.1`.

## Installer sous Windows (avec raccourci sur le bureau)

Installer Python 3.11 ou plus récent, puis double-cliquer sur **`installer.bat`** (`installer.bat dml` pour un GPU). Il installe les dépendances, propose les modèles d'IA, lance les vérifications, écrit `rapport-installation.txt` et crée le raccourci « Atelier Image ».

## Lancer sous Windows

1. Installer **Python 3.11 ou plus récent** (64 bits) depuis python.org.
2. Double-cliquer sur `run.bat`. La première fois, il crée l'environnement et installe les dépendances (Internet requis), puis ouvre `http://127.0.0.1:8765`.

GPU AMD, Intel ou NVIDIA : `run.bat dml` (environnement séparé avec `onnxruntime-directml`).

> Testé sous Linux et sous Windows 11 (Python 3.11), en mode processeur et DirectML (Radeon RX 6800 : photo de 640×418 avec 5 visages, ×4, 1,5 s contre 9,4 s sur le processeur).

Lancement manuel (tous systèmes) :

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS : source .venv/bin/activate
pip install -r requirements.txt
python -m backend.main
```

## Utilisation

- **Labo Photo** : déposer une ou plusieurs photos, laisser la détection automatique ou choisir le type, choisir ×1, ×2 ou ×4, puis « Traiter l'image » ou « Traiter toute la file ».
- **Vectorisation** : presets Logo, Illustration, Trait / signature, Effet affiche. Le nombre de couleurs et le filtre des taches sont réglables.
- **Recadrage** : tracer un rectangle sur l'aperçu ; pivoter de 90° ou redresser (automatique ou curseur).
- **Contrôle** : curseur avant/après, côte à côte, loupes synchronisées ×2 / ×4 / ×8.
- **Exports** : photos en PNG, JPG (qualité réglable), TIFF ; graphiques en SVG, PDF vectoriel, PNG HD ; ZIP pour un lot.

## Modèles optionnels

Sans aucun modèle à ajouter, tout fonctionne avec les traitements internes. La détection de visages **YuNet** est fournie (`models/detect/`, licence MIT, [OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)).

| Dossier | Rôle | Format attendu |
|---|---|---|
| `models/upscale/` | super-résolution (Real-ESRGAN ou équivalent) | ONNX, entrée `1×3×H×W` RGB 0..1, sortie agrandie ; facteur détecté automatiquement |
| `models/face/` | restauration de visages (GFPGAN, CodeFormer) | ONNX, visage aligné `1×3×512×512` RGB -1..1, sortie identique |

Le premier fichier `.onnx` de chaque dossier (ordre alphabétique) est utilisé. Redémarrer après l'ajout. Un modèle illisible ou incompatible est ignoré et le traitement interne prend le relais.

Licences des projets d'origine, à vérifier avant tout usage : [Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN) (BSD-3), [GFPGAN](https://github.com/TencentARC/GFPGAN) (Apache-2.0 avec composants tiers), [CodeFormer](https://github.com/sczhou/CodeFormer) (**usage non commercial**, S-Lab License).

### Installation des modèles testés

```bash
.venv-cpu\Scripts\python scripts\download_models.py            # rapide + visages
.venv-cpu\Scripts\python scripts\download_models.py --detail   # agrandissement plus lourd
```

Les fichiers viennent d'un dépôt **tiers**, [openpixels-app/browser-models](https://huggingface.co/openpixels-app/browser-models), qui documente leur conversion depuis les poids officiels. Le script fige le commit et vérifie les empreintes SHA-256. **GFPGAN** contient des composants à usage non commercial : lire sa licence avant toute exploitation commerciale.

### Ce que les essais ont montré

Mesures sous Linux, 4 cœurs, sans GPU, sur une photo de test de 256×256 dégradée (flou, bruit, JPEG qualité 25, sépia) :

| Configuration | Durée ×4 | Mémoire au pic |
|---|---|---|
| Real-ESRGAN rapide + GFPGAN | 3 s | 1,3 Go |
| Real-ESRGAN x4plus + GFPGAN | 13 s | 2,4 Go |

Visuellement, les modèles rendent les yeux et la bouche bien plus lisibles. En **fidélité mesurée**, ils s'éloignent davantage de l'original : sur une photo nette réduite ×4 puis agrandie, PSNR de 23,5 dB (rapide) et 23,8 dB (x4plus), contre 26,1 dB pour le traitement interne et 25,6 dB en bicubique. Ils dessinent des détails plausibles, qui ne sont pas forcément ceux de l'original. Un seul essai sur une seule image : ce n'est pas un comparatif général.

## Vérifier l'installation et le CPU / GPU

```bash
.venv-cpu\Scripts\python scripts\check_install.py      # ou .venv-dml\...
```

Le script affiche les fournisseurs ONNX disponibles et actifs, les modèles trouvés, puis lance un traitement d'essai. L'en-tête de l'application indique aussi `CPU`, `Dml` ou `CUDA`.

- `ATELIER_PROVIDER` = `auto` (défaut), `cpu`, `dml` ou `cuda`.
- Si le GPU échoue (mémoire, opérateur non pris en charge), le calcul est repris sur le CPU.
- DirectML est en maintenance (« sustained engineering ») selon la [documentation ONNX Runtime](https://onnxruntime.ai/docs/execution-providers/DirectML-ExecutionProvider.html).
- Seuls les modèles ONNX utilisent le GPU ; les traitements internes tournent sur le CPU.

## Limites et mémoire

| Variable | Défaut | Rôle |
|---|---|---|
| `ATELIER_MAX_UPLOAD_MB` | 80 | taille maximale d'un fichier |
| `ATELIER_MAX_INPUT_MP` | 40 | mégapixels acceptés en entrée |
| `ATELIER_MAX_OUTPUT_MP` | 80 | au-delà, le facteur ×4 est abaissé à ×2 puis ×1 |
| `ATELIER_TILE` | 256 | côté des tuiles (réduire si la VRAM manque) |
| `ATELIER_PORT` | 8765 | port local |

Un seul traitement s'exécute à la fois. Mesuré sous Linux sans modèle IA : photo de 12 MP, ×4 demandé et ramené à ×2, 16 s et 2,3 Go de mémoire au pic. Les images envoyées et les résultats sont placés dans un dossier temporaire, effacé à l'arrêt normal du serveur.

**Ce qu'aucun réglage ne fera** : retrouver une information absente. Sur un visage totalement flou ou de quelques pixels, un modèle d'IA dessine un visage plausible, qui peut ne pas ressembler à la personne. Pour des photos de famille, garder l'original, commencer avec un mixage de 40 à 60 % et comparer les yeux à la loupe ×8.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q tests

pip install playwright && playwright install chromium
python -m backend.main                       # dans un premier terminal
python tests/e2e_browser.py photo.jpg logo.png captures/
```

## Structure

```
backend/main.py             API locale et fichiers de l'interface
backend/photo_pipeline.py   analyse et chaîne de restauration
backend/faces.py            détection et restauration des visages
backend/vector_pipeline.py  vtracer, rendu PNG, PDF vectoriel
backend/models_manager.py   modèles ONNX, fournisseurs CPU/GPU, tuilage
backend/geometry.py         rotation, redressement, recadrage
backend/jobs.py             file d'attente et espace de travail temporaire
backend/image_io.py         lecture sûre et exports
frontend/                   interface HTML / CSS / JavaScript sans compilation
```

Ordre de la chaîne photo : teinte (noir et blanc / sépia) → artefacts → débruitage → netteté (omise par défaut avant un agrandissement IA) → agrandissement → visages → couleurs → grain.
