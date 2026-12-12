"""Deterministic vague-wording detector. Produces WordingNotes, never legal flags."""
import json
import re
from functools import lru_cache
from pathlib import Path

from .models import WordingNote

VAGUE_PATH = Path(__file__).resolve().parent.parent / "data" / "vague_terms.json"


@lru_cache(maxsize=1)
def _phrases() -> list[tuple[re.Pattern, str, str]]:
    data = json.loads(VAGUE_PATH.read_text(encoding="utf-8"))
    out = []
    for p in data["phrases"]:
        text = p["text"]
        left = r"\b" if text[0].isalnum() else ""
        right = r"\b" if text[-1].isalnum() else ""
        out.append((re.compile(left + re.escape(text) + right, re.I), text, p["why"]))
    return out


def find_vague(clause_text: str, clause_index: int) -> list[WordingNote]:
    notes = []
    for rx, text, why in _phrases():
        for m in rx.finditer(clause_text):
            notes.append(WordingNote(text, why, clause_index, m.start(), m.end()))
    return sorted(notes, key=lambda n: n.start)
