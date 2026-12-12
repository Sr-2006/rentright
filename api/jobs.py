"""In-memory jobs and reports. Uploads live in a temp folder only while being read."""
import logging
import os
import shutil
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("rentright.jobs")
REPORT_TTL_S = float(os.getenv("RETENTION_HOURS", "24")) * 3600.0
TMP_ROOT = Path(os.getenv("RENTRIGHT_TMP", tempfile.gettempdir())) / "rentright-uploads"


def retention_seconds() -> float:
    return float(os.getenv("RETENTION_HOURS", "24")) * 3600.0


def cache_ttl_hours() -> float:
    return float(os.getenv("CACHE_TTL_HOURS", "24"))


def max_preview_bytes() -> int:
    return int(float(os.getenv("MAX_PREVIEW_MB", "500")) * 1024 * 1024)


@dataclass
class Job:
    id: str
    created: float
    language: str
    status: str = "queued"          # queued | running | done | failed
    stage: str = "reading_pages"
    error: str | None = None
    warnings: list[str] = field(default_factory=list)
    report: object | None = None     # pipeline.report.Report (English)
    translated: dict = field(default_factory=dict)  # lang -> Report
    pages: list[dict] = field(default_factory=list)  # {index, image (b64 jpeg), ok, problem}
    boxes: dict = field(default_factory=dict)        # "clause:<index>" or "flag:<i>:<j>" -> boxes
    ask_count: int = 0
    updir: Path | None = None


class JobStore:
    def __init__(self, workers: int = 1, cache=None, max_preview: int | None = None):
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=workers)  # a local model serves one request at a time
        self.cache = cache
        self.max_preview = max_preview

    def total_preview_bytes(self) -> int:
        with self.lock:
            total = 0
            for job in self.jobs.values():
                for p in job.pages:
                    img = p.get("image")
                    if isinstance(img, str):
                        total += (len(img) * 3) // 4
            return total

    def can_accept_preview(self) -> bool:
        cap = self.max_preview if self.max_preview is not None else max_preview_bytes()
        return self.total_preview_bytes() < cap

    def new(self, language: str) -> Job:
        self.expire()
        job = Job(uuid.uuid4().hex, time.time(), language)
        with self.lock:
            self.jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        self.expire()
        with self.lock:
            return self.jobs.get(job_id)

    def delete_with_summary(self, job_id: str, cache=None) -> tuple[bool, dict[str, int]]:
        c = cache if cache is not None else self.cache
        with self.lock:
            job = self.jobs.pop(job_id, None)
        removed = {
            "jobs": 1 if job else 0,
            "translations": 0,
            "pages": 0,
            "boxes": 0,
            "cache_entries": 0,
            "temp_dirs": 0,
        }
        if job is not None:
            removed["translations"] = len(job.translated)
            removed["pages"] = len(job.pages)
            removed["boxes"] = len(job.boxes)
            job.translated.clear()
            job.pages.clear()
            job.boxes.clear()
            if job.updir and job.updir.exists():
                remove_upload_dir(job.updir)
                removed["temp_dirs"] = 1
                job.updir = None
        if c is not None and hasattr(c, "purge_job"):
            removed["cache_entries"] = int(c.purge_job(job_id))
        return job is not None, removed

    def delete(self, job_id: str) -> bool:
        ok, _ = self.delete_with_summary(job_id)
        return ok

    def expire(self):
        cutoff = time.time() - retention_seconds()
        with self.lock:
            expired_ids = [k for k, j in self.jobs.items() if j.created < cutoff]
        for k in expired_ids:
            self.delete_with_summary(k)

    def sweep_orphans(self, cache_root: Path | None = None) -> dict[str, int]:
        swept = {"temp_dirs": 0, "cache_entries": 0}
        cutoff = time.time() - 3600.0
        if TMP_ROOT.exists():
            for child in list(TMP_ROOT.iterdir()):
                if child.is_dir():
                    try:
                        if child.stat().st_mtime < cutoff:
                            shutil.rmtree(child, ignore_errors=True)
                            swept["temp_dirs"] += 1
                    except OSError:
                        pass
        if cache_root and (cache_root / "manifest.json").exists():
            from pipeline.llm.cache import DiskCache
            swept["cache_entries"] = DiskCache(cache_root).purge_expired(cache_ttl_hours())
        return swept

    def submit(self, fn, *args):
        return self.pool.submit(fn, *args)


def new_upload_dir() -> Path:
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=TMP_ROOT))


def remove_upload_dir(path: Path | None):
    if path and path.exists():
        shutil.rmtree(path, ignore_errors=True)
