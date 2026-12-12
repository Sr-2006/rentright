# Evaluation

## Dataset format

One pair of files per agreement in `eval/data/`:

- `<id>.txt` (or `<id>.pdf` / `<id>.jpg`): the agreement, with personal details removed before you save it.
- `<id>.json`: your labels, in the same shape as `sample-001.json`:
  - `split`: `"train"` or `"test"`. Freeze the test split before tuning anything; never change it afterwards.
  - `gate_input`: the tenant's answers (`area`, `monthly_rent`, `completion_year`, `use`).
  - `expected_flags`: one item per issue a careful reviewer would raise: clause number, label, acceptable entry ids.
  - `categories` (optional): clause number to category, for the categorisation comparison.

`sample-001` is synthetic and only shows the format; leave it out of reported results (`"synthetic": true` does this).

## Commands

```
python -m eval.run_eval                 # tool on the test split -> eval/results/summary.md
python -m eval.baseline                 # same local model, plain prompt -> eval/results/baseline_local/
python -m eval.classify_baseline        # TF-IDF + logistic regression vs the LLM on categories
python -m eval.ocr_cer                  # character error rate on eval/ocr_truth/*.jpg|png + .txt
python -m eval.aggregate                # societal report across every collected agreement
```

## Chatbot baselines (by hand)

For each test agreement, paste the text into ChatGPT and Gemini with this prompt and save the reply as
`eval/baseline_web/<id>.<chatgpt|gemini>.txt`:

> You are a legal assistant. Review this Karnataka residential rental agreement and list the risky clauses, with the law each one breaks (act and section).

Then fill `eval/baseline_web/review.csv` (one row per issue or citation they gave):
`agreement_id, system, clause, citation, verdict` where verdict is one of
`correct`, `incorrect` (false), `misgrounded` (real law, does not support the claim), `wrong_law` (Act does not apply),
`invented` (no such provision). `python -m eval.run_eval` folds these into the summary table.
