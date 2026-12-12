# Blocked / Not Verified Here

Items that cannot be verified on this machine (or external dependencies unavailable) are recorded here honestly, never silently passed.

- **Tesseract OCR & Indic language packs (`eng`, `kan`, `hin`, `tel`, `tam`, `mal`)**: Tesseract OCR binary is not installed on this Windows machine. Tests requiring `tesseract_available()` or `requires_tesseract_packs` skip or report `NOT VERIFIED HERE`.
- **Real Ollama LLM (`--mode live`, `tools/record_cassette.py`)**: Live evaluation with an actual local Ollama model is not executed unless `RR_LIVE=1` and a model is configured in `.env`.
- **Real IndicTrans2 model**: `requirements-translation.txt` (`torch`, `transformers`, `IndicTransToolkit`) is not installed in `.venv` for offline CI; tests use `FakeTranslator`.
- **Human reviews**: Native-speaker translation review (`docs/NATIVE_REVIEW.md`) and law-student review (`docs/LAWYER_REVIEW.md`) require human sign-off.
