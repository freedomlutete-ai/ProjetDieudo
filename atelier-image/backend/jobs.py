"""File d'attente : un seul traitement à la fois (mémoire et VRAM bornées)."""

import logging
import queue
import shutil
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import config, geometry, image_io, photo_pipeline, vector_pipeline

log = logging.getLogger("atelier.jobs")


class Cancelled(Exception):
    pass


@dataclass
class Source:
    id: str
    name: str
    path: Path
    width: int
    height: int


@dataclass
class Job:
    id: str
    source: Source
    kind: str  # "photo" | "vector"
    options: dict
    geometry: dict
    status: str = "queued"  # queued | running | done | error | cancelled
    progress: float = 0.0
    step: str = "En attente"
    error: str | None = None
    report: dict = field(default_factory=dict)
    cancel: bool = False

    def public(self) -> dict:
        return {
            "id": self.id, "image_id": self.source.id, "name": self.source.name, "kind": self.kind,
            "status": self.status, "progress": round(self.progress, 3), "step": self.step,
            "error": self.error, "report": self.report,
        }


class Workspace:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="atelier-"))
        self.sources: dict[str, Source] = {}
        self.jobs: dict[str, Job] = {}
        self._queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True, name="atelier-worker").start()

    def add_source(self, name: str, img: Image.Image) -> Source:
        ident = uuid.uuid4().hex
        path = self.dir / f"{ident}.png"
        img.save(path, "PNG", compress_level=1)
        source = Source(ident, name, path, img.width, img.height)
        self.sources[ident] = source
        return source

    def submit(self, source: Source, kind: str, options: dict, geom: dict) -> Job:
        with self._lock:
            waiting = sum(j.status in ("queued", "running") for j in self.jobs.values())
            if waiting >= config.MAX_QUEUED_JOBS:
                raise image_io.ImageError("File d'attente pleine.")
            job = Job(uuid.uuid4().hex, source, kind, options, geom)
            self.jobs[job.id] = job
        self._queue.put(job)
        return job

    def cancel(self, job: Job) -> None:
        job.cancel = True
        if job.status == "queued":
            job.status, job.step = "cancelled", "Annulé"

    def file(self, job: Job, name: str) -> Path:
        return self.dir / f"{job.id}-{name}"

    def close(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)

    def _run(self) -> None:
        while True:
            job = self._queue.get()
            if job.cancel:
                continue
            job.status = "running"
            try:
                self._process(job)
                job.status, job.progress, job.step = "done", 1.0, "Terminé"
            except Cancelled:
                job.status, job.step = "cancelled", "Annulé"
            except MemoryError:
                job.status, job.error = "error", "Mémoire insuffisante : réduisez le facteur d'agrandissement."
            except image_io.ImageError as exc:
                job.status, job.error = "error", str(exc)
            except Exception:
                log.exception("Échec du traitement %s", job.id)
                job.status, job.error = "error", "Le traitement a échoué (détails dans la console)."

    def _process(self, job: Job) -> None:
        def progress(value: float, step: str) -> None:
            if job.cancel:
                raise Cancelled
            job.progress, job.step = value, step

        with Image.open(job.source.path) as opened:
            opened.load()
            img = geometry.apply(opened, job.geometry)
        img.save(self.file(job, "before.png"), "PNG", compress_level=1)

        if job.kind == "vector":
            svg, job.report = vector_pipeline.vectorize(img, job.options, progress)
            self.file(job, "result.svg").write_text(svg, encoding="utf-8")
            progress(0.85, "Rendu PNG")
            png = vector_pipeline.render_png(svg, img.width, img.height, job.options.get("png_scale", 2))
            self.file(job, "result.png").write_bytes(png)
        else:
            rgb, alpha = image_io.split_alpha(img)
            out, job.report = photo_pipeline.restore_photo(rgb, job.options, progress)
            if alpha is not None:
                import cv2

                alpha = cv2.resize(alpha, (out.shape[1], out.shape[0]), interpolation=cv2.INTER_LANCZOS4)
            progress(0.98, "Enregistrement")
            image_io.merge_alpha(out, alpha).save(self.file(job, "result.png"), "PNG", compress_level=4)
