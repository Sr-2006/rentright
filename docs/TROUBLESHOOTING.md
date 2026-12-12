# RentRight Troubleshooting Guide

Common setup and runtime issues seen in this repository and how to resolve each one cleanly.

## 1. PowerShell path errors with spaces or brackets (`D:\RentRight (1)\rentright`)
- **Symptom**: `Set-Location` or script invocation splits at spaces or treats `(1)` as a subexpression.
- **Fix**: Always quote paths (`cd "D:\RentRight (1)\rentright"` and `"$PSScriptRoot"`). In Python subprocesses, always pass a list of strings (never `shell=True`).

## 2. Python 3.11 f-string backslash SyntaxError
- **Symptom**: `SyntaxError: f-string expression part cannot include a backslash` on Python 3.11 (works on 3.12+).
- **Fix**: Never place `\n` or backslash escapes inside `{...}` in an f-string. Assign the string/join outside the f-string first, then run `python tools/check_py311.py`.

## 3. Stale copy in an old folder or stale `.venv`
- **Symptom**: Running edits that seem to have no effect, or importing an old `.venv`.
- **Fix**: Confirm your current working directory matches the repo root (`pwd`) and recreate or reactivate `.venv`. Delete stale `__pycache__` or `.cache` if switching branches.

## 4. Rate limit (`429`) or large upload looking like a hang
- **Symptom**: `/api/ask` or `/api/analyze` pauses cleanly or returns HTTP `429` with a `Retry-After` header.
- **Fix**: Check `GET /api/health` and inspect HTTP status / `Retry-After`. For queued jobs, watch the live progress card or cancel cleanly via `POST /api/jobs/{id}/cancel`.

## 5. Ollama not running or model not pulled
- **Symptom**: `python -m pipeline.warmup` or `python -m pipeline.doctor` reports Ollama unreachable or model missing; the web UI displays the degraded offline mode banner.
- **Fix**: Install Ollama (`https://ollama.com/download`), start it (`ollama serve`), pull the configured model (`ollama pull qwen2.5:7b-instruct`), or continue in deterministic degraded mode.

## 6. Tesseract binary or Indian language packs missing on Windows
- **Symptom**: Image/scanned PDF upload says Tesseract is not installed or Indian script packs (`kan`, `hin`, `tel`, `tam`, `mal`) are missing.
- **Fix**: Install Tesseract (`winget install UB-Mannheim.TesseractOCR`), select the Indian script packs during setup (or place `.traineddata` files in `C:\Program Files\Tesseract-OCR\tessdata`), or set `TESSERACT_CMD` in `.env`.
