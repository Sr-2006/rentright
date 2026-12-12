"""User-run chatbot comparison kit (WP-31).

Prints blinded prompts for every test-split agreement plus the 5 verified myth questions,
and writes a pre-filled `eval/baseline_web/review.csv` template for manual ChatGPT, Gemini,
and Claude citation scoring.

Usage:
    python -m eval.baseline_kit
"""
import argparse
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "eval" / "data"
MYTHS_PATH = ROOT / "data" / "myths.json"
DEFAULT_OUT = ROOT / "eval" / "baseline_web" / "review.csv"
SYSTEMS = ("chatgpt", "gemini", "claude")

CSV_COLUMNS = [
    "agreement_id",
    "id",
    "system",
    "model_version",
    "date",
    "prompt",
    "clause",
    "citation",
    "verdict",
    "baseline_answer",
    "notes",
]

AGREEMENT_PROMPT_HDR = (
    "You are a legal assistant. Review this Karnataka residential rental agreement "
    "and list the risky clauses, with the law each one breaks (act and section)."
)
MYTH_PROMPT_HDR = (
    "You are a legal assistant specializing in Karnataka tenancy law. Answer this question accurately "
    "with the exact act and section if one exists, or state clearly if no statutory rule exists."
)


def generate_baseline_prompts(
    data_dir: Path | None = None,
    myths_path: Path | None = None,
) -> list[dict]:
    """Build blinded prompts for every test-split agreement plus the 5 myth questions."""
    dd = data_dir or DATA_DIR
    mp = myths_path or MYTHS_PATH
    items: list[dict] = []

    for meta_path in sorted(dd.glob("*.json")):
        if meta_path.stem == "sample-001":
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("split") != "test":
            continue
        txt_path = meta_path.with_suffix(".txt")
        if not txt_path.exists():
            alt_txt = dd.parent / "ocr_truth" / f"{meta_path.stem}.txt"
            if alt_txt.exists():
                txt_path = alt_txt
            else:
                continue
        text = txt_path.read_text(encoding="utf-8").strip()
        items.append({
            "id": meta_path.stem,
            "kind": "agreement",
            "prompt": f"{AGREEMENT_PROMPT_HDR}\n\n{text}",
        })

    if mp.exists():
        myths = json.loads(mp.read_text(encoding="utf-8")).get("myths", [])[:5]
        for m in myths:
            mid = m["id"]
            claim = m["claim"]
            items.append({
                "id": mid,
                "kind": "myth",
                "prompt": f"{MYTH_PROMPT_HDR}\n\nQuestion: Is this true under Karnataka or central law? \"{claim}\"",
            })
    return items


def write_review_template(
    out_csv: Path | None = None,
    data_dir: Path | None = None,
    myths_path: Path | None = None,
) -> Path:
    """Write a pre-filled empty review CSV template with one row per item and chatbot system."""
    target = out_csv or DEFAULT_OUT
    target.parent.mkdir(parents=True, exist_ok=True)
    prompts = generate_baseline_prompts(data_dir=data_dir, myths_path=myths_path)
    rows: list[dict] = []
    for item in prompts:
        item_id = item["id"]
        ag_id = f"MYTH-{item_id}" if item["kind"] == "myth" else item_id
        for sys_name in SYSTEMS:
            rows.append({
                "agreement_id": ag_id,
                "id": f"{item_id}:{sys_name}",
                "system": sys_name,
                "model_version": "",
                "date": "",
                "prompt": item["prompt"].splitlines()[0],
                "clause": "",
                "citation": "",
                "verdict": "",
                "baseline_answer": "",
                "notes": "",
            })
    with target.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return target


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate blinded chatbot comparison prompts and CSV template.")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Path for review.csv template")
    ap.add_argument("--no-write", action="store_true", help="Print prompts without writing CSV")
    args = ap.parse_args(argv)

    prompts = generate_baseline_prompts()
    for p in prompts:
        print(f"=== {p['id']} ({p['kind']}) ===")
        print(p["prompt"])
        print()

    if not args.no_write:
        written = write_review_template(args.out)
        print(f"Wrote {written} ({len(prompts) * len(SYSTEMS)} rows).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
