"""Baseline (a): the same local model with a plain prompt and no RentRight pipeline.

Writes each answer to eval/results/baseline_local/<id>.json and a review sheet
(eval/results/baseline_local/review.csv) to mark every citation by hand.
"""
import argparse
import csv
import json

from pydantic import BaseModel

from pipeline.llm import get_client
from pipeline.masking import mask

from .common import RESULTS, agreements, read_text

PROMPT = ("You are a legal assistant. Review this Karnataka residential rental agreement and list the risky clauses, "
          "with the law each one breaks (act and section).")


class Issue(BaseModel):
    clause: str
    issue: str
    law_cited: str


class Out(BaseModel):
    issues: list[Issue]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--include-synthetic", action="store_true")
    ap.add_argument("--provider")
    args = ap.parse_args(argv)
    llm = get_client(args.provider)
    folder = RESULTS / "baseline_local"
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for aid, doc, _ in agreements("test", args.include_synthetic):
        text = mask(read_text(doc)).text
        out = llm.generate_json("baseline_plain", "1", PROMPT, text, Out)
        (folder / f"{aid}.json").write_text(out.model_dump_json(indent=2), encoding="utf-8")
        rows += [{"agreement_id": aid, "system": f"{llm.provider}:{llm.model} plain", "clause": i.clause,
                  "citation": i.law_cited, "verdict": ""} for i in out.issues]
    with open(folder / "review.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, ["agreement_id", "system", "clause", "citation", "verdict"])
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote {len(rows)} baseline issues. Fill the 'verdict' column, then copy the rows into "
          f"eval/baseline_web/review.csv to include them in the summary.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
