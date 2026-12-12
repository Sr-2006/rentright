# RentRight — rules for coding agents

RentRight reads a Karnataka residential rental agreement, flags risky or non-standard clauses against a verified set of legal provisions, and explains each flag in English, Kannada, Hindi, Telugu, Tamil or Malayalam. It informs tenants; it is not legal advice.

The build plan is `docs/IMPLEMENTATION_PLAN.md`. Work on one phase at a time, in order, and only on the phase you are asked to do.

## Invariants (never break these)

1. **The law set is read-only.** Do not edit `data/legal_reference_set.json` unless the user explicitly asks. Never add, rename or reword entries.
2. **Only cite verified sources.** Every legal flag cites entry ids from the law set and passes `pipeline/validator.py`. One-sided clauses that no law entry covers cite a pattern from `data/reference_patterns.json` (ids start with `REF-`), use only the label `ONE_SIDED_VS_REFERENCE`, and never call the clause illegal. A flag that fails validation is dropped and logged, never shown.
3. **Deterministic first.** The applicability gate (`pipeline/gate.py`) and numeric rule checks (`pipeline/rules.py`) never call an LLM. The LLM only splits clauses, assigns categories, extracts terms, judges wording-based clauses, and writes explanations.
4. **The LLM judges only from retrieved entries.** For a clause, retrieve entries with `LawSet.by_category(category)` and give the model only those. Retrieve reference patterns the same way with `ReferenceSet.by_category()`. Its output must name an id from those lists, or `NO_ISSUE_FOUND`, and must quote the exact words of the clause it relies on; drop the flag if the quote is not found verbatim in the clause.
5. **Local-first.** The default configuration makes no cloud calls: the LLM runs in Ollama, translation in IndicTrans2, OCR in Tesseract. Cloud providers (Gemini) are optional and off unless `.env` turns them on.
6. **Mask before any model call.** Aadhaar, PAN and phone numbers, email addresses and person names are replaced with tags (`[TENANT]`, `[LANDLORD]`, `[AADHAAR]`, …) before any model sees the text, even a local one, so logs, caches and any optional cloud provider never hold personal data. The LLM client refuses unmasked input.
7. **Structured output only.** Every LLM call returns JSON validated by a Pydantic model. On invalid output: retry once, then mark the clause `needs_manual_review`. Never guess.
8. **No network in tests.** Tests use `FakeLLM` and recorded fixtures. Real calls are cached on disk by a hash of (provider, model, prompt version, input).
9. **Wording.** Only `CONFLICTS_WITH_BINDING_LAW` may use "illegal" or "unlawful". Benchmarks are "above/below the model-law benchmark". Every report shows the disclaimer and the "government notifications were not checked" note.
10. **Wording notes are not legal flags.** Vague-wording notes come from `data/vague_terms.json` via `pipeline/wording.py`, are shown separately, and make no claim about the law.
11. **Never write law text.** Section text shown to users comes only from files the user places in `data/law_text/`, copied verbatim from the official source. If a file is missing, show the citation and link only.
12. **Languages are English plus the five in `i18n/languages.py`** (Kannada, Hindi, Telugu, Tamil, Malayalam). Nothing outside that file names a single language: add a language there, not with an `if lang == ...`. Act names, section numbers, entry ids, amounts and dates are never translated. Translated legal wording stays marked unreviewed until a native speaker checks it.
13. **Uploads are deleted** after the report is generated. Never log raw agreement text or personal data.
14. **Secrets** live in `.env` (see `.env.example`) and are never committed.

## Code conventions

- Python 3.11+, type hints everywhere, Pydantic v2 for data crossing a boundary, `ruff` clean.
- Keep the existing tests green: `python -m pytest` (or `python -m unittest`). Add tests for every new module.
- Prompts live in `pipeline/prompts/*.md` with a version line at the top; bump it when the prompt changes.
- Server: Starlette (`api/main.py`), served with Uvicorn.
- Frontend: plain HTML, CSS and JavaScript in `web/`, no build step and no external requests (works offline). All interface text lives in `web/i18n/en.json` and `kn.json`; every key must exist in both.
- Small commits, one per finished step, with a clear message.

## When you finish a phase

Stop. Report: what you built, files changed, test results, anything you could not do, and decisions the user must make. Do not start the next phase.
