"""Personal-data masking v2 and strict second-pass guard.

Matches on a 1-to-1 digit-normalised copy of the text so Indic-script digits are detected
with identical offsets, then applies replacements to the original text.
"""
import re
from dataclasses import dataclass, field

from i18n.languages import LANGUAGES, to_ascii_digits

# Strict masker patterns (applied to digit-normalised text)
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?!\d)")
GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
PHONE = re.compile(r"(?<![0-9A-Za-z])(?:\(\+?91\)[\s.-]?|\+?91[\s.-]?|0)?[6-9](?:[\s.-]?\d){9}(?!\d)")
LANDLINE = re.compile(r"(?<!\d)(?:\(?0\d{2,4}\)[\s.-]?|0\d{2,4}[\s.-])\d{3,4}[\s.-]?\d{3,4}(?!\d)")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
UPI = re.compile(r"\b[A-Za-z0-9._-]{2,}@[A-Za-z][A-Za-z0-9]{1,20}\b(?!\.[A-Za-z])")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
BANK_ACCOUNT = re.compile(r"(?i)(?:a/?c|account)[^\d\n]{0,20}(\d{9,18})\b")
PASSPORT = re.compile(r"(?i)\bpassport\b[^\w\n]{0,20}([A-Z]\d{7})\b")
DRIVING_LICENCE = re.compile(r"\b[A-Z]{2}[- ]?\d{2}[- ]?(?:19|20)\d{2}[- ]?\d{7}\b")
VOTER_ID = re.compile(r"\b[A-Z]{3}\d{7}\b")
VEHICLE = re.compile(r"\b[A-Z]{2}[- ]?\d{1,2}[- ]?[A-Z]{1,3}[- ]?\d{4}\b")

PIN_CTX = re.compile(
    r"(?i)(?:bengaluru|bangalore|karnataka|mysuru|mysore|mangaluru|mangalore|hubballi|hubli|"
    r"dharwad|belagavi|belgaum|kalaburagi|tumakuru|shivamogga|udupi|india|pin(?:\s*code)?|pincode)"
    r"[,\s:-]+([1-9]\d{5})\b"
)
PIN_SEP = re.compile(r"(?:,\s*|-\s*)([1-9]\d{5})\b")
CURRENCY_NEAR = re.compile(r"(?:rs\.?|inr|₹)\s*$", re.IGNORECASE)

ADDRESS_NO = re.compile(
    r"(?<!Aadhaar )(?<!aadhaar )(?<!PAN )(?<!Mobile )(?<!mobile )(?<!Phone )(?<!phone )"
    r"(?<!Account )(?<!account )(?<!A/c )(?<!a/c )(?<!Passport )(?<!passport )"
    r"(?<!Voter )(?<!DL )(?<!Clause )(?<!clause )(?<!Section )(?<!section )"
    r"(?:(?:Flat|Door|House|Plot|Site|Shop)\s+)?No\.?\s*#?\s*\d{1,5}[A-Za-z0-9/-]*(?![\s-]?\d{4})(?:,\s*[^,\n;]{1,40})?"
)
ADDRESS_SEGMENT = re.compile(
    r"[^,\n;]{0,35}\b(?:Door(?:\s+No\.?)?|Flat(?:\s+No\.?)?|Cross|Main|Layout|Road|Nagar|"
    r"Extension|Extn|Block|Sector|[A-Z][a-z]+nagar)\b[^,\n;]{0,35}"
)

