"""Lint the read-only law set, reference patterns, vague terms, and code references.

Run: python tools/lawset_lint.py
"""
import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline.categorise import CATEGORIES
from pipeline.lawset import compute_lawset_version, lawset_coverage

ALLOWED_AUTHORITY_TYPES = {
    "binding_central_mandatory",
    "binding_central_default_rule",
    "binding_state_if_act_applies",
    "benchmark_model_act",
    "research_finding",
}
ALLOWED_CATEGORIES = set(CATEGORIES) | {"applicability_gate"}


def _extract_code_references(root: Path) -> set[str]:
    refs: set[str] = set()

    # 1. explain.FIXED keys
    explain_path = root / "pipeline" / "explain.py"
    if explain_path.exists():
        tree = ast.parse(explain_path.read_text(encoding="utf-8"), filename=str(explain_path))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "FIXED" and isinstance(node.value, ast.Dict):
                        for k in node.value.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                refs.add(k.value)

    # 2. run.ENTRY_TERM keys
    run_path = root / "pipeline" / "run.py"
    if run_path.exists():
        tree = ast.parse(run_path.read_text(encoding="utf-8"), filename=str(run_path))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "ENTRY_TERM" and isinstance(node.value, ast.Dict):
                        for k in node.value.keys:
                            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                                refs.add(k.value)

    # 3. ask.FALSE_PREMISES entry_id items (tuple index 2)
    ask_path = root / "pipeline" / "ask.py"
    if ask_path.exists():
        tree = ast.parse(ask_path.read_text(encoding="utf-8"), filename=str(ask_path))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "FALSE_PREMISES" and isinstance(node.value, ast.List):
                        for item in node.value.elts:
                            if isinstance(item, ast.Tuple) and len(item.elts) >= 3:
                                val = item.elts[2]
                                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                                    refs.add(val.value)

    # 4. rules.py Flag(..., ["ENTRY-ID", ...])
    rules_path = root / "pipeline" / "rules.py"
    if rules_path.exists():
        tree = ast.parse(rules_path.read_text(encoding="utf-8"), filename=str(rules_path))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "Flag"
                and len(node.args) >= 2
                and isinstance(node.args[1], ast.List)
            ):
                for elt in node.args[1].elts:
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                        refs.add(elt.value)
    return refs


def lint_repo(root: Path = ROOT, data_dir: Path | None = None) -> tuple[list[str], dict]:
    d = Path(data_dir) if data_dir else (root / "data")
    errors: list[str] = []

    law_raw = json.loads((d / "legal_reference_set.json").read_text(encoding="utf-8"))
    ref_raw = json.loads((d / "reference_patterns.json").read_text(encoding="utf-8"))
    vague_raw = json.loads((d / "vague_terms.json").read_text(encoding="utf-8"))
    if not isinstance(vague_raw.get("phrases"), list):
        errors.append("vague_terms.json must contain a 'phrases' list.")

    seen_ids: set[str] = set()
    law_ids: set[str] = set()
    for e in law_raw.get("entries", []):
        eid = e.get("id", "")
        if not eid:
            errors.append("Law entry missing id.")
            continue
        if eid in seen_ids:
            errors.append(f"Duplicate id in legal_reference_set.json: {eid}")
        seen_ids.add(eid)
        law_ids.add(eid)
        if not e.get("source_url"):
            errors.append(f"{eid}: missing source_url.")
        if not e.get("verification_status"):
            errors.append(f"{eid}: missing verification_status.")
        auth = e.get("authority_type")
        if auth not in ALLOWED_AUTHORITY_TYPES:
            errors.append(f"{eid}: invalid authority_type {auth!r}.")
        for cat in e.get("clause_categories", []):
            if cat not in ALLOWED_CATEGORIES:
                errors.append(f"{eid}: invalid clause_category {cat!r}.")

    ref_ids: set[str] = set()
    for r in ref_raw.get("patterns", []):
        rid = r.get("id", "")
        if not rid:
            errors.append("Reference pattern missing id.")
            continue
        if rid in seen_ids:
            errors.append(f"Duplicate id across law/reference sets: {rid}")
        seen_ids.add(rid)
        ref_ids.add(rid)
        for cat in r.get("clause_categories", []):
            if cat not in ALLOWED_CATEGORIES:
                errors.append(f"{rid}: invalid clause_category {cat!r}.")

    all_ids = law_ids | ref_ids
    for code_ref in sorted(_extract_code_references(root)):
        if code_ref not in all_ids:
            errors.append(f"Unknown provision id referenced in code: {code_ref}")

    # Optional new data files (WP-21, WP-24, WP-25)
    gaps_path = d / "gaps.json"
    gap_ids: set[str] = set()
    if gaps_path.exists():
        gaps_raw = json.loads(gaps_path.read_text(encoding="utf-8"))
        for g in gaps_raw.get("gaps", []):
            gid = g.get("id", "")
            if gid:
                gap_ids.add(gid)
            for sa in g.get("see_also", []):
                if sa not in all_ids:
                    errors.append(f"gaps.json {gid}: unknown see_also id {sa}")

    myths_path = d / "myths.json"
    if myths_path.exists():
        myths_raw = json.loads(myths_path.read_text(encoding="utf-8"))
        for m in myths_raw.get("myths", []):
            mid = m.get("id", "")
            for eid in m.get("entry_ids", []):
                if eid not in all_ids:
                    errors.append(f"myths.json {mid}: unknown entry_id {eid}")

    neg_path = d / "negotiation_templates.json"
    if neg_path.exists():
        neg_raw = json.loads(neg_path.read_text(encoding="utf-8"))
        rule_ids = {"DEPOSIT", "REGISTRATION", "NOTICE", "LATE-FEE", "BROKERAGE", "REPAIR-SPLIT", "HOLDOVER", "STAMP-DUTY"}
        valid_tpl_keys = all_ids | gap_ids | rule_ids
        for tid in neg_raw.get("templates", {}):
            if tid not in valid_tpl_keys:
                errors.append(f"negotiation_templates.json: unknown template key {tid}")

    # law_text/*.md must match a known law entry
    text_dir = d / "law_text"
    if text_dir.exists():
        for md in sorted(text_dir.glob("*.md")):
            if md.name.upper() == "README.MD":
                continue
            if md.stem not in law_ids:
                errors.append(f"law_text/{md.name}: no matching entry id {md.stem!r}")

    coverage = lawset_coverage(d)
    coverage["version"] = compute_lawset_version(d)
    return errors, coverage


