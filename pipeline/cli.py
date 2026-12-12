"""Command line: python -m pipeline.cli analyze FILE --area bengaluru --rent 25000 --year 2019"""
import argparse
import json
import logging
import sys
from pathlib import Path

from i18n.languages import CODES as LANG_CODES


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rentright")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze", help="analyse an agreement (.txt, .pdf or image)")
    a.add_argument("file", type=Path)
    a.add_argument("--area", default="bengaluru",
                   choices=["bengaluru", "other_corporation", "city_municipal_council", "other"])
    a.add_argument("--rent", type=float)
    a.add_argument("--year", type=int, help="year the building was completed")
    a.add_argument("--use", default="residential", choices=["residential", "commercial", "other_non_residential"])
    a.add_argument("--lang", default="en", choices=LANG_CODES)
    a.add_argument("--provider", help="override LLM_PROVIDER (ollama, gemini, fake)")
    a.add_argument("--json", action="store_true", help="print the full report as JSON")
    a.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(name)s: %(message)s")

    from .llm import LLMUnavailable, get_client
    from .run import Answers, analyse

    try:
        llm = get_client(args.provider)
    except LLMUnavailable as e:
        print(f"Model not available: {e}", file=sys.stderr)
        return 2
    if args.file.suffix.lower() == ".txt":
        text = args.file.read_text(encoding="utf-8")
    else:
        from ingest import read_document
        doc = read_document([args.file])
        for w in doc.warnings:
            print(f"warning: {w}", file=sys.stderr)
        text = doc.text
    translator = None
    try:
        from i18n.translate import get_translator
        translator = get_translator()
    except Exception as e:  # translation is optional for English output
        if args.lang != "en":
            print(f"Translator not available: {e}", file=sys.stderr)
    try:
        report = analyse(text, Answers(area=args.area, monthly_rent=args.rent, completion_year=args.year,
                                       use=args.use), llm, translator, args.lang,
                         on_stage=lambda s: print(f"… {s}", file=sys.stderr))
    except LLMUnavailable as e:
        print(f"Model not available: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(render_text(report))
    return 0


def render_text(r) -> str:
    out = [r.gate.text, f"{r.summary.attention} need attention, {r.summary.noting} worth noting, "
           f"{r.summary.standard} look standard, {r.summary.notes} vague-wording notes.", ""]
    for c in r.clauses:
        for f in c.flags:
            cites = "; ".join(x.title + (" [verify]" if x.verify else "") for x in f.citations)
            out += [f"Clause {c.number or c.index} - {f.label_text} ({f.source})",
                    f"  {f.explanation.what_it_says}", f"  Why: {f.explanation.why_it_matters}",
                    f"  Ask: {f.explanation.ask}", f"  Cites: {cites}"]
            if f.evidence:
                out.append(f'  Words: "{f.evidence}"')
            out.append("")
        for n in c.notes:
            out.append(f'Clause {c.number or c.index} - vague wording "{n.phrase}": {n.why}')
    for p in r.problems:
        out.append(f"Note: {p}")
    out += ["", r.notifications_note, r.disclaimer,
            f"({r.model.get('provider')} {r.model.get('model')}, {r.model.get('calls')} model calls, {r.seconds}s)"]
    return "\n".join(out)


if __name__ == "__main__":
    sys.exit(main())