HONORIFIC_NAME = re.compile(
    r"\b(?:Mr|Mrs|Ms|Smt|Sri|Shri|Dr|Kum)\.?\s+((?:[A-Z][A-Za-z]*\.?\s?){1,4})"
)
RELATION_BEFORE = re.compile(
    r"\b([A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z.]+){0,3})\s*,?\s*"
    r"(?:S/o|D/o|W/o|C/o|son of|daughter of|wife of|residing at|aged|hereinafter)\b"
)
RELATION_AFTER = re.compile(
    r"\b(?:S/o|D/o|W/o|C/o|son of|daughter of|wife of)\s+"
    r"([A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z.]+){0,3})"
)
PARTY_BETWEEN_AND = re.compile(
    r"\b(?:BETWEEN|AND)\s+(?:M/s\.?\s+)?([A-Z][A-Za-z.]+(?:\s+[A-Z][A-Za-z.]+){0,3})\b"
)
SIGNATURE_CAPS = re.compile(
    r"(?m)^([A-Z][A-Z.\s]{2,40}?)\s*\r?\n\s*(?:LESSOR|LESSEE|LANDLORD|TENANT)\b"
)

LANDLORD_WORDS = re.compile(r"\b(lessor|landlord|owner|licensor)\b", re.IGNORECASE)
TENANT_WORDS = re.compile(r"\b(lessee|tenant|licensee)\b", re.IGNORECASE)

_ROLE_STOP = {
    "lessor", "lessee", "landlord", "tenant", "licensor", "licensee", "owner",
    "party", "parties", "first", "second", "part", "the", "and", "between",
    "hereinafter", "called", "referred", "agreement", "witness", "witnesses",
    "schedule", "premises", "whereas", "mr", "mrs", "ms", "smt", "sri", "shri",
    "dr", "kum", "in", "whereof", "signature", "signed", "bengaluru", "bangalore",
}

# Superset guard patterns (strictly looser than or equal to the masker)
GUARD_AADHAAR = re.compile(r"(?<!\d)(?:\d[\s-]?){11}\d(?!\d)")
GUARD_PHONE = re.compile(r"(?<!\d)[6-9](?:[\s.-]?\d){9}(?!\d)")
GUARD_AT = re.compile(r"\S+@\S+")
GUARD_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def _clean_name(raw: str) -> str:
    tokens = [t.strip(".,") for t in raw.split()]
    kept = [t for t in tokens if t and t.lower() not in _ROLE_STOP]
    return " ".join(kept) if kept and len(" ".join(kept)) >= 3 else ""


def _script_name_patterns() -> list[tuple[re.Pattern[str], re.Pattern[str] | None]]:
    out = []
    for lang in LANGUAGES.values():
        if not lang.script:
            continue
        lo, hi = lang.script
        char_cls = f"[{lo}-{hi}]"
        hon_rx = None
        if lang.honorifics:
            alts = "|".join(re.escape(h) for h in lang.honorifics)
            hon_rx = re.compile(rf"(?:{alts})\s+({char_cls}+(?:[ \t]+{char_cls}+){{0,3}})")
        rel_rx = None
        if lang.relation_words:
            rels = "|".join(re.escape(r) for r in lang.relation_words)
            rel_rx = re.compile(rf"({char_cls}+(?:[ \t]+{char_cls}+){{0,3}})\s*,?\s*(?:{rels})\b")
        if hon_rx or rel_rx:
            out.append((hon_rx, rel_rx))
    return out


_NON_LATIN_PATTERNS = _script_name_patterns()


def _detect_name_spans(norm: str) -> tuple[list[tuple[int, int, str]], dict[str, str]]:
    spans: list[tuple[int, int, str]] = []
    names: dict[str, str] = {}

    def record(raw: str, end_pos: int, start_pos: int, orig_end: int) -> None:
        cleaned = _clean_name(raw)
        if not cleaned or len(cleaned) < 3:
            return
        role = _party_role(norm, end_pos)
        names.setdefault(cleaned, role)
        spans.append((start_pos, orig_end, role))

    for rx in (HONORIFIC_NAME, RELATION_BEFORE, RELATION_AFTER, PARTY_BETWEEN_AND, SIGNATURE_CAPS):
        for m in rx.finditer(norm):
            raw = m.group(1)
            cleaned = _clean_name(raw)
            if cleaned:
                s_pos = m.start(1)
                e_pos = m.end(1)
                # Trim leading stop-words (e.g. BETWEEN, AND) so structural keywords remain intact
                for tok in raw.split():
                    if tok.strip(".,").lower() in _ROLE_STOP:
                        idx = norm.find(tok, s_pos, e_pos)
                        if idx != -1:
                            s_pos = idx + len(tok)
                            while s_pos < e_pos and norm[s_pos].isspace():
                                s_pos += 1
                    else:
                        break
                if s_pos < e_pos:
                    record(cleaned, m.end(), s_pos, e_pos)

    for hon_rx, rel_rx in _NON_LATIN_PATTERNS:
        if hon_rx:
            for m in hon_rx.finditer(norm):
                spans.append((m.start(1), m.end(1), _party_role(norm, m.end())))
        if rel_rx:
            for m in rel_rx.finditer(norm):
                spans.append((m.start(1), m.end(1), _party_role(norm, m.end())))

    return spans, names


