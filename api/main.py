"""RentRight API and web app server (Starlette).

Run:  python -m api.main            (serves on 0.0.0.0:8000; phones on the same Wi-Fi can open it)
"""
import logging
import os
import time
from collections import defaultdict, deque
from pathlib import Path

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from i18n.languages import CODES as LANG_CODES
from i18n.languages import LANGUAGES
from i18n.languages import detect as detect_language
from i18n.translate import SHARE_HEADING
from pipeline.llm import LLMError, LLMUnavailable, get_client
from pipeline.report import LAW_TEXT_DIR, citation
from pipeline.run import Answers, analyse

from .html_builder import esc, html_document, tag
from .jobs import Job, JobStore, new_upload_dir, remove_upload_dir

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
ALLOWED_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
AREAS = {"bengaluru", "other_corporation", "city_municipal_council", "other"}
USES = {"residential", "commercial", "other_non_residential"}


class State:
    def __init__(self, llm=None, translator=None):
        self.store = JobStore()
        self._llm = llm
        self._translator = translator
        self.translator_error: str | None = None
        self.hits: dict[str, deque] = defaultdict(deque)
        self.rate = int(os.getenv("RATE_LIMIT_PER_HOUR", "10"))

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
            except Exception as e:
                self.translator_error = str(e)
                log.warning("translator unavailable: %s", e)
        return self._translator

    def allow(self, ip: str) -> bool:
        now, q = time.time(), self.hits[ip]
        while q and q[0] < now - 3600:
            q.popleft()
        if len(q) >= self.rate:
            return False
        q.append(now)
        return True


def err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def _answers(form) -> Answers:
    def num(name, cast):
        v = (form.get(name) or "").strip().replace(",", "")
        return cast(v) if v else None
    area = form.get("area") or "bengaluru"
    use = form.get("use") or "residential"
    if area not in AREAS or use not in USES:
        raise ValueError("Unknown area or use.")
    return Answers(area=area, use=use, monthly_rent=num("rent", float), completion_year=num("year", int))


def process(state: State, job: Job, paths: list[Path], text: str | None, answers: Answers, updir: Path | None):
    def stage(s):
        job.stage = s
    job.status = "running"
    doc = None
    try:
        if paths:
            from ingest import read_document
            stage("reading_pages")
            doc = read_document(paths)
            job.warnings += doc.warnings
            job.pages = [{"index": p.index, "image": p.preview_b64(), "ok": p.ok, "problem": p.problem}
                         for p in doc.pages]
            text = doc.text
        remove_upload_dir(updir)  # the files are no longer needed once read
        updir = None
        if not text or len(text.strip()) < 40:
            raise ValueError("No readable agreement text was found. Try clearer photos or paste the text.")
        report = analyse(text, answers, state.llm, state.translator, "en", on_stage=stage)
        if doc and doc.words:
            for c in report.clauses:
                if c.original_text is None:
                    job.boxes[f"c{c.index}"] = doc.boxes_for_span(c.start, c.end)
                for j, f in enumerate(c.flags):
                    if f.doc_span:
                        job.boxes[f"f{c.index}-{j}"] = doc.boxes_for_span(*f.doc_span)
        job.report = report
        if job.language != "en" and state.translator:
            stage("translating")
            job.translated[job.language] = state.translator.translate_report(report, job.language)
        job.status, job.stage = "done", "done"
    except LLMUnavailable as e:
        job.status, job.error = "failed", f"The local model is not available: {e}"
    except (LLMError, ValueError, RuntimeError) as e:
        job.status, job.error = "failed", str(e)
    except Exception as e:  # never leak a stack trace to the phone
        log.exception("job %s failed", job.id)
        job.status, job.error = "failed", f"Something went wrong while reading the agreement ({type(e).__name__})."
    finally:
        remove_upload_dir(updir)


