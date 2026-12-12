"""Myth check against RentRight's verified law set (`data/myths.json`, WP-25)."""
import json
import re
from functools import lru_cache
from pathlib import Path

from i18n.languages import to_ascii_digits

from .report import MythCard, citation
from .splitter import Clause

DEFAULT_MYTHS_PATH = Path(__file__).resolve().parent.parent / "data" / "myths.json"


@lru_cache(maxsize=4)
def load_myths(path: Path | None = None) -> list[dict]:
    p = path or DEFAULT_MYTHS_PATH
    raw = json.loads(p.read_text(encoding="utf-8"))
    return list(raw.get("myths", []))


def _to_card(item: dict) -> MythCard:
    return MythCard(
        id=str(item["id"]),
        claim=str(item["claim"]),
        verdict_text=str(item["verdict_text"]),
        citations=[citation(eid) for eid in item.get("entry_ids", [])],
        verified_as_of=str(item.get("verified_as_of", "")),
        caveat=str(item.get("caveat", "")),
        review_required=bool(item.get("review_required", True)),
    )


def match_myth(claim_or_question: str, path: Path | None = None) -> MythCard | None:
    """Match a user claim/question against `data/myths.json` regexes."""
    norm = to_ascii_digits((claim_or_question or "").strip())
    if not norm:
        return None
    for item in load_myths(path):
        for pat in item.get("match", []):
            if re.search(pat, norm, re.IGNORECASE):
                return _to_card(item)
    return None


def report_myth_cards(clauses: list[Clause], path: Path | None = None) -> list[MythCard]:
    """Return 'Heard it somewhere?' myth cards whose topics appear in the clauses."""
    combined = "\n".join(c.text for c in clauses if c.kind != "end")
    cards: list[MythCard] = []
    for item in load_myths(path):
        kws = item.get("topic_keywords", [])
        if any(re.search(re.escape(kw), combined, re.IGNORECASE) for kw in kws):
            cards.append(_to_card(item))
    return cards
