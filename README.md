# RentRight

Checks a Karnataka residential rental agreement before a tenant signs it. It reads photos or a PDF, decides whether the Karnataka Rent Act applies, flags risky clauses against a verified set of legal provisions, and explains each one in English or Kannada, Hindi, Telugu, Tamil and Malayalam. It runs entirely on a laptop with a local model; phones on the same Wi-Fi open it in the browser.

Information, not legal advice.

## Quick start (your laptop)

1. Install **Python 3.11+**, **Tesseract OCR** with the language packs you need (`kan`, `hin`, `tel`, `tam`, `mal`), and **Ollama** (https://ollama.com).
2. Pull a local model: `ollama pull <model>` (about 4B parameters for 8 GB RAM, 7–9B for 16 GB).
3. `cp .env.example .env` and set `OLLAMA_MODEL` to that model's name.
4. Start: `./run.sh` (macOS/Linux) or `.\run.ps1` (Windows). It installs packages, checks Ollama, OCR and translation, warms the model, and prints a link for phones.
5. For translation: `pip install -r requirements-translation.txt` (IndicTrans2, about 2 GB on first use; one model pair serves all five languages).

**Try it without a model:** `LLM_PROVIDER=fake TRANSLATOR=fake python -m api.main`. The fake model uses simple keyword rules, so it is only for trying the screens, not real analysis.

**Command line:** `python -m pipeline.cli analyze agreement.pdf --area bengaluru --year 2019` (add `--lang kn`, `--json`).

## How it works

```
photos / PDF ─► OCR (Tesseract eng+kan, OpenCV clean-up, quality check)
            ─► mask Aadhaar, PAN, phone, names
            ─► split into clauses ─► (clauses in an Indian script → English, IndicTrans2)
            ─► local LLM: categories, key terms
            ─► applicability gate: does the Karnataka Rent Act apply?      (rules, no LLM)
            ─► rule checks: deposit, registration, notice, late fee, ...   (rules, no LLM)
            ─► LLM judgment: only from retrieved provisions, must quote the clause word for word
            ─► validator: drops any citation or label the law set cannot support
            ─► vague-wording notes, explanations ─► report (English or one of five languages)
```

## Layout

```
data/legal_reference_set.json   44 verified provisions (the only law the tool may cite)
data/reference_patterns.json    5 one-sided clause patterns with no matching law
data/vague_terms.json           phrases flagged as vague wording
data/law_text/                  official section text you add, shown when a citation is tapped
pipeline/                       masking, splitter, categorise, extract, gate, rules, judge, validator,
                                wording, explain, report, run, ask, cli, warmup, demo (fake model)
pipeline/llm/                   Ollama (default), Gemini (optional), fake; cache; retries; masking guard
pipeline/prompts/               versioned prompts
ingest/                         PDF text layer or OCR, word boxes, page quality
i18n/                           language registry, translation with protected tokens, legal glossary
api/                            Starlette server: jobs, reports, share sheet, ask, law text, health
web/                            phone web app (plain HTML/CSS/JS, no build step), six languages
eval/                           scoring, chatbot baselines, OCR error rate, societal report
tests/                          unit, pipeline, OCR, API and translation tests
docs/IMPLEMENTATION_PLAN.md     build plan
AGENTS.md                       rules for coding agents
```

## Tests

```
python -m unittest        # or: pytest
```

The OCR tests need Tesseract; the browser was checked separately with Playwright.

## Privacy

- **Local by default**: `RENTRIGHT_STRICT_LOCAL=1` refuses cloud providers (`gemini`) unless you explicitly set `RENTRIGHT_STRICT_LOCAL=0`.
- **Cache off by default**: `LLM_CACHE=off` by default; no model output or quotes are written to `.cache/llm/` unless you turn `LLM_CACHE=on` for development/evaluation (entries expire after `CACHE_TTL_HOURS=24`).
- **Uploads deleted immediately**: Temporary upload folders are deleted right after pages are read; orphaned folders older than 1 hour are swept on startup.
- **Previews in memory only**: Page previews stay in RAM only (capped at 500 MB) and expire after `RETENTION_HOURS=24` hours or immediately when you click Delete (`DELETE /api/reports/{id}`).
- **Masked before any model call**: Personal details are masked before any model (even local Ollama) sees the text. See [docs/PRIVACY.md](docs/PRIVACY.md).

## Before the demo

- Run `python -m pipeline.warmup` to load the model.
- For offline demo caching only, you may opt in with `LLM_CACHE=on` in `.env` and clear `.cache/llm/` afterwards.
- Have `data/law_text/` filled for the sections you will show.

## Build status

- [x] Applicability gate, rule checks, citation validator
- [x] Reference patterns and vague-wording detector
- [x] Local LLM layer (Ollama), optional Gemini, fake model, cache
- [x] Text pipeline with evidence quotes, key facts, clause navigator data
- [x] OCR for photos and PDFs, page quality check, clause highlighting on the page
- [x] Languages: interface, report translation and source-document translation for Kannada, Hindi, Telugu, Tamil and Malayalam
- [x] API server and phone web app
- [x] Ask your agreement (grounded answers, false-premise correction)
- [x] Evaluation scripts and societal report
- [ ] Run with your local model on real agreements and record results
- [ ] **Native-speaker review of the glossary and interface text in each of the five languages** (`i18n/glossary.json` and `web/i18n/*.json` are all marked unreviewed)
- [ ] Law-student review of the law set; fill `data/law_text/`
