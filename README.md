# RentRight

Local-first residential rental agreement reviewer for tenants in Bengaluru and across Karnataka.

RentRight reads a rental agreement (photos, scanned PDFs, DOCX, or pasted text), checks key numbers against statutory thresholds and model-law benchmarks, flags one-sided clauses, spots missing terms, computes move-in/move-out costs and calendar dates, drafts polite negotiation wording, answers common tenancy myths from a fixed verified set, and explains findings in English, Kannada, Hindi, Telugu, Tamil, or Malayalam. It informs tenants; **it is not legal advice**.

## What RentRight does — and what is NOT proven

- **Verified safeguards**: Every legal flag cites a fixed entry from [legal_reference_set.json](data/legal_reference_set.json) or [reference_patterns.json](data/reference_patterns.json), passes `pipeline/validator.py`, and must match exact quoted words in your agreement. Deterministic math, dates, applicability gating (`pipeline/gate.py`), statutory rules (`pipeline/rules.py`), vague-wording notes (`pipeline/wording.py`), and missing-topic gaps (`pipeline/gaps.py`) run without any LLM.
- **Not proven and must stay labelled so**: Real Ollama quality and speed, real IndicTrans2 output, OCR of Kannada, Telugu, Tamil and Malayalam photographs, the correctness of every drafted translation, and the 11 `review_required` law entries. This repository builds the offline verification and human-review harness to evaluate and audit them honestly rather than claiming unverified accuracy.

## Install & Run on Windows (works in paths with spaces and brackets)

```powershell
Set-Location "D:\Your Folder [copy]\rentright"
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

Open `http://localhost:8000` (check diagnostics first with `.\.venv\Scripts\python.exe tools/doctor.py`). See [Troubleshooting](docs/TROUBLESHOOTING.md) for Ollama, Tesseract language packs (`eng`, `kan`, `hin`, `tel`, `tam`, `mal`), and IndicTrans2 setup.

## Privacy Defaults & Data Handling

Details live in [docs/PRIVACY.md](docs/PRIVACY.md) and match `.env.example` defaults:
- `RENTRIGHT_STRICT_LOCAL=1` (blocks cloud providers unless explicitly opted in).
- `LLM_CACHE=off` (nothing written to `.cache/llm/` unless enabled; cached entries expire after `CACHE_TTL_HOURS=24`).
- `RETENTION_HOURS=24` and `MAX_PREVIEW_MB=500` (in-memory reports and page images only; uploaded files are shredded immediately after reading).
- All personal identifiers (`[TENANT]`, `[LANDLORD]`, `[PHONE]`, `[AADHAAR]`, `[PAN]`, `[EMAIL]`, `[ADDRESS]`) are masked before any model call.

## Key Routes & Features

- `/` — Start screen (Photos / PDF & DOCX / Paste + preflight checks), Progress screen (queue, ETA, cancel, early preview), Report screen (`Which law protects me?`, editable `Confirm facts`, `Ask for these first`, clause filters/search/bilingual toggle, `Gaps`, `Money view`, `.ics` Calendar, `Words you can use` negotiation builder, `Myth check`, `Privacy and safety receipt`).
- `/evidence` (`GET /api/evidence`) — Measured evaluation summary, zero-hallucination invariant, and human-scored comparison against ChatGPT/Gemini/Claude.
- `/help` (`GET /api/help`) — Verified NALSA (`tel:15100`) and KSLSA legal aid contacts (`data/help_contacts.json`) and document checklist.
- `GET /api/reports/{job_id}/print?lang=xx&large=1` — Self-contained offline A4 printable report.

## Tests & Verification Commands

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m eval.run_eval --mode fake
.\.venv\Scripts\python.exe tools/lawset_lint.py
.\.venv\Scripts\python.exe tools/check_py311.py
.\.venv\Scripts\python.exe tools/verify_all.py
```

## Project Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [5-Minute Demo Walkthrough](docs/DEMO_SCRIPT.md)
- [Privacy Policy & Data Handling](docs/PRIVACY.md)
- [Evaluation Protocol & Gold Set](docs/EVAL_PROTOCOL.md)
- [Lawyer Review Sheet (11 pending entries)](docs/LAWYER_REVIEW.md)
- [Native-Speaker UI Translation Review](docs/NATIVE_REVIEW.md)
- [Troubleshooting & Setup](docs/TROUBLESHOOTING.md)
- [Implementation Plan](docs/IMPLEMENTATION_PLAN.md)
- [Agent Decisions Log](docs/AGENT_DECISIONS.md)
- [Blocked / Host Limits](docs/BLOCKED.md)
