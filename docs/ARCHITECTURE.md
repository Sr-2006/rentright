# RentRight Architecture Overview

RentRight is a local-first residential rental agreement reviewer for tenants in Bengaluru and across Karnataka. It combines deterministic statutory/math checks with narrow, quote-verified local LLM calls so no ungrounded statute or legal claim can reach the user.

## Processing Pipeline

```text
  [Photos / PDF / DOCX / Paste]
               │
               ▼
     ingest/document.py            <-- Tesseract OCR (OSD rotation, 6->4->3 PSM fallback,
   (temp dir deleted on finish)        per-page script detection); uploads shredded immediately
               │
               ▼
     pipeline/doctype.py           <-- Non-rental document guard + missing-page warning
               │
               ▼
     pipeline/masking.py           <-- Masks names, Aadhaar, PAN, phones, emails, UPI, IFSC,
   (offset map kept in memory)         bank accounts, street addresses -> [TENANT], [PHONE], ...
               │
       ┌───────┴────────────────────────────────────────────┐
       │ Deterministic (zero LLM)                           │ Optional Local LLM (Ollama)
       ▼                                                    ▼
  pipeline/gate.py         <-- Rent Act applicability   pipeline/splitter.py -> categorise.py
  pipeline/rules.py        <-- Deposit, reg., notice,   pipeline/extract.py (or offline_facts.py)
  pipeline/wording.py          brokerage, late fee,     pipeline/judge.py (by_category only)
  pipeline/gaps.py             repairs, holdover            │
  pipeline/money.py        <-- Cost breakdown               ▼
  pipeline/dates.py        <-- Move-out / renewal ICS   pipeline/validator.py (DROP on unknown ID,
       │                                                    gate violation, or non-verbatim quote)
       └────────────────────────┬───────────────────────────┘
                                ▼
       pipeline/negotiation.py + pipeline/myths.py + pipeline/report.py (SafetyReceipt)
                                │
                                ▼
       i18n/translate.py (IndicTrans2 local; protected tokens QZ0ZQ; 6-language UI in web/i18n/)
                                │
                                ▼
       api/main.py (Starlette + Uvicorn + security headers + runtime JobStore + memory previews)
                                │
                                ▼
       web/ (Plain HTML/CSS/JS PWA offline shell, /print A4 export, /calendar.ics, /help, /evidence)
```

## Security & Trust Boundaries

1. **Law Set Integrity**: `data/legal_reference_set.json` (44 provisions, 11 `review_required`), `data/reference_patterns.json` (`REF-*`), and `data/vague_terms.json` are read-only at runtime. Every flag must pass `pipeline/validator.py` with an existing ID and verbatim clause quote.
2. **PII Boundary**: `pipeline/masking.py` runs before any model or translation call. `pipeline/llm/base.py` and `i18n/translate.py` enforce `find_personal_data()` refusal checks before sending text to non-local or Ollama backends. Raw text and PII are never written to logs or caches.
3. **Ephemeral Storage**: Uploaded files are deleted immediately after extraction; reports and page preview bitmaps stay in memory (`MAX_PREVIEW_MB=500`, `RETENTION_HOURS=24`) and are cleared immediately by `DELETE /api/reports/{id}`. `LLM_CACHE=off` by default.
