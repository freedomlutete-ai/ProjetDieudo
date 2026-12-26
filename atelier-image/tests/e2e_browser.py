"""Parcours complet de l'interface dans un navigateur.

    pip install playwright && playwright install chromium
    python -m backend.main            (dans un autre terminal)
    python tests/e2e_browser.py photo.jpg logo.png [dossier_captures]
"""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8765"
photo, logo = sys.argv[1], sys.argv[2]
shots = Path(sys.argv[3] if len(sys.argv) > 3 else ".")
failures = []


def check(name, ok, detail=""):
    print(f"{'OK  ' if ok else 'FAIL'} {name} {detail}")
    if not ok:
        failures.append(name)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900}, accept_downloads=True,
                            bypass_csp=True)  # la CSP interdit eval, dont les attentes du test ont besoin
    page.set_default_timeout(60_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.goto(BASE)

    def download(label):
        with page.expect_download() as info:
            page.get_by_text(label, exact=True).click()
        return Path(info.value.path()).read_bytes(), info.value.suggested_filename

    page.set_input_files("#files", [photo, logo])
    page.locator("#queue li").nth(1).wait_for()
    check("deux images dans la file", page.locator("#queue li").count() == 2)
    page.locator("#analysis", has_text="Détecté").wait_for()
    check("détection automatique affichée", True, page.inner_text("#analysis"))

    box = page.locator("#source").bounding_box()
    page.mouse.move(box["x"] + box["width"] * 0.1, box["y"] + box["height"] * 0.1)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.9, box["y"] + box["height"] * 0.9)
    page.mouse.up()
    check("recadrage tracé", page.locator("#crop-box").is_visible())
    page.click("#crop-reset")
    check("recadrage annulé", not page.locator("#crop-box").is_visible())

    page.click("#run")
    page.locator("#result").wait_for()
    check("restauration terminée", "Sortie" in page.inner_text("#report"), page.inner_text("#report").split("\n")[0])
    check("curseur avant/après affiché", page.locator("#view-slider").is_visible())
    page.wait_for_function("document.querySelector('#after').naturalWidth > 0 && document.querySelector('#before').naturalWidth > 0")
    page.fill("#split", "30")
    check("curseur appliqué", "70%" in page.get_attribute("#before", "style"))
    after = page.locator("#after").bounding_box()
    page.mouse.move(after["x"] + after["width"] * 0.6, after["y"] + after["height"] * 0.35)
    painted = "c => c.getContext('2d').getImageData(180,180,1,1).data[3] > 0"
    for zoom in ("2", "4", "8"):
        page.select_option("#zoom", zoom)
        check(f"loupes synchronisées ×{zoom}", page.eval_on_selector("#loupe-before", painted)
              and page.eval_on_selector("#loupe-after", painted))
    page.screenshot(path=str(shots / "ui-photo.png"), full_page=True)
    page.click("[data-view=side]")
    check("mode côte à côte", page.locator("#view-side").is_visible())
    for ext, magic in (("png", b"\x89PNG"), ("jpg", b"\xff\xd8"), ("tiff", b"II*\x00")):
        data, name = download(f"Télécharger .{ext}")
        check(f"export .{ext}", data.startswith(magic), name)

    page.click("#run-all")
    page.wait_for_function("[...document.querySelectorAll('#queue li')].every(li => li.innerText.includes('Terminé'))")
    check("traitement par lot", True)
    page.locator("#queue li").nth(0).click()
    data, _ = download("Tout en ZIP (2)")
    check("export ZIP", data.startswith(b"PK"))

    page.click("#tab-vector")
    page.locator("#queue li").nth(1).click()
    page.click("#run")
    page.locator("#report", has_text="tracés").wait_for()
    check("vectorisation terminée", True, page.inner_text("#report"))
    page.screenshot(path=str(shots / "ui-vector.png"), full_page=True)
    for ext, magic in (("svg", b"<?xml"), ("pdf", b"%PDF"), ("png", b"\x89PNG")):
        data, name = download(f"Télécharger .{ext}")
        check(f"export vectoriel .{ext}", data.startswith(magic), name)

    page.set_viewport_size({"width": 390, "height": 844})
    overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    check("pas de débordement sur écran étroit", overflow <= 0, f"({overflow}px)")
    check("aucune erreur JavaScript", not errors, str(errors[:3]))
    browser.close()

sys.exit(1 if failures else 0)
