"""Check the setup and warm the local model before a demo: python -m pipeline.warmup"""
import sys
import time

from pydantic import BaseModel

from i18n.languages import TRANSLATED
from i18n.languages import get as get_language


class Ping(BaseModel):
    ok: bool


def main() -> int:
    from ingest.document import OCR_PACKS, missing_ocr_packs, ocr_languages, tesseract_available
    from pipeline.llm import LLMUnavailable, get_client
    status = 0
    print("OCR:", ("Tesseract " + ocr_languages()) if tesseract_available() else "Tesseract NOT installed")
    if tesseract_available():
        missing = missing_ocr_packs()
        if missing:
            print("  OCR packs missing:", ", ".join(f"{p} ({OCR_PACKS[p]})" for p in missing),
                  "- photos in those scripts will not be read.")
    try:
        llm = get_client()
        if llm.provider == "ollama":
            models = llm.ping()
            print("Ollama models:", ", ".join(models) or "none")
        t0 = time.monotonic()
        llm.cache = None
        llm.generate_json("warmup", "1", "Answer in JSON.", 'Reply with {"ok": true}.', Ping)
        print(f"LLM: {llm.provider} {llm.model} answered in {time.monotonic() - t0:.1f}s (now warm)")
    except LLMUnavailable as e:
        print("LLM NOT available:", e)
        status = 1
    try:
        from i18n.translate import get_translator
        t = get_translator()
        t0 = time.monotonic()
        print("Translator:", t.name)
        for code in TRANSLATED:
            print(f"  {get_language(code).english_name}:", t.translate("Ask the landlord before signing.", code))
        print(f"  ({time.monotonic() - t0:.1f}s for {len(TRANSLATED)} languages)")
    except Exception as e:
        print("Translation NOT available:", e)
    return status


if __name__ == "__main__":
    sys.exit(main())
