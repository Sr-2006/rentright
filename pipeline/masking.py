"""Personal-data masking. Runs before any model sees the text.

Replaces Aadhaar, PAN, phone numbers, emails and party names with tags, and keeps
an offset map so spans in the masked text can be mapped back to the original
(needed to highlight clauses on the page image). The map lives in memory only.
"""
import re
from dataclasses import dataclass, field

AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
PHONE = re.compile(r"(?<![\d+])(?:\+91[ -]?|0)?[6-9]\d{9}(?!\d)")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
HONORIFIC_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Smt|Sri|Shri|Dr|Kum)\.?\s+((?:[A-Z][A-Za-z]*\.?\s?){1,4})")
LANDLORD_WORDS = re.compile(r"\b(lessor|landlord|owner|licensor)\b", re.I)
TENANT_WORDS = re.compile(r"\b(lessee|tenant|licensee)\b", re.I)


def find_personal_data(text: str) -> list[str]:
    """Kinds of unmasked personal data present. Used by the LLM client guard."""
    found = []
    for kind, rx in (("aadhaar", AADHAAR), ("pan", PAN), ("phone", PHONE), ("email", EMAIL)):
        if rx.search(text):
            found.append(kind)
    return found


@dataclass
class MaskResult:
    text: str
    # (masked_start, masked_end, orig_start, orig_end) for every replacement, in order
    replacements: list[tuple[int, int, int, int]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def to_original(self, pos: int) -> int:
        """Map an offset in the masked text to the original text."""
        shift = 0
        for ms, me, os_, oe in self.replacements:
            if pos < ms:
                break
            if pos < me:  # inside a tag: point at the start of the original span
                return os_
            shift = oe - me
        return pos + shift


def _party_role(text: str, end: int) -> str:
    window = text[end:end + 400]
    lm, tm = LANDLORD_WORDS.search(window), TENANT_WORDS.search(window)
    if lm and (not tm or lm.start() < tm.start()):
        return "[LANDLORD]"
    if tm:
        return "[TENANT]"
    return "[PERSON]"


def mask(text: str) -> MaskResult:
    spans: list[tuple[int, int, str]] = []
    for rx, tag in ((AADHAAR, "[AADHAAR]"), (PAN, "[PAN]"), (PHONE, "[PHONE]"), (EMAIL, "[EMAIL]")):
        spans += [(m.start(), m.end(), tag) for m in rx.finditer(text)]

    names: dict[str, str] = {}
    for m in HONORIFIC_NAME.finditer(text):
        name = m.group(1).strip().rstrip(".,")
        if len(name) < 3:
            continue
        names.setdefault(name, _party_role(text, m.end()))
    for name, tag in names.items():
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", text):
            spans.append((m.start(), m.end(), tag))

    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    merged: list[tuple[int, int, str]] = []
    for s in spans:
        if merged and s[0] < merged[-1][1]:
            continue
        merged.append(s)

    out, reps, counts, last, mpos = [], [], {}, 0, 0
    for start, end, tag in merged:
        out.append(text[last:start])
        mpos += start - last
        out.append(tag)
        reps.append((mpos, mpos + len(tag), start, end))
        mpos += len(tag)
        last = end
        counts[tag] = counts.get(tag, 0) + 1
    out.append(text[last:])
    return MaskResult("".join(out), reps, counts)
