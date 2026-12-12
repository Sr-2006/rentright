# RentRight Privacy Policy & Data Handling

RentRight is designed so your rental agreement stays on your device.

## What happens to your files and text
1. **Uploaded photos, PDFs, Word documents, and text files** are saved only to a temporary folder under the system temp directory (`rentright-uploads`) while pages are being read. Immediately after reading finishes (or if reading fails), the upload folder is deleted.
2. **Page preview images** (used to highlight clauses in the browser) are kept **in memory only** and never written to disk. Total in-memory preview storage across all reports is capped at **500 MB** (`MAX_PREVIEW_MB=500`).
3. **Personal data masking before any model call**: Before any text is sent to a model (even a local Ollama model), `pipeline/masking.py` replaces names, phone/landline numbers, Aadhaar, PAN, email addresses, UPI IDs, IFSC codes, bank account numbers, passport/driving licence/voter IDs, GSTINs, vehicle numbers, PIN codes, and street addresses with tags such as `[LANDLORD]`, `[TENANT]`, `[PHONE]`, and `[AADHAAR]`. A second, stricter guard in `pipeline/llm/base.py` refuses the call if any personal pattern survives.
4. **LLM response cache**: `LLM_CACHE=off` by default. No model prompts or agreement quotes are written to disk unless you explicitly enable `LLM_CACHE=on` in `.env` for development or evaluation. When enabled, cache entries live in `.cache/llm/` with a `manifest.json` tagged by `job_id` and expire after `CACHE_TTL_HOURS=24` hours.
5. **Local-first enforcement**: `RENTRIGHT_STRICT_LOCAL=1` is the default. The server refuses to start with `LLM_PROVIDER=gemini` or `TRANSLATOR=gemini` unless you explicitly set `RENTRIGHT_STRICT_LOCAL=0` in `.env`. When a cloud provider is enabled and used, the report displays a prominent notice: *"text left this laptop (masked)"*.
6. **Logs**: Raw agreement text, clause bodies, request bodies, and personal data are never written to logs or error messages.

## Retention and how to wipe everything
- **In-memory reports, translations, page previews, and highlight boxes** expire automatically after **`RETENTION_HOURS=24`** hours.
- **Startup orphan sweep**: On startup, the server removes any orphaned upload directories older than 1 hour and, if `.cache/llm/` exists, removes cache entries older than `CACHE_TTL_HOURS=24` hours.
- **Immediate delete**: Clicking **Delete my report now** (`DELETE /api/reports/{id}`) immediately removes the in-memory report, its translations, page previews, highlight boxes, any remaining upload folder, and any `.cache/llm/` entries tagged with that job.
- **Browser storage**: Your chosen pages and form inputs stay on your phone/browser only until the check finishes, you click Delete, or 24 hours pass.
