"""API locale et interface. Lancement : python -m backend.main"""

import io
import json
import logging
import os
import re
import threading
import urllib.request
import webbrowser
import zipfile
from contextlib import asynccontextmanager
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote, urlsplit

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config, geometry, image_io, models_manager, photo_pipeline, vector_pipeline
from .jobs import Job, Source, Workspace

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s : %(message)s")
workspace = Workspace()


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    workspace.close()


app = FastAPI(title="Atelier Image", lifespan=lifespan, docs_url=None, redoc_url=None)
# Refuse tout autre nom d'hôte : protège contre le « DNS rebinding ».
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Un site web ouvert dans le navigateur ne doit pas pouvoir piloter l'API."""
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Origine refusée."}, status_code=403)
        length = request.headers.get("content-length", "")
        if length.isdigit() and int(length) > config.MAX_UPLOAD_BYTES + 1_000_000:
            return JSONResponse({"detail": "Fichier trop volumineux."}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'"
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(image_io.ImageError)
async def image_error(_: Request, exc: image_io.ImageError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


class Geometry(BaseModel):
    quarter: int = Field(0, ge=0, le=3)
    angle: float = Field(0.0, ge=-45, le=45)
    crop: list[float] | None = Field(None, min_length=4, max_length=4)


class Options(BaseModel):
    type: Literal["auto", "portrait", "archive", "scene", "compression"] = "auto"
    scale: Literal[1, 2, 4] = 2
    denoise: float | None = Field(None, ge=0, le=1)
    deblock: float | None = Field(None, ge=0, le=1)
    deblur: float | None = Field(None, ge=0, le=1)
    face: float | None = Field(None, ge=0, le=1)
    grain: float | None = Field(None, ge=0, le=1)
    color: float | None = Field(None, ge=0, le=1)
    preset: Literal["logo", "illustration", "lineart", "poster"] = "logo"
    colors: int | None = Field(None, ge=2, le=64)
    speckle: int | None = Field(None, ge=0, le=100)
    png_scale: float = Field(2, ge=0.5, le=8)


class JobRequest(BaseModel):
    image_id: str
    kind: Literal["photo", "vector"]
    options: Options = Options()
    geometry: Geometry = Geometry()


def _source(ident: str) -> Source:
    if ident not in workspace.sources:
        raise HTTPException(404, "Image inconnue (le serveur a peut-être redémarré).")
    return workspace.sources[ident]


def _job(ident: str, done: bool = False) -> Job:
    job = workspace.jobs.get(ident)
    if job is None:
        raise HTTPException(404, "Traitement inconnu.")
    if done and job.status != "done":
        raise HTTPException(409, "Traitement non terminé.")
    return job


def _clean_name(name: str) -> str:
    stem = PurePosixPath((name or "image").replace("\\", "/")).stem
    return re.sub(r"[^\w\- .]+", "_", stem).strip(" .")[:80] or "image"


def _download(data: bytes, mime: str, filename: str) -> Response:
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


@app.get("/api/status")
def status():
    return {**models_manager.status(), "limits": {
        "input_mp": config.MAX_INPUT_PIXELS // 1_000_000,
        "output_mp": config.MAX_OUTPUT_PIXELS // 1_000_000,
        "tile": config.TILE_SIZE}}


@app.post("/api/images")
def upload(file: UploadFile):
    data = file.file.read(config.MAX_UPLOAD_BYTES + 1)
    img = image_io.load_upload(data)
    source = workspace.add_source(_clean_name(file.filename), img)
    return {"id": source.id, "name": source.name, "width": source.width, "height": source.height}


@app.get("/api/images/{image_id}")
def preview(image_id: str, max_side: int = 1600, quarter: int = 0, angle: float = 0):
    source = _source(image_id)
    with Image.open(source.path) as img:
        img.load()
        img = geometry.apply(img, {"quarter": quarter, "angle": angle})
    img.thumbnail((min(max(max_side, 64), 4000),) * 2)
    out = io.BytesIO()
    img.save(out, "PNG", compress_level=1)
    return Response(out.getvalue(), media_type="image/png")


@app.get("/api/images/{image_id}/analyze")
def analyze(image_id: str, quarter: int = 0):
    with Image.open(_source(image_id).path) as img:
        img.load()
        rgb = np.array(geometry.apply(img, {"quarter": quarter}).convert("RGB"))
    return {**photo_pipeline.analyze(rgb), "suggested_angle": geometry.suggest_angle(rgb)}


@app.post("/api/jobs")
def create_job(request: JobRequest):
    job = workspace.submit(_source(request.image_id), request.kind,
                           request.options.model_dump(), request.geometry.model_dump())
    return job.public()


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    return _job(job_id).public()


@app.delete("/api/jobs/{job_id}")
def cancel_job(job_id: str):
    job = _job(job_id)
    workspace.cancel(job)
    return job.public()


@app.get("/api/jobs/{job_id}/view/{which}")
def view(job_id: str, which: Literal["before", "after"]):
    job = _job(job_id, done=True)
    return FileResponse(workspace.file(job, "before.png" if which == "before" else "result.png"),
                        media_type="image/png")


def _export(job: Job, fmt: str, quality: int) -> tuple[bytes, str]:
    if job.kind == "vector":
        if fmt == "png":
            return workspace.file(job, "result.png").read_bytes(), "image/png"
        if fmt in ("svg", "pdf"):
            svg = workspace.file(job, "result.svg").read_text(encoding="utf-8")
            if fmt == "svg":
                return svg.encode("utf-8"), "image/svg+xml"
            return vector_pipeline.to_pdf(svg), "application/pdf"
    elif fmt in ("png", "jpg", "tiff"):
        mime = {"png": "image/png", "jpg": "image/jpeg", "tiff": "image/tiff"}[fmt]
        return image_io.export_bytes(workspace.file(job, "result.png"), fmt, quality), mime
    raise HTTPException(400, "Format non disponible pour ce mode.")


@app.get("/api/jobs/{job_id}/download/{fmt}")
def download(job_id: str, fmt: str, quality: int = 92):
    job = _job(job_id, done=True)
    data, mime = _export(job, fmt, quality)
    return _download(data, mime, f"{job.source.name}.{fmt}")


@app.get("/api/zip")
def download_zip(ids: str, fmt: str = "png", quality: int = 92):
    jobs = [_job(i, done=True) for i in ids.split(",")[: config.MAX_QUEUED_JOBS] if i]
    out, used = io.BytesIO(), set()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for index, job in enumerate(jobs, 1):
            data, _ = _export(job, fmt, quality)
            name = f"{job.source.name}.{fmt}"
            if name in used:
                name = f"{job.source.name}-{index}.{fmt}"
            used.add(name)
            archive.writestr(name, data)
    return _download(out.getvalue(), "application/zip", "atelier-image.zip")


def already_running(url: str) -> bool:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # jamais de proxy
    try:
        with opener.open(f"{url}/api/status", timeout=2) as response:
            return "providers_selected" in json.load(response)
    except (OSError, ValueError):
        return False


app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("ATELIER_PORT", "8765"))
    url = f"http://127.0.0.1:{port}"
    if already_running(url):  # second clic sur le raccourci : on rouvre la page
        print(f"\n  Atelier Image tourne deja : {url}\n")
        webbrowser.open(url)
        raise SystemExit(0)
    print(f"\n  Atelier Image : {url}   (Ctrl+C pour arreter)\n")
    if os.environ.get("ATELIER_OPEN") == "1":
        threading.Timer(1.5, webbrowser.open, [url]).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
