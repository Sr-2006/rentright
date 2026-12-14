"""RentRight API and web app server (Starlette).

Run:  python -m api.main            (serves on 0.0.0.0:8000; phones on the same Wi-Fi can open it)
"""
import json
import logging
import math
import os
import re
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError, field_validator
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from i18n.languages import CODES as LANG_CODES
from i18n.languages import LANGUAGES
from i18n.languages import detect as detect_language
from i18n.translate import SHARE_HEADING
from pipeline.lawset import compute_lawset_version, default_lawset, default_refset, lawset_coverage
from pipeline.llm import LLMError, LLMUnavailable, get_client
from pipeline.llm.cache import CURRENT_JOB_ID, DiskCache
from pipeline.llm.factory import strict_local_enabled
from pipeline.report import LAW_TEXT_DIR, citation
from pipeline.run import Answers, analyse, recompute_report_facts
from pipeline.runtime import JobCancelled, JobTimeout

from .html_builder import esc, html_document, tag
from .jobs import Job, JobStore, job_timeout_s, new_upload_dir, remove_upload_dir

CSP_HEADER = (
    "default-src 'self'; img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; script-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class SecurityHeadersMiddleware:
    """Attach CSP, nosniff, referrer policy, and no-store on API responses."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP_HEADER
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if path.startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_wrapper)

log = logging.getLogger("rentright.api")
ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
MAX_FILES, MAX_BYTES = 15, 20 * 1024 * 1024
MAX_RATE_TABLE = 10_000
MAX_ASK_PER_JOB = 20
ALLOWED_EXT = {
    ".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",
    ".tif", ".tiff", ".docx", ".txt",
}
AREAS = {"bengaluru", "other_corporation", "city_municipal_council", "other"}
USES = {"residential", "commercial", "other_non_residential"}
_JOB_ID_RX = re.compile(r"^[0-9a-f]{32}$")
_RENT_STRIP_RX = re.compile(r"(?:rs\.?|inr|₹|/-|,|\s)", re.IGNORECASE)


class AnalyzeRequest(BaseModel):
    area: str = "bengaluru"
    use: str = "residential"
    language: str = "en"
    rent: float | None = None
    year: int | None = None

    @field_validator("area")
    @classmethod
    def _check_area(cls, v: str) -> str:
        if v not in AREAS:
            raise ValueError(f"Area must be one of: {', '.join(sorted(AREAS))}.")
        return v

    @field_validator("use")
    @classmethod
    def _check_use(cls, v: str) -> str:
        if v not in USES:
            raise ValueError(f"Use must be one of: {', '.join(sorted(USES))}.")
        return v

    @field_validator("language")
    @classmethod
    def _check_lang(cls, v: str) -> str:
        if v not in LANG_CODES:
            raise ValueError(f"Language must be one of: {', '.join(LANG_CODES)}.")
        return v

    @field_validator("rent", mode="before")
    @classmethod
    def _check_rent(cls, v):
        if v is None:
            return None
        s = _RENT_STRIP_RX.sub("", str(v).strip())
        if not s:
            return None
        try:
            num = float(s)
        except ValueError as e:
            raise ValueError("Monthly rent must be a number between 500 and 500,000.") from e
        if math.isnan(num) or math.isinf(num) or num < 500 or num > 500_000:
            raise ValueError("Monthly rent must be between 500 and 500,000.")
        return num

    @field_validator("year", mode="before")
    @classmethod
    def _check_year(cls, v):
        if v is None:
            return None
        s = str(v).strip()
        if not s:
            return None
        try:
            num = int(s)
        except ValueError as e:
            raise ValueError("Completion year must be a valid 4-digit year.") from e
        max_year = datetime.now().year + 1
        if num < 1900 or num > max_year:
            raise ValueError(f"Completion year must be between 1900 and {max_year}.")
        return num


class AskRequest(BaseModel):
    job_id: str
    question: str
    lang: str = "en"

    @field_validator("job_id")
    @classmethod
    def _check_job_id(cls, v: str) -> str:
        val = str(v).strip()
        if not _JOB_ID_RX.match(val):
            raise ValueError("Invalid job identifier.")
        return val

    @field_validator("question")
    @classmethod
    def _check_question(cls, v: str) -> str:
        val = str(v).strip()
        if not val:
            raise ValueError("Type a question.")
        if len(val) > 500:
            raise ValueError("Question must be 500 characters or fewer.")
        return val

    @field_validator("lang")
    @classmethod
    def _check_lang(cls, v: str) -> str:
        if v not in LANG_CODES:
            raise ValueError(f"Language must be one of: {', '.join(LANG_CODES)}.")
        return v


class MythCheckRequest(BaseModel):
    claim: str
    job_id: str | None = None
    lang: str = "en"

    @field_validator("claim")
    @classmethod
    def _check_claim(cls, v: str) -> str:
        val = str(v).strip()
        if not val:
            raise ValueError("Type a claim or question.")
        if len(val) > 500:
            raise ValueError("Claim must be 500 characters or fewer.")
        return val

    @field_validator("lang")
    @classmethod
    def _check_lang(cls, v: str) -> str:
        if v not in LANG_CODES:
            raise ValueError(f"Language must be one of: {', '.join(LANG_CODES)}.")
        return v


class FactsEditRequest(BaseModel):
    monthly_rent: float | None = None
    deposit: float | None = None
    term_months: int | None = None
    lock_in_months: int | None = None
    tenant_notice_days: int | None = None
    landlord_notice_days: int | None = None
    escalation_pct: float | None = None
    start_date: str | None = None

    @field_validator("monthly_rent", mode="before")
    @classmethod
    def _v_rent(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise TypeError("Monthly rent must be a number.")
        num = float(v)
        if not (500 <= num <= 500_000):
            raise ValueError("Monthly rent must be between 500 and 500,000.")
        return num

    @field_validator("deposit", mode="before")
    @classmethod
    def _v_deposit(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise TypeError("Deposit must be a number.")
        num = float(v)
        if not (0 <= num <= 10_000_000):
            raise ValueError("Deposit must be between 0 and 10,000,000.")
        return num

    @field_validator("term_months", mode="before")
    @classmethod
    def _v_term(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool) or (isinstance(v, float) and not v.is_integer()):
            raise TypeError("Term months must be a whole number.")
        num = int(v)
        if not (1 <= num <= 240):
            raise ValueError("Term months must be between 1 and 240.")
        return num

    @field_validator("lock_in_months", mode="before")
    @classmethod
    def _v_lock_in(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise TypeError("Lock-in months must be a whole number.")
        num = int(v)
        if not (0 <= num <= 120):
            raise ValueError("Lock-in months must be between 0 and 120.")
        return num

    @field_validator("tenant_notice_days", "landlord_notice_days", mode="before")
    @classmethod
    def _v_notice(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise TypeError("Notice days must be a whole number.")
        num = int(v)
        if not (0 <= num <= 365):
            raise ValueError("Notice days must be between 0 and 365.")
        return num

    @field_validator("escalation_pct", mode="before")
    @classmethod
    def _v_esc(cls, v):
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise TypeError("Escalation percentage must be a number.")
        num = float(v)
        if not (0 <= num <= 100):
            raise ValueError("Escalation percentage must be between 0 and 100.")
        return num

    @field_validator("start_date")
    @classmethod
    def _v_start(cls, v):
        if v is None or v == "":
            return None
        from datetime import date
        date.fromisoformat(str(v).strip())
        return str(v).strip()


class State:
    def __init__(self, llm=None, translator=None):
        cache = getattr(llm, "cache", None) if llm is not None else None
        self.store = JobStore(cache=cache)
        self._llm = llm
        self._translator = translator
        self.translator_error: str | None = None
        self.hits: dict[str, deque] = defaultdict(deque)
        self.ask_hits: dict[str, deque] = defaultdict(deque)
        self._rate_lock = threading.Lock()
        self.rate = int(os.getenv("RATE_LIMIT_PER_HOUR", "30"))
        self.model_pool = ThreadPoolExecutor(max_workers=2)

    @property
    def llm(self):
        if self._llm is None:
            self._llm = get_client()
        return self._llm

    @property
    def translator(self):
        if self._translator is None and self.translator_error is None:
            try:
                from i18n.translate import get_translator
                self._translator = get_translator()
            except (ImportError, RuntimeError, ValueError, OSError) as e:
                self.translator_error = str(e)
                log.warning("translator unavailable: %s", e)
        return self._translator

    def _purge_table(self, table: dict[str, deque], cutoff: float) -> None:
        empty_keys = []
        for k, dq in list(table.items()):
            while dq and dq[0] < cutoff:
                dq.popleft()
            if not dq:
                empty_keys.append(k)
        for k in empty_keys:
            table.pop(k, None)
        while len(table) >= MAX_RATE_TABLE:
            oldest = next(iter(table))
            table.pop(oldest, None)

    def allow_with_retry(self, ip: str, bucket: str = "analyze") -> tuple[bool, int]:
        if self.rate <= 0:
            return True, 0
        now = time.time()
        cutoff = now - 3600
        table = self.hits if bucket == "analyze" else self.ask_hits
        with self._rate_lock:
            self._purge_table(table, cutoff)
            q = table[ip]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.rate:
                retry_after = max(1, math.ceil(q[0] + 3600 - now))
                return False, retry_after
            q.append(now)
            return True, 0

    def allow(self, ip: str) -> bool:
        ok, _ = self.allow_with_retry(ip, "analyze")
        return ok


def err(
    status: int,
    message: str,
    *,
    code: str = "bad_request",
    field: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error_obj: dict[str, str] = {"code": code, "message": message}
    if field:
        error_obj["field"] = field
    return JSONResponse({"error": error_obj}, status_code=status, headers=headers)


def _validation_err(exc: ValidationError, status: int = 422) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    loc = first.get("loc") or ()
    field = str(loc[0]) if loc else None
    msg = str(first.get("msg") or "Invalid input.")
    msg = msg.removeprefix("Value error, ")
    return err(status, msg, code="validation_error", field=field)


def process(state: State, job: Job, paths: list[Path], text: str | None, answers: Answers, updir: Path | None):
    if job.cancelled:
        remove_upload_dir(updir)
        job.updir = None
        return

    timeout_s = job_timeout_s()
    state.store.mark_started(job, timeout_s)
    job.updir = updir

    def _on_timeout():
        job.timed_out = True
        if job.status in ("queued", "running") and not job.cancelled:
            job.status = "failed"
            job.error_code = "job_timeout"
            job.error = "This check took too long and timed out."

    timer = threading.Timer(timeout_s, _on_timeout)
    timer.daemon = True
    timer.start()

    def _should_stop() -> str | None:
        if job.cancelled:
            return "cancelled"
        if job.timed_out or (job.deadline is not None and time.time() > job.deadline):
            job.timed_out = True
            return "job_timeout"
        return None

    def _on_progress(stage_name: str, done_val: int, total_val: int) -> None:
        state.store.record_progress(job, stage_name, done_val, total_val)

    def _on_partial(partial_rep) -> None:
        if not job.cancelled and not job.timed_out:
            job.partial_report = partial_rep

    doc = None
    tok = CURRENT_JOB_ID.set(job.id)
    try:
        if paths:
            from ingest import read_document
            from pipeline.masking import mask as mask_pii
            _on_progress("reading_pages", 0, 1)
            doc = read_document(paths)
            if job.cancelled:
                raise JobCancelled("Check was cancelled.")
            job.warnings += doc.warnings
            job.pages = [{"index": p.index, "image": p.preview_b64(), "ok": p.ok, "problem": p.problem}
                         for p in doc.pages]
            job.low_conf_words = list(doc.low_conf_words)
            if doc.pages:
                by_p: dict[int, list[str]] = {}
                for w in doc.words:
                    by_p.setdefault(w.page, []).append(w.text)
                job.masked_pages = [
                    {
                        "page": p.index,
                        "source": p.source,
                        "confidence": p.confidence,
                        "text": mask_pii(" ".join(by_p.get(p.index, []))).text or mask_pii(doc.text).text,
                    }
                    for p in doc.pages
                ]
            else:
                job.masked_pages = [{"page": 0, "source": "text", "confidence": None, "text": mask_pii(doc.text).text}]
            text = doc.text
        else:
            from pipeline.masking import mask as mask_pii
            job.masked_pages = [{"page": 0, "source": "text", "confidence": None, "text": mask_pii(text or "").text}]
        remove_upload_dir(updir)  # the files are no longer needed once read
        updir = None
        job.updir = None
        if not text or len(text.strip()) < 40:
            raise ValueError("No readable agreement text was found. Try clearer photos or paste the text.")
        meta_out: dict = {}
        report = analyse(
            text, answers, state.llm, state.translator, "en",
            on_progress=_on_progress, on_partial=_on_partial, should_stop=_should_stop,
            state_out=meta_out,
            low_conf_words=(doc.low_conf_words if doc else None),
        )
        if job.cancelled:
            raise JobCancelled("Check was cancelled.")
        job.answers = answers
        job.terms_data = meta_out.get("terms", {})
        job.sources = meta_out.get("sources", {})
        if doc and doc.words:
            for c in report.clauses:
                if c.original_text is None:
                    job.boxes[f"c{c.index}"] = doc.boxes_for_span(c.start, c.end)
                for j, f in enumerate(c.flags):
                    if f.doc_span:
                        job.boxes[f"f{c.index}-{j}"] = doc.boxes_for_span(*f.doc_span)
        job.report = report
        if job.language != "en" and state.translator:
            _on_progress("translating", job.progress_done, max(job.progress_total, job.progress_done + 1))
            job.translated[job.language] = state.translator.translate_report(report, job.language)
        if not job.cancelled and not job.timed_out:
            job.status, job.stage = "done", "done"
    except JobCancelled:
        job.status = "cancelled"
        job.pages.clear()
        job.boxes.clear()
        job.translated.clear()
        job.partial_report = None
    except JobTimeout:
        job.status = "failed"
        job.error_code = "job_timeout"
        job.error = "This check took too long and timed out."
    except LLMUnavailable as e:
        job.status, job.error_code, job.error = "failed", "llm_unavailable", f"The local model is not available: {e}"
    except (LLMError, ValueError, RuntimeError) as e:
        code = getattr(e, "code", None) or "job_failed"
        job.status, job.error_code, job.error = "failed", code, str(e)
    except Exception as e:  # never leak a stack trace to the phone
        log.exception("job %s failed", job.id)
        job.status = "failed"
        job.error_code = "internal_error"
        job.error = f"Something went wrong while reading the agreement ({type(e).__name__})."
    finally:
        timer.cancel()
        CURRENT_JOB_ID.reset(tok)
        remove_upload_dir(updir)
        job.updir = None


def create_app(llm=None, translator=None) -> Starlette:
    if strict_local_enabled():
        llm_prov = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
        tr_prov = os.getenv("TRANSLATOR", "indictrans2").strip().lower()
        if (llm is None and llm_prov == "gemini") or (translator is None and tr_prov == "gemini"):
            raise RuntimeError(
                "RENTRIGHT_STRICT_LOCAL=1 refuses to start with cloud provider 'gemini'. "
                "Set RENTRIGHT_STRICT_LOCAL=0 to opt in."
            )
    state = State(llm, translator)
    state.store.sweep_orphans(ROOT / ".cache" / "llm")

    async def _run_model(fn, *args):
        return await run_in_threadpool(lambda: state.model_pool.submit(fn, *args).result())

    async def analyze(request: Request):
        ip = request.client.host if request.client else "?"
        content_len = request.headers.get("content-length")
        if content_len:
            try:
                if int(content_len) > MAX_BYTES:
                    return err(413, "Files are too large (20 MB maximum).", code="payload_too_large")
            except ValueError:
                return err(400, "Invalid Content-Length header.", code="invalid_header")
        allowed, retry_after = state.allow_with_retry(ip, "analyze")
        if not allowed:
            return err(
                429,
                f"Too many checks from this device in the last hour. Try again in {retry_after} seconds.",
                code="rate_limited",
                headers={"Retry-After": str(retry_after)},
            )
        try:
            form = await request.form(max_files=MAX_FILES + 1, max_fields=20, max_part_size=MAX_BYTES)
        except (ValueError, RuntimeError):
            return err(400, f"Could not read the upload (at most {MAX_FILES} files, 20 MB).", code="invalid_upload")
        try:
            return await _accept(form)
        finally:
            await form.close()

    async def _accept(form):
        files = [f for f in form.getlist("files") if getattr(f, "filename", None)]
        raw_text = form.get("text")
        text = raw_text.strip() if isinstance(raw_text, str) else ""
        text = text or None
        if len(files) > MAX_FILES:
            return err(400, f"At most {MAX_FILES} pages.", code="too_many_files", field="files")
        if not files and not text:
            return err(400, "Add photos, a PDF, or paste the agreement text.", code="missing_input")
        if not state.store.can_accept_preview():
            return err(
                503,
                "Preview memory limit reached (500 MB). Please delete an existing report before starting a new check.",
                code="preview_memory_limit",
            )
        if not state.store.can_enqueue():
            return err(
                429,
                "Too many checks are waiting in the queue. Please try again in a minute.",
                code="queue_full",
                headers={"Retry-After": "10"},
            )
        try:
            req_data = AnalyzeRequest(
                area=str(form.get("area") or "bengaluru"),
                use=str(form.get("use") or "residential"),
                language=str(form.get("language") or "en"),
                rent=form.get("rent"),
                year=form.get("year"),
            )
        except ValidationError as exc:
            return _validation_err(exc, status=422)
        answers = Answers(
            area=req_data.area,
            use=req_data.use,
            monthly_rent=req_data.rent,
            completion_year=req_data.year,
        )
        updir, paths = None, []
        if files:
            from ingest.document import HEIF_AVAILABLE, sniff_magic
            updir = new_upload_dir()
            total = 0
            for i, f in enumerate(files):
                name = str(f.filename or "")
                if "/" in name or "\\" in name or any(ord(ch) < 32 for ch in name):
                    remove_upload_dir(updir)
                    return err(400, "Invalid filename.", code="invalid_filename", field="files")
                ext = Path(name).suffix.lower()
                if ext == ".docm":
                    remove_upload_dir(updir)
                    return err(
                        400,
                        "Macro-enabled Word documents (.docm) are not supported.",
                        code="macros_not_supported",
                        field="files",
                    )
                if ext not in ALLOWED_EXT:
                    remove_upload_dir(updir)
                    return err(
                        400,
                        "Unsupported file type. Use photos (JPG, PNG, HEIC, WEBP, TIFF), PDF, DOCX or TXT.",
                        code="unsupported_file",
                        field="files",
                    )
                if ext in (".heic", ".heif") and not HEIF_AVAILABLE:
                    remove_upload_dir(updir)
                    return err(
                        400,
                        "HEIC photos are not supported on this machine. Please share the photo as JPEG.",
                        code="heic_unavailable",
                        field="files",
                    )
                p = updir / f"{i:02d}{ext}"
                file_bytes = 0
                chunks: list[bytes] = []
                while True:
                    chunk = await f.read(65536)
                    if not chunk:
                        break
                    file_bytes += len(chunk)
                    total += len(chunk)
                    if total > MAX_BYTES:
                        remove_upload_dir(updir)
                        return err(413, "Files are too large (20 MB maximum).", code="payload_too_large")
                    chunks.append(chunk)
                if file_bytes == 0:
                    remove_upload_dir(updir)
                    return err(400, "Uploaded file is empty.", code="empty_file", field="files")
                raw_bytes = b"".join(chunks)
                if not sniff_magic(ext, raw_bytes[:64]):
                    remove_upload_dir(updir)
                    return err(
                        400,
                        "File content does not match its extension.",
                        code="file_type_mismatch",
                        field="files",
                    )
                await run_in_threadpool(p.write_bytes, raw_bytes)
                paths.append(p)
        job = state.store.new(req_data.language)
        state.store.submit(process, state, job, paths, text, answers, updir)
        return JSONResponse({"job_id": job.id}, status_code=202)

    async def job_status(request: Request):
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This check has expired or does not exist.", code="job_not_found")
        if job.status == "running" and job.deadline and time.time() > job.deadline:
            job.timed_out = True
            job.status = "failed"
            job.error_code = "job_timeout"
            job.error = "This check took too long and timed out."
        elapsed = round(time.time() - job.started_at, 1) if job.started_at else 0.0
        err_obj = {"code": job.error_code or "job_failed", "message": job.error} if job.error else None
        return JSONResponse({
            "status": job.status,
            "stage": job.stage,
            "progress": {"done": job.progress_done, "total": job.progress_total},
            "current_clause": job.current_clause,
            "queue_position": state.store.queue_position(job.id),
            "elapsed_s": elapsed,
            "eta_s": state.store.eta_s(job),
            "warnings": job.warnings,
            "error": err_obj,
        })

    async def cancel_job(request: Request):
        job_id = request.path_params["job_id"]
        cache = getattr(state._llm, "cache", None)
        if cache is None and (ROOT / ".cache" / "llm" / "manifest.json").exists():
            cache = DiskCache(ROOT / ".cache" / "llm")
        job = state.store.cancel(job_id, cache=cache)
        if not job:
            return err(404, "This check has expired or does not exist.", code="job_not_found")
        return JSONResponse({"cancelled": True, "status": job.status})

    async def job_text(request: Request):
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This check has expired or does not exist.", code="job_not_found")
        return JSONResponse({
            "job_id": job.id,
            "status": job.status,
            "masked": True,
            "pages": job.masked_pages,
            "low_conf_words": job.low_conf_words,
        })

    def _report_sync(job: Job, lang: str, base_report=None):
        src = base_report or job.report
        if lang == "en" or lang not in LANG_CODES:
            return src
        if base_report is None and lang not in job.translated and state.translator:
            job.translated[lang] = state.translator.translate_report(src, lang)
            return job.translated.get(lang, src)
        if base_report is not None and state.translator:
            return state.translator.translate_report(src, lang)
        return job.translated.get(lang, src)

    def _done(request) -> Job | JSONResponse:
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This report has expired or was deleted.", code="report_not_found")
        if job.status != "done":
            return err(409, "The report is not ready yet.", code="report_not_ready")
        return job

    def _validated_lang(raw_lang: str | None, default: str) -> str | JSONResponse:
        lang = default if raw_lang is None else raw_lang
        if lang not in LANG_CODES:
            return err(400, f"Language must be one of: {', '.join(LANG_CODES)}.", code="invalid_language", field="lang")
        return lang

    async def report(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        want_partial = request.query_params.get("partial") == "1"
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This report has expired or was deleted.", code="report_not_found")
        is_partial = False
        base_rep = None
        if job.status != "done":
            if want_partial and job.partial_report is not None:
                is_partial = True
                base_rep = job.partial_report
            else:
                return err(409, "The report is not ready yet.", code="report_not_ready")
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        rep = await _run_model(_report_sync, job, lang, base_rep)
        return JSONResponse({"report": rep.model_dump(mode="json"), "partial": is_partial,
                             "pages": job.pages, "boxes": job.boxes,
                             "translation_available": state.translator is not None,
                             "languages": {c: lg.native_name for c, lg in LANGUAGES.items()},
                             "translator_error": state.translator_error})

    async def delete_report(request: Request):
        job_id = request.path_params["job_id"]
        cache = getattr(state._llm, "cache", None)
        if cache is None and (ROOT / ".cache" / "llm" / "manifest.json").exists():
            cache = DiskCache(ROOT / ".cache" / "llm")
        ok, removed = state.store.delete_with_summary(job_id, cache=cache)
        return JSONResponse({"deleted": ok, "removed": removed})

    async def share(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        other = await _run_model(_report_sync, job, lang) if lang != "en" and state.translator else None
        return HTMLResponse(share_sheet(job.report, other, lang))

    async def share_text(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        rep = await _run_model(_report_sync, job, lang)
        return PlainTextResponse(share_message(rep, lang))

    async def print_report_route(request: Request):
        from pipeline.print_report import build_print_report

        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        rep = await _run_model(_report_sync, job, lang)
        large = request.query_params.get("large") == "1"
        return HTMLResponse(build_print_report(rep, lang=lang, large_print=large))

    async def calendar_ics(request: Request):
        from pipeline.dates import build_ics
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        rep = await _run_model(_report_sync, job, lang)
        ics = build_ics(getattr(rep, "dates", []), job_id=job.id, lang=lang, translator=state.translator)
        return Response(
            ics.encode("utf-8"),
            media_type="text/calendar; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="rentright-{job.id}.ics"'},
        )

    async def facts_edit(request: Request):
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return err(400, "Invalid JSON request body.", code="invalid_json")
        if not isinstance(body, dict):
            return err(400, "Request body must be a JSON object.", code="invalid_json")
        try:
            req_data = FactsEditRequest.model_validate(body)
        except ValidationError as exc:
            return _validation_err(exc, status=422)
        updates = {k: getattr(req_data, k) for k in body if k in FactsEditRequest.model_fields}
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        base_answers = job.answers if isinstance(job.answers, Answers) else Answers()
        new_en, new_terms = recompute_report_facts(
            job.report, job.terms_data, base_answers, updates, job.sources,
        )
        job.report = new_en
        job.terms_data = new_terms
        job.translated.clear()
        rep = await _run_model(_report_sync, job, lang)
        return JSONResponse({"report": rep.model_dump(mode="json")})

    async def negotiate_route(request: Request):
        from pipeline.negotiation import compile_request_message
        job_id = request.path_params["job_id"]
        if not _JOB_ID_RX.fullmatch(job_id):
            return err(400, "Invalid report id.", code="invalid_job_id")
        job = state.store.get(job_id)
        if job is None:
            return err(404, "This report has expired or been deleted. Please upload again.", code="job_not_found")
        if job.status != "done" or job.report is None:
            return err(409, "Report is not ready yet.", code="not_ready")
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return err(400, "Invalid JSON request body.", code="invalid_json")
        if not isinstance(body, dict):
            return err(400, "Request body must be a JSON object.", code="invalid_json")
        item_ids = body.get("item_ids") or []
        if not isinstance(item_ids, list) or not all(isinstance(x, str) for x in item_ids):
            return err(422, "item_ids must be a list of strings.", code="validation_error", field="item_ids")
        tone = str(body.get("tone") or "polite")
        if tone not in ("polite", "firm"):
            tone = "polite"
        lang = _validated_lang(body.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        res = await _run_model(
            lambda: compile_request_message(
                job.report,
                item_ids,
                tone=tone,
                lang=lang,
                translator=state.translator,
            )
        )
        return JSONResponse(res)

    async def compare_route(request: Request):
        from pipeline.compare import compare_reports

        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return err(400, "Invalid JSON request body.", code="invalid_json")
        if not isinstance(body, dict):
            return err(400, "Request body must be a JSON object.", code="invalid_json")
        old_id = str(body.get("old_job_id") or "")
        new_id = str(body.get("new_job_id") or "")
        if not _JOB_ID_RX.fullmatch(old_id) or not _JOB_ID_RX.fullmatch(new_id):
            return err(422, "Both old_job_id and new_job_id must be valid job ids.", code="validation_error")
        old_job = state.store.get(old_id)
        new_job = state.store.get(new_id)
        if not old_job or not new_job:
            return err(404, "One or both reports have expired or been deleted.", code="job_not_found")
        if old_job.status != "done" or new_job.status != "done" or not old_job.report or not new_job.report:
            return err(409, "Both reports must finish before comparing.", code="not_ready")
        return JSONResponse(compare_reports(old_job.report, new_job.report))

    async def law(request: Request):
        entry_id = request.path_params["entry_id"]
        if not re.fullmatch(r"[A-Za-z0-9-]+", entry_id):
            return err(400, "Invalid provision id.", code="invalid_provision_id")
        if entry_id.startswith("REF-"):
            ref = default_refset().get(entry_id)
            if ref is None:
                return err(404, "Unknown provision.", code="unknown_provision")
            c = citation(entry_id)
            return JSONResponse({
                "id": entry_id,
                "title": ref["pattern"],
                "act": "Fairness reference pattern",
                "section": entry_id,
                "authority_type": ref.get("authority_type", "reference_pattern"),
                "rule": ref["why_it_matters"],
                "check_hint": ref.get("ask", ""),
                "parties_can_contract_out": "n/a",
                "verification_status": "fairness_reference",
                "source_url": None,
                "review_required": False,
                "text": None,
                "text_source": "verified_summary",
                "citation": c.model_dump(),
            })
        entry = default_lawset().get(entry_id)
        if entry is None:
            return err(404, "Unknown provision.", code="unknown_provision")
        c = citation(entry_id)
        path = LAW_TEXT_DIR / f"{entry_id}.md"
        official = path.read_text(encoding="utf-8") if path.exists() else None
        url = entry["source_url"][0] if isinstance(entry["source_url"], list) else entry["source_url"]
        return JSONResponse({
            "id": entry_id,
            "title": c.title,
            "act": entry["act"],
            "section": entry["section"],
            "authority_type": entry["authority_type"],
            "rule": entry["rule"],
            "check_hint": entry.get("check_hint", ""),
            "parties_can_contract_out": entry.get("parties_can_contract_out", ""),
            "verification_status": entry["verification_status"],
            "source_url": url,
            "review_required": bool(entry.get("review_required")),
            "text": official,
            "text_source": "official_file" if official is not None else "verified_summary",
            "citation": c.model_dump(),
        })

    async def coverage_route(request: Request):
        return JSONResponse(lawset_coverage())

    async def ask_route(request: Request):
        from pipeline.ask import ask
        ip = request.client.host if request.client else "?"
        allowed, retry_after = state.allow_with_retry(ip, "ask")
        if not allowed:
            return err(
                429,
                f"Too many questions from this device. Try again in {retry_after} seconds.",
                code="rate_limited",
                headers={"Retry-After": str(retry_after)},
            )
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return err(400, "Invalid JSON request body.", code="invalid_json")
        if not isinstance(body, dict):
            return err(400, "Request body must be a JSON object.", code="invalid_json")
        try:
            req_data = AskRequest.model_validate(body)
        except ValidationError as exc:
            return _validation_err(exc, status=400)
        job = state.store.get(req_data.job_id)
        if not job or job.status != "done":
            return err(404, "Report not found.", code="report_not_found")
        if job.ask_count >= MAX_ASK_PER_JOB:
            return err(429, f"Maximum of {MAX_ASK_PER_JOB} questions per report reached.", code="question_limit_reached")
        job.ask_count += 1
        q = req_data.question
        lang = req_data.lang
        if lang != "en" and state.translator and detect_language(q):
            q = await _run_model(state.translator.to_english, q)
        try:
            ans = await _run_model(ask, job.report, q, state.llm)
        except LLMUnavailable as e:
            return err(503, f"The local model is not available: {e}", code="llm_unavailable")
        if lang != "en" and state.translator:
            ans.answer = await _run_model(state.translator.translate, ans.answer, lang)
            if ans.false_premise:
                ans.false_premise = await _run_model(state.translator.translate, ans.false_premise, lang)
        return JSONResponse(ans.model_dump(mode="json"))

    async def myths_list(request: Request):
        from pipeline.myths import _to_card, load_myths
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        cards = [_to_card(item) for item in load_myths()]
        if lang != "en" and state.translator:
            for c in cards:
                c.claim = await _run_model(state.translator.translate, c.claim, lang)
                c.verdict_text = await _run_model(state.translator.translate, c.verdict_text, lang)
                if c.caveat:
                    c.caveat = await _run_model(state.translator.translate, c.caveat, lang)
        return JSONResponse({"myths": [c.model_dump(mode="json") for c in cards]})

    async def myths_check(request: Request):
        from pipeline.ask import ask
        from pipeline.myths import match_myth
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return err(400, "Invalid JSON request body.", code="invalid_json")
        if not isinstance(body, dict):
            return err(400, "Request body must be a JSON object.", code="invalid_json")
        try:
            req_data = MythCheckRequest.model_validate(body)
        except ValidationError as exc:
            return _validation_err(exc, status=400)
        q = req_data.claim
        lang = req_data.lang
        if lang != "en" and state.translator and detect_language(q):
            q = await _run_model(state.translator.to_english, q)
        matched = match_myth(q)
        if matched is not None:
            if lang != "en" and state.translator:
                matched.claim = await _run_model(state.translator.translate, matched.claim, lang)
                matched.verdict_text = await _run_model(state.translator.translate, matched.verdict_text, lang)
                if matched.caveat:
                    matched.caveat = await _run_model(state.translator.translate, matched.caveat, lang)
            return JSONResponse({"matched": True, **matched.model_dump(mode="json"), "fallback_ask": None})
        if req_data.job_id:
            job = state.store.get(req_data.job_id)
            if job and job.status == "done":
                try:
                    ans = await _run_model(ask, job.report, q, state.llm)
                except LLMUnavailable as e:
                    return err(503, f"The local model is not available: {e}", code="llm_unavailable")
                if lang != "en" and state.translator:
                    ans.answer = await _run_model(state.translator.translate, ans.answer, lang)
                return JSONResponse({"matched": False, "fallback_ask": ans.model_dump(mode="json")})
        return JSONResponse({
            "matched": False,
            "fallback_ask": None,
            "message": "No common myth matched that claim. Add your agreement to ask about specific clauses.",
        })

    def _health_sync() -> dict:
        out = {"llm": {}, "translator": {}, "ocr": {}, "job_timeout_s": job_timeout_s()}
        try:
            c = state.llm
            out["llm"] = {"provider": c.provider, "model": c.model, "ok": True}
            if c.provider == "ollama":
                models = c.ping()
                if not any(m == c.model or m.split(":")[0] == c.model for m in models):
                    out["llm"].update(ok=False, message=f"Model not installed. Run: ollama pull {c.model}")
                elif hasattr(c, "ps"):
                    for rm in c.ps():
                        rname = rm.get("name", "")
                        if rname == c.model or rname.split(":")[0] == c.model:
                            sz = int(rm.get("size") or 0)
                            vram = int(rm.get("size_vram") or 0)
                            out["llm"]["size_bytes"] = sz
                            out["llm"]["vram_bytes"] = vram
                            out["llm"]["cpu_spill"] = sz > 0 and (sz - vram) > 256 * 1024 * 1024
                            break
        except LLMUnavailable as e:
            out["llm"] = {"ok": False, "message": str(e)}
        t = state.translator
        out["translator"] = {"ok": t is not None, "name": getattr(t, "name", None), "message": state.translator_error}
        from ingest.document import ocr_languages, tesseract_available
        avail = tesseract_available()
        out["ocr"] = {"ok": avail, "languages": ocr_languages() if avail else None}
        return out

    async def health(request: Request):
        return JSONResponse(await run_in_threadpool(_health_sync))

    async def demo_sample(request: Request):
        sample_p = ROOT / "tests" / "fixtures" / "sample_agreement.txt"
        text = sample_p.read_text(encoding="utf-8") if sample_p.exists() else (
            "SYNTHETIC TEST AGREEMENT - not a real agreement.\n\n"
            "1. The tenancy shall be for a period of 11 months commencing from 1st June 2026.\n\n"
            "2. The Lessee shall pay a monthly rent of Rs. 25,000/- per month.\n\n"
            "3. The Lessee has paid a security deposit of Rs. 2,50,000/-."
        )
        return JSONResponse({"text": text, "synthetic": True, "area": "bengaluru", "year": "2019", "use": "residential"})

    async def evidence_route(request: Request):
        from eval.aggregate import aggregate_baseline_reviews

        cov = lawset_coverage()
        ver = compute_lawset_version()
        sum_p = ROOT / "eval" / "results" / "summary.json"
        payload: dict = {
            "available": sum_p.exists(),
            "lawset_version": ver,
            "coverage": cov,
            "hallucinated_citations_invariant": "0 by construction (every flag must cite a verified law-set ID, pass pipeline/validator.py, and match an exact verbatim quote).",
            "how_to": "Run: python eval/run_eval.py --mode fake",
            "baseline": [],
            "baseline_comparison": aggregate_baseline_reviews(),
        }
        if sum_p.exists():
            try:
                payload["summary"] = json.loads(sum_p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload["available"] = False
        b_dir = ROOT / "eval" / "baseline_web"
        if b_dir.exists():
            import csv
            for f in sorted(b_dir.glob("*.csv")):
                try:
                    with f.open(encoding="utf-8", newline="") as fh:
                        for row in csv.DictReader(fh):
                            ans = (row.get("baseline_answer") or "").strip()
                            if ans:
                                payload["baseline"].append({
                                    "id": row.get("id", ""),
                                    "prompt": row.get("prompt", ""),
                                    "baseline_answer": ans,
                                    "notes": row.get("notes", ""),
                                })
                except OSError:
                    continue
        return JSONResponse(payload)

    async def baseline_route(request: Request):
        ev = await evidence_route(request)
        data = json.loads(ev.body.decode("utf-8"))
        return JSONResponse({"entries": data.get("baseline", [])})

    async def help_route(request: Request):
        hp = ROOT / "data" / "help_contacts.json"
        if not hp.exists():
            return err(404, "Help contacts not configured.", code="not_found")
        return JSONResponse(json.loads(hp.read_text(encoding="utf-8")))

    async def spa_index(request: Request):
        idx = WEB / "index.html"
        if idx.exists():
            return HTMLResponse(idx.read_text(encoding="utf-8"))
        return err(404, "Web UI not found.", code="not_found")

    async def _http_exception_handler(request: Request, exc: StarletteHTTPException):
        return err(exc.status_code, str(exc.detail or "Request error."), code="http_error")

    async def _unhandled_exception_handler(request: Request, exc: Exception):
        log.exception("Unhandled error on %s", request.url.path)
        return err(500, "Something went wrong on the server.", code="internal_error")

    routes = [
        Route("/api/analyze", analyze, methods=["POST"]),
        Route("/api/jobs/{job_id}", job_status),
        Route("/api/jobs/{job_id}/cancel", cancel_job, methods=["POST"]),
        Route("/api/jobs/{job_id}/text", job_text),
        Route("/api/reports/{job_id}", report, methods=["GET"]),
        Route("/api/reports/{job_id}", delete_report, methods=["DELETE"]),
        Route("/api/reports/{job_id}/share", share),
        Route("/api/reports/{job_id}/share.txt", share_text),
        Route("/api/reports/{job_id}/print", print_report_route),
        Route("/api/reports/{job_id}/calendar.ics", calendar_ics),
        Route("/api/reports/{job_id}/facts", facts_edit, methods=["POST"]),
        Route("/api/reports/{job_id}/negotiate", negotiate_route, methods=["POST"]),
        Route("/api/compare", compare_route, methods=["POST"]),
        Route("/api/law/{entry_id}", law),
        Route("/api/coverage", coverage_route),
        Route("/api/myths", myths_list),
        Route("/api/myths/check", myths_check, methods=["POST"]),
        Route("/api/ask", ask_route, methods=["POST"]),
        Route("/api/demo", demo_sample),
        Route("/api/evidence", evidence_route),
        Route("/api/baseline", baseline_route),
        Route("/api/help", help_route),
        Route("/api/health", health),
        Route("/evidence", spa_index),
        Route("/help", spa_index),
        Route("/condition", spa_index),
        Route("/compare", spa_index),
    ]
    if WEB.exists():
        routes.append(Mount("/", StaticFiles(directory=WEB, html=True), name="web"))
    app = Starlette(
        routes=routes,
        exception_handlers={StarletteHTTPException: _http_exception_handler, Exception: _unhandled_exception_handler},
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.state.rr = state
    return app


def _flagged(report):
    for c in report.clauses:
        for f in c.flags:
            yield c, f
    for f in report.agreement_flags:
        yield None, f


def share_message(report, lang: str = "en") -> str:
    head = SHARE_HEADING.get(lang) or "Questions before signing the rental agreement"
    lines = [head, ""]
    for n, (c, f) in enumerate(_flagged(report), 1):
        where = f"Clause {c.number or c.index}: " if c else ""
        lines.append(f"{n}. {where}{f.explanation.ask}")
    lines += ["", "(RentRight: information, not legal advice.)"]
    return "\n".join(lines)


def share_sheet(en, other=None, lang: str = "en") -> str:
    """A one-page printable question list, in English and optionally one other language."""
    if lang not in LANG_CODES:
        raise ValueError(f"Unsupported language: {lang!r}")
    rows = []
    other_flags = list(_flagged(other)) if other else []
    for i, (c, f) in enumerate(_flagged(en)):
        of = other_flags[i][1] if i < len(other_flags) else None
        where = f"Clause {c.number or c.index}" if c else "Whole agreement"
        meta = f"{where} · {f.label_text}" + (f" / {of.label_text}" if of else "")
        parts = [
            tag("p", meta, class_="meta"),
            tag("p", f.explanation.ask, class_="q"),
        ]
        if of:
            parts.append(tag("p", of.explanation.ask, class_="q", lang=lang))
        cites = "; ".join(x.title for x in f.citations if x.kind == "law")
        if cites:
            parts.append(tag("p", cites, class_="cite"))
        rows.append(tag("li", "".join(parts), raw=True))
    k = en.key_facts

    def money(v):
        return f"Rs. {v:,.0f}" if v else "not stated"

    facts = (f"Rent {money(k.monthly_rent)} · Deposit {money(k.deposit)}"
             f"{f' ({k.deposit_months:g} months)' if k.deposit_months else ''}"
             f"{f' · Lock-in {k.lock_in_months} months' if k.lock_in_months else ''}")
    heading = SHARE_HEADING.get(lang) if other else None
    scope = en.scope_note or ""
    body_parts = [tag("h1", "Ask before signing")]
    if heading:
        body_parts.append(tag("p", heading, class_="sub", lang=lang))
    body_parts.append(tag("p", facts, class_="sub"))
    if getattr(en, "edited_facts", None):
        ed_txt = "; ".join(f"{e['field']}: {e['new_value']} (edited by you)" for e in en.edited_facts)
        body_parts.append(tag("p", f"Facts edited by you: {ed_txt}", class_="sub"))
    body_parts.append(tag("ol", "".join(rows) or tag("li", "No questions: nothing was flagged."), raw=True))
    footer_inner = esc(scope + (" " if scope else "") + en.disclaimer)
    if other:
        footer_inner += "<br>" + tag("span", other.disclaimer, lang=lang)
    body_parts.append(tag("footer", footer_inner, raw=True))
    body_parts.append(tag("p", tag("button", "Print / save as PDF", type="button", id="print-btn"), raw=True))
    style = (
        'body{font-family:"Noto Sans","Noto Sans Kannada","Noto Sans Devanagari","Noto Sans Telugu",'
        '"Noto Sans Tamil","Noto Sans Malayalam",Arial,sans-serif;max-width:720px;margin:24px auto;'
        "padding:0 16px;color:#1a1a1a}"
        "h1{font-size:22px;margin:0 0 4px}.sub{color:#555;margin:0 0 16px}ol{padding-left:20px}"
        "li{margin:0 0 14px}.meta{font-size:13px;color:#555;margin:0}.q{margin:2px 0;font-size:16px}"
        ".cite{font-size:12px;color:#2f5597;margin:2px 0}footer{font-size:12px;color:#555;"
        "border-top:1px solid #ddd;padding-top:8px}button{font-size:15px;padding:8px 14px}"
        "@media print{button{display:none}}"
    )
    return html_document("Ask before signing", "".join(body_parts), lang="en", style=style, scripts=("/print.js",))


def main():
    import socket

    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    port = int(os.getenv("PORT", "8000"))
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        lan = s.getsockname()[0]
        s.close()
    except OSError:
        lan = "127.0.0.1"
    url = f"http://{lan}:{port}"
    print(f"\nRentRight is running.\n  On this laptop: http://localhost:{port}\n  On a phone (same Wi-Fi): {url}\n")
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(url)
        q.print_ascii(invert=True)
    except ImportError:
        pass
    uvicorn.run(create_app(), host="0.0.0.0", port=port, log_level="warning")


if __name__ == "__main__":
    main()
