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
MAX_QUEUED = 5
TMP_ROOT = Path(os.getenv("RENTRIGHT_TMP", tempfile.gettempdir())) / "rentright-uploads"


def retention_seconds() -> float:
    return float(os.getenv("RETENTION_HOURS", "24")) * 3600.0


def cache_ttl_hours() -> float:
    return float(os.getenv("CACHE_TTL_HOURS", "24"))


def max_preview_bytes() -> int:
    return int(float(os.getenv("MAX_PREVIEW_MB", "500")) * 1024 * 1024)


def job_timeout_s() -> float:
    return float(os.getenv("JOB_TIMEOUT_S", "900"))


@dataclass
class Job:
    id: str
    created: float
    language: str
    status: str = "queued"          # queued | running | done | failed | cancelled
    stage: str = "reading_pages"
    error: str | None = None
    error_code: str | None = None
    warnings: list[str] = field(default_factory=list)
    report: object | None = None     # pipeline.report.Report (English)
    partial_report: object | None = None
    translated: dict = field(default_factory=dict)  # lang -> Report
    pages: list[dict] = field(default_factory=list)  # {index, image (b64 jpeg), ok, problem}
    masked_pages: list[dict] = field(default_factory=list)
    low_conf_words: list[dict] = field(default_factory=list)
    boxes: dict = field(default_factory=dict)        # "clause:<index>" or "flag:<i>:<j>" -> boxes
    ask_count: int = 0
    updir: Path | None = None
    answers: object | None = None
    terms_data: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    queued_at: float = field(default_factory=time.time)
    started_at: float | None = None
    deadline: float | None = None
    progress_done: int = 0
    progress_total: int = 0
    current_clause: int | None = None
    cancelled: bool = False
    timed_out: bool = False
    unit_times: list[float] = field(default_factory=list)
    last_unit_ts: float | None = None


class JobStore:
    def __init__(self, workers: int = 1, cache=None, max_preview: int | None = None):
        self.jobs: dict[str, Job] = {}
        self.queue_order: list[str] = []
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

    def can_enqueue(self) -> bool:
        with self.lock:
            queued = sum(1 for j in self.jobs.values() if j.status == "queued")
            return queued < MAX_QUEUED

    def queue_position(self, job_id: str) -> int:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job.status != "queued":
                return 0
            active = [jid for jid in self.queue_order
                      if jid in self.jobs and self.jobs[jid].status == "queued"]
            try:
                return active.index(job_id) + 1
            except ValueError:
                return 0

    def new(self, language: str) -> Job:
        self.expire()
        now = time.time()
        job = Job(uuid.uuid4().hex, now, language, queued_at=now)
        with self.lock:
            self.jobs[job.id] = job
            self.queue_order.append(job.id)
        return job

    def mark_started(self, job: Job, timeout_s: float) -> None:
        now = time.time()
        with self.lock:
            if job.id in self.queue_order:
                self.queue_order.remove(job.id)
            if not job.cancelled:
                job.status = "running"
                job.started_at = now
                job.last_unit_ts = now
                job.deadline = now + timeout_s

    def record_progress(self, job: Job, stage: str, done: int, total: int, clause: int | None = None) -> None:
        now = time.time()
        with self.lock:
            job.stage = stage
            if done > job.progress_done and job.last_unit_ts is not None:
                dt = max(0.001, now - job.last_unit_ts)
                job.unit_times.append(dt)
                job.last_unit_ts = now
            job.progress_done = done
            job.progress_total = total
            if clause is not None:
                job.current_clause = clause

    def eta_s(self, job: Job) -> float | None:
        with self.lock:
            if len(job.unit_times) < 3 or job.progress_total <= job.progress_done:
                return None
            window = job.unit_times[-5:]
            avg = sum(window) / len(window)
            return round(avg * (job.progress_total - job.progress_done), 1)

    def get(self, job_id: str) -> Job | None:
        self.expire()
        with self.lock:
            return self.jobs.get(job_id)

    def cancel(self, job_id: str, cache=None) -> Job | None:
        c = cache if cache is not None else self.cache
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                return None
            job.cancelled = True
            if job.id in self.queue_order:
                self.queue_order.remove(job.id)
            if job.status in ("queued", "running"):
                job.status = "cancelled"
                job.error = None
                job.error_code = None
                job.pages.clear()
                job.boxes.clear()
                job.translated.clear()
                job.partial_report = None
                if job.updir and job.updir.exists():
                    remove_upload_dir(job.updir)
                    job.updir = None
        if c is not None and hasattr(c, "purge_job"):
            c.purge_job(job_id)
        return job

    def delete_with_summary(self, job_id: str, cache=None) -> tuple[bool, dict[str, int]]:
        c = cache if cache is not None else self.cache
        with self.lock:
            job = self.jobs.pop(job_id, None)
            if job_id in self.queue_order:
                self.queue_order.remove(job_id)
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
            job.partial_report = None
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
