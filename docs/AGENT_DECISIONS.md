# Agent Decisions Log

## Baseline Test Run (before WP-00 changes)
- Command: `.\.venv\Scripts\python.exe -m pytest -q` (with Python 3.11.9 in `.venv`)
- Result: **98 passed, 6 skipped, 1 failed** (total 105 tests)
- Why it differs from "105 passed":
  - Tesseract OCR binary is not installed on this Windows machine (`tesseract_available()` is `False`).
  - 6 OCR tests skipped due to `@unittest.skipUnless(tesseract_available(), "Tesseract not installed")`:
    - `tests/test_api.py::TestAPI::test_photo_upload_boxes_and_deletion`
    - `tests/test_ingest.py::TestOCR::test_clean_photo_reads_accurately`
    - `tests/test_ingest.py::TestOCR::test_skewed_photo_still_reads`
    - `tests/test_ingest.py::TestOCR::test_blurry_photo_flagged`
    - `tests/test_ingest.py::TestOCR::test_word_boxes_cover_a_phrase`
    - `tests/test_ingest.py::TestOCR::test_scanned_pdf_uses_ocr`
  - 1 test failed (`tests/test_api.py::TestAPI::test_failed_job_still_deletes_uploads`) because `blank.png` failed with `"Tesseract OCR is not installed, so photos cannot be read."` instead of `"No readable agreement text was found..."` when Tesseract is absent.
  - Also note: running `pytest` inside the restricted terminal sandbox without `BypassSandbox: true` fails 7 socket-binding tests in `test_api.py` and `test_llm.py` with `WinError 10013` (loopback port binding requires elevated sandbox permission).

## Default Choices Logged
- **WP-00**: Created `.venv` with Python 3.11.9; initialized local git repository at baseline commit `1028a5f` so per-WP commits and `git diff` work cleanly.
- **WP-00**: Added `pyyaml` to `requirements-dev.txt` and `pyproject.toml` `[project.optional-dependencies].dev` so `.github/workflows/ci.yml` can be parsed and validated by `tests/test_meta.py`.
- **WP-00**: Added `.pytest_cache/` and `.ruff_cache/` to `.gitignore`.
- **WP-00**: Installed `playwright` (and Chromium cache exists in `%LOCALAPPDATA%\ms-playwright`) and `axe-playwright-python`; pinned `hypothesis>=6.100,<6.140` because `hypothesis>=6.140` ships a compiled `_native` `.pyd` blocked by Windows App Control on this machine.
- **WP-00**: Updated `tests/test_api.py::test_failed_job_still_deletes_uploads` to accept the missing-Tesseract error when `tesseract_available()` is False (while still asserting upload directory deletion), keeping `"No readable"` asserted whenever Tesseract is present.
- **WP-02**: Updated `tests/test_api.py::test_rejects_bad_requests` for invalid `area="mars"` from 400 to 422 per WP-02 (`AnalyzeRequest` returns 422 with `field`).
- **WP-05**: Updated `tests/test_api.py::test_failed_job_still_deletes_uploads` to read `s["error"]["message"]` per WP-05 structured job error shape.
- **WP-11**: Updated `tests/test_i18n.py::TestReportTranslation` expectations for Clause 7 (`CA-74`, `review_required: true`) from `"Conflicts with law"` to `"May conflict with law (lawyer check pending)"` per WP-11 / F-15.
