"""Deterministic gaps detector ("Not addressed in the text we read", WP-21)."""
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .report import GapOut, citation
from .splitter import Clause

HEADING = "Not addressed in the text we read"
MISSING_PAGES_NOTE = "Pages may be missing if you did not add them all."
DEFAULT_GAPS_PATH = Path(__file__).resolve().parent.parent / "data" / "gaps.json"


@dataclass(frozen=True)
class GapsResult:
    all_items: list[GapOut]
    shown: list[GapOut]
    heading: str = HEADING
    missing_pages_note: str = MISSING_PAGES_NOTE


@lru_cache(maxsize=4)
def _load_specs(path_str: str) -> list[dict]:
    raw = json.loads(Path(path_str).read_text(encoding="utf-8"))
    return list(raw.get("gaps", []))


def _any_match(patterns: list[str], text: str) -> bool:
    for pat in patterns:
        if re.search(pat, text, re.IGNORECASE):
            return True
    return False


def detect_boundary_gap(terms) -> GapOut | None:
    """Soft gap note (NOT a legal flag) for 12-month or 11-month-auto-renewal registration boundaries."""
    if terms is None:
        return None
    tm = getattr(terms, "term_months", None)
    reg = getattr(terms, "registered", None)
    ren = getattr(terms, "renewal", None)
    is_12m_boundary = (tm == 12 and reg is not True)
    is_11m_renewal = (tm == 11 and ren == "automatic")
    if not (is_12m_boundary or is_11m_renewal):
        return None
    note = (
        "Many sources say a lease of 12 months or more is registered. "
        "Ask whether this one will be, or keep it to 11 months."
    )
    return GapOut(
        id="GAP-12M-BOUNDARY",
        topic="registration_boundary",
        title="12-month registration boundary",
        status="partial",
        status_note=note,
        why_it_matters=(
            "Registration expectations around a 12-month term or an automatic renewal extending past "
            "one year can affect stamp duty and proof in court."
        ),
        ask="Will this agreement be registered at the Sub-Registrar's office, or kept to 11 months?",
        see_also=[citation("TPA-107"), citation("RA-17-49")],
        review_required=True,
    )


def detect_gaps(clauses: list[Clause], gaps_path: Path | None = None, terms=None) -> GapsResult:
    """Inspect English clause text for missing or partial common rental topics.

    Never calls an LLM, never produces a Flag, and never uses validator labels.
    """
    specs = _load_specs(str(gaps_path or DEFAULT_GAPS_PATH))
    active = [c for c in clauses if c.kind != "end"]
    full_text = "\n".join(c.text for c in active)

    all_items: list[GapOut] = []
    shown: list[GapOut] = []
    for g in specs:
        detect = g.get("detect", {})
        cat = detect.get("category")
        if cat:
            scoped = [c for c in active if c.category == cat]
            target_text = "\n".join(c.text for c in scoped) if scoped else full_text
        else:
            target_text = full_text

        present_any = detect.get("present_any", [])
        complete_if_any = detect.get("complete_if_any", [])
        none_of = detect.get("none_of", [])

        has_topic = _any_match(present_any, target_text)
        blocked = bool(none_of) and _any_match(none_of, target_text)
        has_complete = _any_match(complete_if_any, target_text)

        title = str(g["title"])
        if not has_topic:
            status = "not_found"
            status_note = f"We did not find {title.lower()} in the text we read."
        elif has_complete and not blocked:
            status = "covered"
            status_note = ""
        else:
            status = "partial"
            status_note = (
                f"We found a mention of {title.lower()}, "
                "but a key detail was not stated in the text we read."
            )

        cites = [citation(eid) for eid in g.get("see_also", [])]
        item = GapOut(
            id=str(g["id"]),
            topic=str(g["topic"]),
            title=title,
            status=status,
            status_note=status_note,
            why_it_matters=str(g["why_it_matters"]),
            ask=str(g["ask"]),
            see_also=cites,
            review_required=bool(g.get("review_required", True)),
        )
        all_items.append(item)
        if status in ("not_found", "partial"):
            shown.append(item)

    boundary = detect_boundary_gap(terms)
    if boundary is not None:
        all_items.append(boundary)
        shown.append(boundary)

    return GapsResult(all_items=all_items, shown=shown)