def create_app(llm=None, translator=None) -> Starlette:
    state = State(llm, translator)

    async def analyze(request: Request):
        ip = request.client.host if request.client else "?"
        if int(request.headers.get("content-length") or 0) > MAX_BYTES:
            return err(413, "Files are too large (20 MB maximum).")
        if not state.allow(ip):
            return err(429, "Too many checks from this device in the last hour. Please try again later.")
        try:
            form = await request.form(max_files=MAX_FILES + 1, max_fields=20, max_part_size=MAX_BYTES)
        except Exception:
            return err(400, f"Could not read the upload (at most {MAX_FILES} files, 20 MB).")
        try:
            return await _accept(form)
        finally:
            await form.close()

    async def _accept(form):
        files = [f for f in form.getlist("files") if getattr(f, "filename", None)]
        text = (form.get("text") or "").strip() or None
        language = form.get("language") or "en"
        if language not in LANG_CODES:
            return err(400, f"Language must be one of: {', '.join(LANG_CODES)}.")
        if len(files) > MAX_FILES:
            return err(400, f"At most {MAX_FILES} pages.")
        if not files and not text:
            return err(400, "Add photos, a PDF, or paste the agreement text.")
        try:
            answers = _answers(form)
        except ValueError as e:
            return err(400, str(e))
        updir, paths = None, []
        if files:
            updir = new_upload_dir()
            total = 0
            for i, f in enumerate(files):
                ext = Path(f.filename).suffix.lower()
                if ext not in ALLOWED_EXT:
                    remove_upload_dir(updir)
                    return err(400, f"Unsupported file: {f.filename}. Use photos (JPG, PNG, HEIC) or PDF.")
                data = await f.read()
                total += len(data)
                if total > MAX_BYTES:
                    remove_upload_dir(updir)
                    return err(413, "Files are too large (20 MB maximum).")
                p = updir / f"{i:02d}{ext}"
                p.write_bytes(data)
                paths.append(p)
        job = state.store.new(language)
        state.store.submit(process, state, job, paths, text, answers, updir)
        return JSONResponse({"job_id": job.id}, status_code=202)

    async def job_status(request: Request):
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This check has expired or does not exist.")
        return JSONResponse({"status": job.status, "stage": job.stage, "error": job.error,
                             "warnings": job.warnings})

    def _report(job: Job, lang: str):
        if lang == "en" or lang not in LANG_CODES:
            return job.report
        if lang not in job.translated and state.translator:
            job.translated[lang] = state.translator.translate_report(job.report, lang)
        return job.translated.get(lang, job.report)

    def _done(request) -> Job | JSONResponse:
        job = state.store.get(request.path_params["job_id"])
        if not job:
            return err(404, "This report has expired or was deleted.")
        if job.status != "done":
            return err(409, "The report is not ready yet.")
        return job

    def _validated_lang(raw_lang: str | None, default: str) -> str | JSONResponse:
        lang = default if raw_lang is None else raw_lang
        if lang not in LANG_CODES:
            return err(400, f"Language must be one of: {', '.join(LANG_CODES)}.")
        return lang

    async def report(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        rep = _report(job, lang)
        return JSONResponse({"report": rep.model_dump(mode="json"), "pages": job.pages, "boxes": job.boxes,
                             "translation_available": state.translator is not None,
                             "languages": {c: lg.native_name for c, lg in LANGUAGES.items()},
                             "translator_error": state.translator_error})

    async def delete_report(request: Request):
        ok = state.store.delete(request.path_params["job_id"])
        return JSONResponse({"deleted": ok})

    async def share(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        if request.query_params.get("lang") is None:
            lang = job.language if job.language in LANG_CODES else "en"
        other = _report(job, lang) if lang != "en" and state.translator else None
        return HTMLResponse(share_sheet(job.report, other, lang))

    async def share_text(request: Request):
        lang = _validated_lang(request.query_params.get("lang"), "en")
        if isinstance(lang, JSONResponse):
            return lang
        job = _done(request)
        if isinstance(job, JSONResponse):
            return job
        return PlainTextResponse(share_message(_report(job, lang), lang))

    async def law(request: Request):
        entry_id = request.path_params["entry_id"]
        try:
            c = citation(entry_id)
        except Exception:
            return err(404, "Unknown provision.")
        path = LAW_TEXT_DIR / f"{entry_id}.md"
        text = path.read_text(encoding="utf-8") if entry_id.replace("-", "").isalnum() and path.exists() else None
        return JSONResponse({"citation": c.model_dump(), "text": text})

    async def ask_route(request: Request):
        from pipeline.ask import ask
        body = await request.json()
        job = state.store.get(body.get("job_id", ""))
        if not job or job.status != "done":
            return err(404, "Report not found.")
        q = (body.get("question") or "").strip()
        if not q:
            return err(400, "Type a question.")
        lang = body.get("lang", "en")
        if lang != "en" and state.translator and detect_language(q):
            q = state.translator.to_english(q)
        try:
            ans = ask(job.report, q, state.llm)
        except LLMUnavailable as e:
            return err(503, f"The local model is not available: {e}")
        if lang != "en" and state.translator:
            ans.answer = state.translator.translate(ans.answer, lang)
            if ans.false_premise:
                ans.false_premise = state.translator.translate(ans.false_premise, lang)
        return JSONResponse(ans.model_dump(mode="json"))

    async def health(request: Request):
        out = {"llm": {}, "translator": {}, "ocr": {}}
        try:
            c = state.llm
            out["llm"] = {"provider": c.provider, "model": c.model, "ok": True}
            if c.provider == "ollama":
                models = c.ping()
                if not any(m == c.model or m.split(":")[0] == c.model for m in models):
                    out["llm"].update(ok=False, message=f"Model not installed. Run: ollama pull {c.model}")
        except LLMUnavailable as e:
            out["llm"] = {"ok": False, "message": str(e)}
        t = state.translator
        out["translator"] = {"ok": t is not None, "name": getattr(t, "name", None), "message": state.translator_error}
        from ingest.document import ocr_languages, tesseract_available
        out["ocr"] = {"ok": tesseract_available(), "languages": ocr_languages() if tesseract_available() else None}
        return JSONResponse(out)

    routes = [
        Route("/api/analyze", analyze, methods=["POST"]),
        Route("/api/jobs/{job_id}", job_status),
        Route("/api/reports/{job_id}", report, methods=["GET"]),
        Route("/api/reports/{job_id}", delete_report, methods=["DELETE"]),
        Route("/api/reports/{job_id}/share", share),
        Route("/api/reports/{job_id}/share.txt", share_text),
        Route("/api/law/{entry_id}", law),
        Route("/api/ask", ask_route, methods=["POST"]),
        Route("/api/health", health),
    ]
    if WEB.exists():
        routes.append(Mount("/", StaticFiles(directory=WEB, html=True), name="web"))
    app = Starlette(routes=routes)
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
