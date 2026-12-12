# RentRight Evaluation Protocol

## Purpose

This protocol governs how RentRight measures citation safety, deterministic rule/math accuracy, masking recall, OCR robustness, and model performance without leaking personal data or overclaiming beyond what synthetic benchmarks show.

## What the synthetic gold set can and cannot show

The 41 synthetic items under `eval/data/` (generated deterministically by `python tools/make_gold.py`, seed `20260417`, `synthetic: true`) test:
1. Whether deterministic components (gate, rules, gaps, money view, calendar dates, masking) compute exact outputs with zero model hallucination.
2. Whether `pipeline/validator.py` blocks unsupported or fabricated provisions, quote mismatches, and non-applicable state rules across English, Kannada, Hindi, adversarial, non-rental, and degraded OCR inputs.
3. Whether negative controls yield zero false flags and zero false gaps.

**Limitation**: Seeded issues are authored alongside the generator. High recall on synthetic agreements proves the pipeline detects patterns it was shown; it does **not** prove recall on every clause phrasing in the wild. Never present synthetic recall numbers as real-world tenant recall.

## Split discipline

- `60%` of the gold set is frozen in the `test` split (`25` items); `40%` is in `dev` (`16` items).
- Never tune prompts, regular expressions, or thresholds on the `test` split. Iterate only on `dev`, then run `python -m eval.run_eval --mode fake` (and `cassette` or `live` with Ollama) to report final metrics.

## Recording real-model cassettes

To record real local Ollama model outputs for offline CI replay:

```powershell
python tools/record_cassette.py --provider ollama
```

This writes anonymized prompt-and-response cassettes under `tests/cassettes/` keyed by `(prompt_id, prompt_version, input_sha256)`. Raw PII is masked before any model call or cassette write. Replay offline in CI with:

```powershell
python -m eval.run_eval --mode cassette
```

## Chatbot Comparison Discipline (WP-31)

- External web chatbots (ChatGPT, Gemini, Claude) are tested manually via `python -m eval.baseline_kit`, which writes `eval/baseline_web/review.csv`.
- **Honesty requirement**: Any metric or comparison figure reported for external chatbots **must come strictly from rows actually filled in by a human reviewer**, with the **exact `date`** (`YYYY-MM-DD`) and **`model_version`** recorded in `review.csv`. Unfilled template rows count as zero and must never be estimated or auto-filled.

## Adding real tenant agreements (kept out of git)

To validate on 5–10 real Karnataka agreements:
1. Obtain written consent from the agreement holder/owner before scanning or copying.
2. Physically redact or scrub all names, phone numbers, Aadhaar/PAN IDs, emails, and street numbers before saving outside the repository (`../local_real_eval/`, ignored by git).
3. Have a qualified legal reviewer label `expected_gate`, `expected_flags`, and `expected_gaps` independently.
4. Run `python -m eval.run_eval --mode live` pointing at the local redactions and never commit real agreements into the repository.