def main() -> int:
    parser = argparse.ArgumentParser(description="Lint RentRight law data and code references.")
    parser.add_argument("--write-review", action="store_true", help="Regenerate docs/LAWYER_REVIEW.md (WP-13).")
    args = parser.parse_args()

    errors, cov = lint_repo(ROOT)
    print(f"Lawset version: {cov['version']}")
    print(cov["sentence"])
    print(
        f"Coverage: total={cov['total']}, review_required={cov['review_required']}, "
        f"with_official_text={cov['with_official_text']}, kra_gated={cov['kra_gated']}"
    )
    print("By category:", ", ".join(f"{k}={v}" for k, v in cov["by_category"].items()))
    if args.write_review:
        from pipeline.lawset import default_lawset
        ls = default_lawset()
        lines = [
            "# Lawyer Review Sheet",
            "",
            f"Lawset version: `{cov['version']}`",
            "",
            "This sheet lists every law-set entry with `review_required: true`, plus the three boundary questions.",
            "Only a human legal reviewer may mark an item verified.",
            "",
        ]
        for eid, entry in ls.entries.items():
            if not entry.get("review_required"):
                continue
            lines += [
                f"## {eid}: {entry['act']}, {entry['section']}",
                f"- **Authority**: `{entry['authority_type']}` | **Contract out**: `{entry.get('parties_can_contract_out')}`",
                f"- **Verification status**: {entry.get('verification_status')}",
                f"- **Source**: {entry.get('source_url')}",
                f"- **Current wording shown**: {entry.get('rule')}",
                "- **Reviewer verdict / date / initials**: `____________________ / __________ / ______`",
                "",
            ]
        lines += [
            "## Boundary Question 1: 12-month and 11-month + renewal registration threshold",
            "- **Current wording shown**: Many sources say a lease of 12 months or more is registered. Ask whether this one will be, or keep it to 11 months. (Applies to exact 12-month terms and 11-month terms with automatic renewal.)",
            "- **Reviewer verdict / date / initials**: `____________________ / __________ / ______`",
            "",
            "## Boundary Question 2: Leave-and-licence agreements",
            "- **Current wording shown**: This looks like a leave-and-licence agreement. Some provisions RentRight checks are written for leases, so read the notes carefully.",
            "- **Reviewer verdict / date / initials**: `____________________ / __________ / ______`",
            "",
            "## Boundary Question 3: Forfeiture clauses under Contract Act s.74 (CA-74)",
            "- **Current wording shown**: Deposits and earnest money forfeiture must be reasonable compensation, not a penalty (CA-74).",
            "- **Reviewer verdict / date / initials**: `____________________ / __________ / ______`",
            "",
        ]
        out_path = ROOT / "docs" / "LAWYER_REVIEW.md"
        out_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"Wrote {out_path}")

    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print("Law set lint passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
