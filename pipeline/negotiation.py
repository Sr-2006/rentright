"""Negotiation kit builder and bilingual request-for-changes compiler (WP-24).

Draft suggestions only — never legal notices, threats, or outcome guarantees.
"""
import json
from functools import lru_cache
from pathlib import Path

from i18n.translate import BaseTranslator

from .report import NegotiationItem

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "negotiation_templates.json"
ENDING_LINE = "This is a request, not a legal requirement."


@lru_cache(maxsize=1)
def load_negotiation_templates(path: Path | None = None) -> dict[str, dict]:
    p = path or DATA_PATH
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8")).get("templates", {})


def _make_item(item_id: str, tpl_id: str, title: str, tpl: dict, *,
               clause_index: int | None = None, clause_number: str | None = None,
               source_label: str = "") -> NegotiationItem:
    return NegotiationItem(
        id=item_id,
        template_id=tpl_id,
        title=title,
        clause_index=clause_index,
        clause_number=clause_number,
        source_label=source_label,
        ask_polite=tpl["ask_polite"],
        ask_firm=tpl["ask_firm"],
        suggested_clause=tpl["suggested_clause"],
        fallback=tpl["fallback"],
        reason_line=tpl["reason_line"],
        review_required=bool(tpl.get("review_required", True)),
        drafted_by=str(tpl.get("drafted_by", "assistant")),
        tag=str(tpl.get("tag", "draft wording")),
    )


def build_negotiation_kit(report, *, path: Path | None = None) -> list[NegotiationItem]:
    """Assemble reviewed request templates for flagged clauses, agreement flags, and detected gaps."""
    templates = load_negotiation_templates(path)
    items: list[NegotiationItem] = []
    seen_ids: set[str] = set()

    def add_flag(c, f):
        cites = list(getattr(f, "citations", []) or [])
        tpl_id = next((ci.id for ci in cites if ci.id in templates), None)
        if not tpl_id:
            return
        where = f"Clause {c.number or c.index}" if c else "Whole agreement"
        c_tag = f"c{c.index}:" if c else "agr:"
        iid = f"{c_tag}{tpl_id}"
        if iid in seen_ids:
            return
        seen_ids.add(iid)
        items.append(_make_item(
            iid, tpl_id, f"{where}: {tpl_id}", templates[tpl_id],
            clause_index=c.index if c else None,
            clause_number=c.number if c else None,
            source_label=f.label,
        ))

    for c in getattr(report, "clauses", []):
        for f in getattr(c, "flags", []):
            add_flag(c, f)
    for f in getattr(report, "agreement_flags", []):
        add_flag(None, f)
    for g in getattr(report, "gaps", []):
        gid = g.id
        if gid in templates and gid not in seen_ids:
            seen_ids.add(gid)
            items.append(_make_item(gid, gid, g.title, templates[gid], source_label="gap"))
    return items


def _format_english_message(selected: list[NegotiationItem], tone: str) -> str:
    use_firm = tone == "firm"
    lines = [
        "Hello,",
        "",
        "Before signing the rental agreement, could we please review these requested updates:",
        "",
    ]
    for idx, it in enumerate(selected, 1):
        req = it.ask_firm if use_firm else it.ask_polite
        lines.append(f"{idx}. {it.title}")
        lines.append(f"   Request: {req}")
        lines.append(f"   Suggested wording: {it.suggested_clause}")
        lines.append(f"   Smaller option: {it.fallback}")
        lines.append(f"   Why: {it.reason_line}")
        lines.append("")
    lines.append(ENDING_LINE)
    return "\n".join(lines)


def compile_request_message(
    report,
    selected_ids: list[str] | None = None,
    *,
    tone: str = "polite",
    lang: str = "en",
    translator: BaseTranslator | None = None,
) -> dict:
    """Compile selected negotiation items into an editable message in English + optional chosen language."""
    kit = getattr(report, "negotiation", None) or build_negotiation_kit(report)
    if selected_ids:
        want = set(selected_ids)
        selected = [it for it in kit if it.id in want or it.template_id in want]
    else:
        selected = list(kit[:3])
    if not selected:
        selected = list(kit[:3])

    eng = _format_english_message(selected, tone)
    translated = eng
    if lang != "en" and translator is not None:
        parts = eng.splitlines()
        out_lines = [translator.translate(ln, lang) if ln.strip() else "" for ln in parts]
        translated = "\n".join(out_lines)
    return {
        "english": eng,
        "translated": translated,
        "lang": lang,
        "tone": tone if tone in ("polite", "firm") else "polite",
        "selected_ids": [it.id for it in selected],
        "review_required": True,
        "drafted_by": "assistant",
        "tag": "draft wording",
    }
