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
REPORT_TTL_S = 24 * 3600
TMP_ROOT = Path(os.getenv("RENTRIGHT_TMP", tempfile.gettempdir())) / "rentright-uploads"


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


class JobStore:
    def __init__(self, workers: int = 1):
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.pool = ThreadPoolExecutor(max_workers=workers)  # a local model serves one request at a time

    def new(self, language: str) -> Job:
        self.expire()
        job = Job(uuid.uuid4().hex, time.time(), language)
        with self.lock:
            self.jobs[job.id] = job
        return job

    def get(self, job_id: str) -> Job | None:
        self.expire()
        return self.jobs.get(job_id)

    def delete(self, job_id: str) -> bool:
        with self.lock:
            return self.jobs.pop(job_id, None) is not None

    def expire(self):
        cutoff = time.time() - REPORT_TTL_S
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j.created < cutoff]:
                del self.jobs[k]

    def submit(self, fn, *args):
        return self.pool.submit(fn, *args)


def new_upload_dir() -> Path:
    TMP_ROOT.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(dir=TMP_ROOT))


def remove_upload_dir(path: Path | None):
    if path and path.exists():
        shutil.rmtree(path, ignore_errors=True)
