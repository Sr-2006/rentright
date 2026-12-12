# RentRight — implementation plan

**Status (Dec 2026):** security hardening, async runtime, degraded mode, OCR/doctype checks, 44-provision law set (`11 review_required`), 6-language UI (`226` strings), printable A4 report, accessibility/PWA shell, Help screen, Negotiation kit, Myth check, deterministic gold evaluation harness (`41` items), chatbot baseline kit, and startup `doctor.py` diagnostics are built and tested offline. Live Ollama/IndicTrans2/Indic-OCR quality and human lawyer/native-speaker reviews remain unverified on real agreements until executed with live models and reviewers.

Read `AGENTS.md` first. Each phase ends with acceptance checks; a phase is done only when they pass.

## Already built (Phase 0)

| File | What it does |
| --- | --- |
| `data/legal_reference_set.json` | 44 verified provisions, label scheme, label rules |
| `pipeline/lawset.py` | Load the law set; `by_category()` retrieval |
| `pipeline/models.py` | `GateInput`, `GateResult`, `Terms`, `Flag` |
| `pipeline/gate.py` | Karnataka Rent Act applicability: applies / likely not / does not / uncertain |
| `pipeline/rules.py` | Deterministic checks: deposit, registration, notice asymmetry, late fee, brokerage, repair split, holdover |
| `pipeline/validator.py` | Rejects flags the law set cannot support |
| `data/reference_patterns.json` | 5 one-sided clause patterns with no matching law (from CLAUDETTE's categories) |
| `data/vague_terms.json` | Phrases that leave amounts, standards or the decision-maker unclear |
| `pipeline/wording.py` | Deterministic vague-wording detector → `WordingNote` |
| `tests/test_core.py`, `test_fixture.py`, `test_extensions.py` | 32 passing tests |
| `tests/fixtures/sample_agreement.txt` | Synthetic 17-clause agreement with planted issues |
| `tests/fixtures/sample_expected.json` | What the pipeline should flag on it |

## Target structure

```
pipeline/
  llm/            base.py (LLMClient protocol), gemini.py, ollama.py, fake.py, cache.py
  prompts/        split.md, categorise.md, extract_terms.md, judge.md, explain.md, translate.md
  masking.py      personal-data masking
  splitter.py     clause splitting (rules first, LLM fallback)
  categorise.py   8-category classifier (LLM) + embeddings baseline (Phase 7)
  extract.py      key terms -> models.Terms
  judge.py        retrieval + constrained LLM judgment
  explain.py      plain-English explanation per flag
  report.py       assemble the report JSON
  run.py          analyse(text, gate_input) -> Report
  cli.py          python -m pipeline.cli analyze FILE --area --rent --year
ingest/           document.py (PDF text layer, OCR, word boxes, quality), preprocess.py
i18n/             languages.py, translate.py, glossary.json
api/              main.py (Starlette + Uvicorn), jobs.py, html_builder.py
web/              plain HTML/CSS/JS app
eval/             dataset format, metrics.py, baseline.py, results/
```

---

## Phase 1 — LLM layer

**Goal:** one interface, local by default, switchable by `.env`.

- `LLMClient.generate_json(prompt_id, prompt_version, system, user, schema: type[BaseModel]) -> BaseModel`.
- `OllamaClient` (default) using Ollama's HTTP API (`/api/chat`) with `format` set to the Pydantic model's JSON schema, `temperature: 0`, and `num_ctx` from `OLLAMA_NUM_CTX`. Model from `OLLAMA_MODEL`. Clear error if Ollama is not running or the model is not pulled.
- `FakeLLM` that returns canned responses keyed by `prompt_id` for tests.
- `GeminiClient` (optional, only if `LLM_PROVIDER=gemini`): `google-genai` SDK with structured output. Import it lazily so the package is not required.
- Small local models are less reliable than cloud ones, so keep every prompt short and single-purpose: one clause per judgment call, at most 8 clauses per categorisation batch, and the JSON schema repeated in the prompt text.
- `cache.py`: disk cache (`.cache/llm/`) keyed by SHA-256 of (provider, model, prompt_id, prompt_version, user text). `LLM_CACHE=off` disables.
- Guard: `generate_json` raises `UnmaskedInputError` if the user text matches the Aadhaar, PAN or phone regexes from `masking.py`.
- Retry once on invalid JSON or schema failure; then raise `NeedsManualReview`.
- Timeout per call from `LLM_TIMEOUT_S` (default 120 s, since CPU inference is slow); log the time each call takes.

**Acceptance:** unit tests for cache hit/miss, schema retry, unmasked-input refusal, provider switch via env. No network in tests.

## Phase 2 — Text pipeline (paste text in, report out)

**Goal:** `python -m pipeline.cli analyze tests/fixtures/sample_agreement.txt --area bengaluru --rent 25000 --year 2019` prints a valid report.

1. **Masking** (`masking.py`): regex for Aadhaar (`[2-9]\d{3}\s?\d{4}\s?\d{4}`), PAN (`[A-Z]{5}\d{4}[A-Z]`), Indian mobile numbers, emails; names from the party lines ("between … hereinafter called the Lessor") replaced with `[LANDLORD]` / `[TENANT]`. Return masked text plus a reversible map kept in memory only.
2. **Splitting** (`splitter.py`): rules for numbered clauses (`1.`, `(a)`, `i)`), "That the …" paragraphs, and headings; LLM fallback (`split.md`) only for blocks over 1,200 characters with no split points. Each clause keeps its character span in the original text.
3. **Categorisation** (`categorise.py`, `categorise.md`): one of the 8 categories in the law set, or `other`. Batch up to 15 clauses per call.
4. **Term extraction** (`extract.py`, `extract_terms.md`): fill `models.Terms`, including the key facts used by the "agreement at a glance" card: start and end dates, lock-in, escalation, renewal (`automatic` / `by_mutual_consent` / `not_mentioned`) and the notice needed to stop or ask for renewal. Flag automatic renewal with no exit notice as `ONE_SIDED_VS_REFERENCE` citing `REF-UNILATERAL-CHANGE` only if the renewal also lets the landlord change terms; otherwise just show it on the card. Range checks: rent 500–5,00,000; deposit 0–60 months of rent; notice 0–365 days. Convert monthly late fees to an annual %. Map repair duties to `structural | wiring | plumbing_pipes | periodic_painting | minor`.
5. **Gate + rules:** call `gate.evaluate()` and `rules.run_all()` as they are.
6. **Judgment** (`judge.py`, `judge.md`): for each clause (including `other`) in `security_deposit`, `damage_wear_and_tear`, `maintenance_repairs`, `lock_in_termination`, `eviction_default`, `landlord_entry`, `rent_and_charges`, retrieve entries by category, drop KRA entries unless the gate says `applies`, add reference patterns from `ReferenceSet.by_category()`, and ask for `{label, entry_ids, reason, evidence}`, where `evidence` is the exact words of the clause the judgment rests on. Drop the flag if `evidence` is not found verbatim in the clause; keep its character span for highlighting. The prompt includes each entry's `rule`, `check_hint` and `authority_type`, and the label rules from `_meta`.
6b. **Wording notes:** run `wording.find_vague()` on every clause; keep the notes separate from flags.
7. **Validation:** every flag through `validator.validate()`. Deduplicate rule flags and LLM flags that cite the same entry for the same clause (keep the rule flag).
8. **Explanation** (`explain.py`, `explain.md`): for each surviving flag, plain English at about a grade-8 level: what the clause says, why it matters, one question to ask the landlord. The validator's wording check runs again on the explanation.
9. **Report** (`report.py`): Pydantic `Report` with gate result, summary counts by label, a `key_facts` block, a clause navigator (every clause with its category and "standard" or its flags, so the UI can list the whole agreement by topic), wording notes, per-clause cards (text, span, category, flags, explanation, citations with act, section, source URL and a `verify` tag when `review_required`), disclaimer, and notifications note.

**Acceptance:** with `FakeLLM` fixtures, the sample agreement produces every flag, key fact and wording note in `sample_expected.json`, no flag outside it, and an evidence span for every LLM flag. With the real local model, the CLI runs end to end; record the responses as new fixtures, and print how many expected flags the local model actually found and how long the run took.

## Phase 3 — Ingestion (photos and PDFs)

- `pdf.py`: use the PDF text layer when it exists (pdfplumber); otherwise rasterise pages at 300 dpi (pypdfium2).
- `preprocess.py`: OpenCV grayscale, deskew, adaptive threshold, light denoise; also crop dark borders from phone photos.
- `ocr.py`: Tesseract with `eng+kan`, `--psm 6`; keep word boxes from `image_to_data` for highlighting.
- `quality.py`: per-page score from mean OCR confidence and blur (variance of Laplacian). Below threshold, return "retake page N".
- Support up to 15 pages; JPG, PNG, HEIC (pillow-heif), PDF.
- Map each clause span back to word boxes, so the UI can highlight the clause on the page image.

**Acceptance:** character error rate ≤ 5% on the English pages of 10 real scans (ground truth typed by hand into `eval/ocr_truth/`); blurred test image triggers the retake message.

## Phase 4 — Languages: registry, translation, glossary

- `i18n/languages.py`: the language registry — code, native name, IndicTrans2 code, Unicode script range, script digits and date locale for English, Kannada, Hindi, Telugu, Tamil and Malayalam. Nothing else in the code names a single language, so a sixth language is one entry here plus one `web/i18n/*.json` file.
- `i18n/glossary.json`: about 50 legal terms in all five languages, one row per English term, plus the four flag labels and the share-sheet heading. Each language carries its own `reviewed: false` until a native speaker with legal knowledge checks it.
- `translate.py`: a `Translator` interface. Default: IndicTrans2 (AI4Bharat), the distilled English→Indic model, run locally on CPU with Hugging Face `transformers` and the `IndicTransToolkit` pre/post-processing. Load the model once at startup. Optional: Gemini behind `TRANSLATOR=gemini`. Do not use the local LLM for Kannada; small models write poor Kannada. Before translating, replace act names, section numbers, amounts and dates with placeholders; restore them after. After translating, check that every glossary term present in the English source appears in its Kannada form; if not, retry once.
- Back-translation spot check (`--check` flag in the CLI) for evaluation.
- **Kannada agreements:** detect Kannada pages after OCR and translate each clause to English with the IndicTrans2 Indic→English model before analysis, because the local LLM handles English far better. Keep the original Kannada text and its spans for display and highlighting; record that the analysis ran on a translation.
- UI strings: `web/src/i18n/en.json` and `kn.json`.
- Translation (`translate.py`): IndicTrans2 distilled 200M models, one pair for all five languages, run locally on CPU. Act names, section numbers, entry ids, amounts, percentages and dates are swapped for protected tokens before translation and restored after; a string whose tokens do not survive falls back to English rather than showing a wrong number. Source agreements in any of the five scripts are translated to English before analysis, with the original kept and shown.

**Acceptance:** placeholders survive translation in 100% of 50 test strings in every language; glossary terms are enforced; every interface string file has the same keys and placeholders as `en.json`; an agreement written in any of the five scripts is translated to English before analysis with the original kept.

## Phase 5 — API

- Starlette app (`api/main.py`):
  - `POST /analyze`: multipart files, or pasted text, plus `area`, `rent`, `completion_year`, `use`, `language`. Returns `job_id`.
  - `GET /jobs/{id}`: status and stage (`reading_pages`, `finding_clauses`, `checking_law`, `translating`, `done`, `failed`).
  - `GET /reports/{id}`: the report in the requested language.
  - `GET /reports/{id}/share`: the bilingual "Ask before signing" sheet as HTML ready to print.
- Jobs run in a background task; uploads go to a temp dir and are deleted when the job ends, including on failure. Reports expire after 24 hours.
- Limits: 15 pages, 20 MB per request, 5 jobs per IP per hour.

**Acceptance:** API tests with `FakeLLM` and a fixture image; temp files are gone after success and after a forced failure.

## Phase 6 — Web app

Screens follow the walkthrough in the spec:

1. Language choice (ಕನ್ನಡ / English), remembered in localStorage.
2. Add agreement: camera capture or file upload, page thumbnails, per-page quality warning, reorder and delete pages, or a "paste text" tab.
3. Three questions: monthly rent, roughly when the building was completed, and whether it is for living in. Area is chosen from Bengaluru / other city / town.
4. Progress screen with the four stages.
5. Summary card: counts by label, applicability verdict in plain words.
6. **Agreement at a glance** card at the top of the report: rent, deposit (and months of rent), start and end dates, lock-in, notice periods, escalation, renewal.
7. **Clause navigator:** the whole agreement listed by topic, each clause marked "standard", "note" or its flag colour; tap to jump.
8. Clause cards: original text with the evidence words highlighted, page image with highlight, vague-wording notes underlined with their reason, explanation, coloured label, citation (untranslated) with a "verify" tag where needed; tapping it opens the section's text from `data/law_text/` when available (offline), else the source link, question to ask.
9. Share: Web Share API for WhatsApp, plus a print stylesheet; bilingual sheet.
10. Footer disclaimer on every screen; "your files are deleted" note.

Mobile-first: works at 360 px wide, large tap targets, readable Kannada font (Noto Sans Kannada, Nirmala UI or the phone's own). Built as plain HTML/CSS/JS in `web/`.

**Acceptance:** five people complete the flow on their phones without help; Lighthouse accessibility ≥ 90.

## Phase 7 — Evaluation

- Dataset: `eval/data/*.jsonl`, one line per clause: `agreement_id, clause_text, category, expected_label, expected_entry_ids, split` (train/test). The test split is frozen.
- `metrics.py`: category macro-F1; flag precision and recall per label; citation validity (100% target); fabricated-provision count; OCR CER; end-to-end time.
- `baseline.py`: two baselines. (a) The same local model with a fair plain prompt, which shows what the pipeline adds over the bare model. (b) ChatGPT and Gemini in their normal web apps, run by hand on the same agreements and saved to `eval/baseline_web/`, which answers the reviewer's objection directly. The plain prompt for both: ("You are a legal assistant. Review this Karnataka rental agreement and list risky clauses with the law each one breaks."). Record citations; a reviewer marks each as valid, wrong law, or invented.
- Categorisation comparison: zero-shot LLM vs sentence embeddings + logistic regression on the train split.
- **Societal report** (`aggregate.py`): run RentRight over every collected agreement and report what tenants are signing: share with deposits above 2 months, median deposit in months, share with forfeiture, unequal notice, entry without notice, liability waivers, landlord-chosen arbitrators, and vague wording per agreement. Anonymous totals only; no agreement is identifiable.
- Output: `eval/results/summary.md` with the tool-vs-baseline table and the societal report, ready for slides.

**Acceptance:** one command regenerates every number in the results table.

## Phase 8 — Deploy and demo

Free hosting cannot run a local LLM, so the app runs on the laptop and phones reach it over the same Wi-Fi.

- One start script (`run.sh` / `run.ps1`) that checks Ollama is running and the model is pulled, loads IndicTrans2, builds the web app, and serves API + web on `0.0.0.0:8000`. It prints the laptop's LAN address and a QR code for phones to scan.
- Docker Compose (optional): one service for the app with Tesseract and the Kannada language pack, one for Ollama.
- Demo safety: warm the model before the demo (one dummy call) and keep cached responses for the demo agreements so the demo is fast and repeatable.
- Record a 3-minute demo with a Kannada walkthrough.

**Acceptance:** a phone on the same Wi-Fi completes the full flow; the whole thing runs with the internet disconnected.

---

## Phase 9 (stretch) — Ask your agreement

- Free-text or spoken questions about the tenant's own agreement ("Can the landlord keep my whole deposit?"), in Kannada or English, with follow-ups.
- Answers come only from the agreement's clauses and the retrieved law entries and reference patterns, with citations and evidence quotes, all passing the validator.
- If the question assumes something false (for example a "30-day refund rule"), say so and correct it. If the agreement does not answer it, say "I can't tell from this agreement."

**Acceptance:** 30 test questions, including 10 with false premises; zero invented citations; every false premise corrected.
