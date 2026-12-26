import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import config
from backend.main import app

client = TestClient(app)


def png_bytes(size=(80, 60), color=(180, 40, 40), fmt="PNG"):
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, fmt)
    return out.getvalue()


def upload(data=None, name="été à Lyon.png"):
    return client.post("/api/images", files={"file": (name, data or png_bytes(), "image/png")})


def run(kind, image_id, **extra):
    job = client.post("/api/jobs", json={"image_id": image_id, "kind": kind, **extra}).json()
    for _ in range(300):
        job = client.get(f"/api/jobs/{job['id']}").json()
        if job["status"] not in ("queued", "running"):
            return job
        time.sleep(0.05)
    raise TimeoutError


def test_photo_flow_and_exports():
    image = upload().json()
    job = run("photo", image["id"], options={"scale": 2, "type": "scene"},
              geometry={"quarter": 1, "crop": [0, 0, 1, 0.5]})
    assert job["status"] == "done", job
    assert (job["report"]["width"], job["report"]["height"]) == (120, 80)
    for fmt, kind in (("png", "PNG"), ("jpg", "JPEG"), ("tiff", "TIFF")):
        response = client.get(f"/api/jobs/{job['id']}/download/{fmt}?quality=80")
        assert Image.open(io.BytesIO(response.content)).format == kind
    assert client.get(f"/api/jobs/{job['id']}/download/svg").status_code == 400
    archive = client.get(f"/api/zip?ids={job['id']},{job['id']}&fmt=jpg")
    assert len(zipfile.ZipFile(io.BytesIO(archive.content)).namelist()) == 2


def test_vector_flow():
    job = run("vector", upload().json()["id"], options={"preset": "illustration"})
    assert job["status"] == "done", job
    assert client.get(f"/api/jobs/{job['id']}/download/svg").text.lstrip().startswith("<?xml")
    assert client.get(f"/api/jobs/{job['id']}/download/pdf").content.startswith(b"%PDF")


def test_analyze_and_preview():
    ident = upload().json()["id"]
    assert client.get(f"/api/images/{ident}/analyze").json()["type"] in ("portrait", "archive", "scene", "compression")
    preview = client.get(f"/api/images/{ident}?quarter=1&max_side=64")
    assert Image.open(io.BytesIO(preview.content)).size == (48, 64)


@pytest.mark.parametrize("data", [b"", b"<svg onload=alert(1)></svg>", b"GIF89a....", b"\x89PNG\r\n\x1a\ncoupe"])
def test_bad_files_are_refused(data):
    response = client.post("/api/images", files={"file": ("x.png", data, "image/png")})
    assert response.status_code == 400


def test_oversized_image_is_refused():
    big = io.BytesIO()
    Image.new("1", (9000, 9000)).save(big, "PNG")
    assert upload(big.getvalue()).status_code == 400


def test_local_protections():
    assert client.get("/api/status", headers={"host": "evil.example"}).status_code == 400
    refused = client.post("/api/images", headers={"origin": "https://evil.example"},
                          files={"file": ("a.png", png_bytes(), "image/png")})
    assert refused.status_code == 403
    assert client.get("/api/jobs/inconnu").status_code == 404
    assert client.get("/api/images/..%2F..%2Fetc%2Fpasswd").status_code == 404
    assert client.get("/%2e%2e/backend/config.py").status_code == 404


def test_hostile_filename_is_neutralised():
    name = upload(name='..\\..\\<img onerror=1>".png').json()["name"]
    assert not set(name) & set('<>"/\\')


def test_invalid_options_are_rejected():
    ident = upload().json()["id"]
    for payload in ({"options": {"scale": 3}}, {"options": {"face": 5}}, {"geometry": {"angle": 90}}):
        assert client.post("/api/jobs", json={"image_id": ident, "kind": "photo", **payload}).status_code == 422
    assert config.MAX_UPLOAD_BYTES > 0