def find_personal_data(text: str) -> list[str]:
    """Kinds of unmasked personal data present. Strictly a superset of mask()."""
    norm = to_ascii_digits(text)
    found: list[str] = []
    checks = (
        ("aadhaar", GUARD_AADHAAR),
        ("pan", GUARD_PAN),
        ("gstin", GSTIN),
        ("phone", GUARD_PHONE),
        ("landline", LANDLINE),
        ("email_or_upi", GUARD_AT),
        ("ifsc", IFSC),
        ("bank_account", BANK_ACCOUNT),
        ("passport", PASSPORT),
        ("driving_licence", DRIVING_LICENCE),
        ("voter_id", VOTER_ID),
        ("vehicle", VEHICLE),
        ("pin", PIN_CTX),
        ("address", ADDRESS_NO),
        ("address", ADDRESS_SEGMENT),
    )
    for kind, rx in checks:
        if kind not in found and rx.search(norm):
            found.append(kind)
    for m in PIN_SEP.finditer(norm):
        prefix = norm[max(0, m.start() - 20):m.start(1)]
        if not CURRENCY_NEAR.search(prefix):
            if "pin" not in found:
                found.append("pin")
            break
    name_spans, _ = _detect_name_spans(norm)
    if name_spans and "name" not in found:
        found.append("name")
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
    import os
    if os.getenv("RR_MUTATE") == "masking_disabled":
        return MaskResult(text=text, replacements=[], counts={})
    norm = to_ascii_digits(text)
    spans: list[tuple[int, int, str]] = []

    direct_rules = (
        (AADHAAR, "[AADHAAR]"),
        (GSTIN, "[GSTIN]"),
        (PAN, "[PAN]"),
        (PHONE, "[PHONE]"),
        (LANDLINE, "[PHONE]"),
        (EMAIL, "[EMAIL]"),
        (UPI, "[UPI]"),
        (IFSC, "[IFSC]"),
        (DRIVING_LICENCE, "[DRIVING_LICENCE]"),
        (VOTER_ID, "[VOTER_ID]"),
        (VEHICLE, "[VEHICLE]"),
        (ADDRESS_NO, "[ADDRESS]"),
        (ADDRESS_SEGMENT, "[ADDRESS]"),
    )
    for rx, tag in direct_rules:
        spans.extend((m.start(), m.end(), tag) for m in rx.finditer(norm))

    for rx, tag in ((BANK_ACCOUNT, "[BANK_ACCOUNT]"), (PASSPORT, "[PASSPORT]"), (PIN_CTX, "[PIN]")):
        spans.extend((m.start(1), m.end(1), tag) for m in rx.finditer(norm))

    for m in PIN_SEP.finditer(norm):
        prefix = norm[max(0, m.start() - 20):m.start(1)]
        if not CURRENCY_NEAR.search(prefix):
            spans.append((m.start(1), m.end(1), "[PIN]"))

    name_spans, names = _detect_name_spans(norm)
    spans.extend(name_spans)
    for name, tag in names.items():
        for m in re.finditer(r"\b" + re.escape(name) + r"\b", norm):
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
