# Blocked / Not Verified Here

Items that cannot be verified on this machine (or external dependencies unavailable) are recorded here honestly, never silently passed.

- **Tesseract OCR & Indic language packs (`eng`, `kan`, `hin`, `tel`, `tam`, `mal`)**: Tesseract OCR binary is not installed on this Windows machine. Tests requiring `tesseract_available()` or `requires_tesseract_packs` skip or report `NOT VERIFIED HERE`.
- **Real Ollama LLM (`--mode live`, `tools/record_cassette.py`)**: Live evaluation with an actual local Ollama model is not executed unless `RR_LIVE=1` and a model is configured in `.env`.
- **Real IndicTrans2 model**: `requirements-translation.txt` (`torch`, `transformers`, `IndicTransToolkit`) is not installed in `.venv` for offline CI; tests use `FakeTranslator`.
- **Human reviews**: Native-speaker translation review (`docs/NATIVE_REVIEW.md`) and law-student review (`docs/LAWYER_REVIEW.md`) require human sign-off.
- **Unmarked non-Latin personal names (WP-03)**: Non-Latin names preceded by script honorifics or relation words listed in `i18n/languages.py` are masked; bare non-Latin names without honorifics or relation words are not reliably distinguishable from common nouns and remain a known limitation.
- **HEIC native codec (`pillow-heif`) on this Windows host (WP-07)**: Windows Application Control blocks loading `_pillow_heif.cp311-win_amd64.pyd` inside `.venv`; `ingest/document.py` catches `OSError`/`ImportError` and returns a friendly 400 error asking the user to share as JPEG. Full HEIC decoding is verified in Linux CI.
