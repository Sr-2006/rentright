"""Split agreement text into clauses. Rules first; the LLM only for long blocks with no numbering."""
import logging
import re
from dataclasses import dataclass

from pydantic import BaseModel

from i18n.languages import ALL_DIGITS

from . import prompts

log = logging.getLogger("rentright.splitter")

DIGITS = "0-9" + ALL_DIGITS  # ASCII plus every supported script's digits
NUMBERED = re.compile(rf"^[ \t]*(?:clause\s+)?([{DIGITS}]{{1,2}})\s*[.)]\s+(?=\S)", re.M | re.I)
THAT_THE = re.compile(r"^[ \t]*That\s+the\b", re.M)
END_MARK = re.compile(r"^[ \t]*(IN WITNESS WHEREOF|SCHEDULE\b|WITNESSES\b)", re.M | re.I)
LONG_BLOCK = 1200


@dataclass
class Clause:
    index: int            # 0 = preamble; 1..n in reading order
    number: str | None    # as printed, e.g. "7"
    text: str
    start: int            # offsets in the (masked) agreement text
    end: int
    kind: str = "clause"  # "preamble" | "clause" | "end"
    category: str = "other"
    original_text: str | None = None   # the original when the analysis ran on a translation
    source_language: str | None = None  # language code of that original


class SplitOut(BaseModel):
    first_words: list[str]


def _trimmed(text: str, s: int, e: int) -> tuple[int, int]:
    while s < e and text[s].isspace():
        s += 1
    while e > s and text[e - 1].isspace():
        e -= 1
    return s, e


def split(text: str, llm=None) -> list[Clause]:
    end_m = END_MARK.search(text)
    body_end = end_m.start() if end_m else len(text)
    starts = [(m.start(), m.group(1)) for m in NUMBERED.finditer(text, 0, body_end)]
    if len(starts) < 2:
        starts = [(m.start(), None) for m in THAT_THE.finditer(text, 0, body_end)]

    clauses: list[Clause] = []
    if starts:
        s, e = _trimmed(text, 0, starts[0][0])
        if e > s:
            clauses.append(Clause(0, None, text[s:e], s, e, "preamble"))
        for i, (pos, num) in enumerate(starts):
            nxt = starts[i + 1][0] if i + 1 < len(starts) else body_end
            s, e = _trimmed(text, pos, nxt)
            clauses.append(Clause(len(clauses) if clauses and clauses[0].kind == "preamble" else len(clauses) + 1,
                                  num, text[s:e], s, e))
    else:
        clauses = _paragraphs(text, body_end, llm)

    if end_m:
        s, e = _trimmed(text, end_m.start(), len(text))
        clauses.append(Clause(clauses[-1].index + 1 if clauses else 1, None, text[s:e], s, e, "end"))
    _renumber(clauses)
    return clauses


def _renumber(clauses: list[Clause]) -> None:
    n = 0
    for c in clauses:
        if c.kind == "preamble":
            c.index = 0
        else:
            n += 1
            c.index = n


def _paragraphs(text: str, body_end: int, llm) -> list[Clause]:
    out: list[Clause] = []
    for m in re.finditer(r"\S(?:.|\n(?!\s*\n))*", text[:body_end]):
        s, e = m.start(), m.end()
        if e - s > LONG_BLOCK and llm is not None:
            out += _llm_split(text, s, e, llm)
        else:
            out.append(Clause(0, None, text[s:e], s, e))
    if out:
        out[0].kind = "preamble"
    return out


def _llm_split(text: str, s: int, e: int, llm) -> list[Clause]:
    block = text[s:e]
    version, system, user = prompts.render("split", block=block)
    try:
        res = llm.generate_json("split", version, system, user, SplitOut)
    except Exception as err:  # keep the block whole rather than fail
        log.warning("LLM split failed: %s", err)
        return [Clause(0, None, block, s, e)]
    cuts, pos = [], 0
    for words in res.first_words:
        i = block.find(words.strip()[:40], pos)
        if i >= 0:
            cuts.append(i)
            pos = i + 1
    if not cuts or cuts[0] != 0:
        cuts = [0] + cuts
    out = []
    for i, c in enumerate(cuts):
        a, b = _trimmed(block, c, cuts[i + 1] if i + 1 < len(cuts) else len(block))
        if b > a:
            out.append(Clause(0, None, block[a:b], s + a, s + b))
    return out


def format_clauses(clauses: list[Clause], max_chars: int = 700) -> str:
    lines = []
    for c in clauses:
        if c.kind == "end":
            continue
        t = " ".join(c.text.split())
        lines.append(f"[{c.index}] {t[:max_chars]}{'…' if len(t) > max_chars else ''}")
    return "\n".join(lines)
