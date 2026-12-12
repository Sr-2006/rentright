"""Document-type guard and missing-page detector (WP-09)."""
import itertools
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

_GLOSSARY_PATH = Path(__file__).resolve().parent.parent / "i18n" / "glossary.json"
TERMS = json.loads(_GLOSSARY_PATH.read_text(encoding="utf-8")).get("terms", {})

DocType = Literal["rental_agreement", "leave_and_licence", "commercial_lease", "not_rental", "unclear"]

LEAVE_LICENCE_BANNER = (
    "This looks like a leave-and-licence agreement. "
    "Some provisions RentRight checks are written for leases, so read the notes carefully."
)
COMMERCIAL_BANNER = (
    "This looks like a commercial lease. Most provisions RentRight checks apply only to "
    "residential tenancies, so check the notes carefully."
)
UNCLEAR_BANNER = (
    "Could not clearly confirm this is a rental agreement; check that you uploaded the right pages."
)

_NEGATIVE_KINDS: list[tuple[str, tuple[re.Pattern[str], ...]]] = [
    ("sale deed", (
        re.compile(r"\b(?:absolute\s+)?sale\s+deed\b", re.IGNORECASE),
        re.compile(r"\bsale\s+consideration\b", re.IGNORECASE),
        re.compile(r"\bconveyance\b", re.IGNORECASE),
        re.compile(r"\bvendor\b", re.IGNORECASE),
        re.compile(r"\bpurchaser\b", re.IGNORECASE),
        re.compile(r"\bfreehold\b", re.IGNORECASE),
    )),
    ("gift deed", (
        re.compile(r"\bgift\s+deed\b", re.IGNORECASE),
        re.compile(r"\bdonor\b", re.IGNORECASE),
        re.compile(r"\bdonee\b", re.IGNORECASE),
    )),
    ("power of attorney", (
        re.compile(r"\bpower\s+of\s+attorney\b", re.IGNORECASE),
        re.compile(r"\blawful\s+attorney\b", re.IGNORECASE),
    )),
    ("employment offer letter", (
        re.compile(r"\boffer\s+letter\b", re.IGNORECASE),
        re.compile(r"\bemployment\b", re.IGNORECASE),
        re.compile(r"\bannual\s+ctc\b", re.IGNORECASE),
        re.compile(r"\bposition\s+of\b", re.IGNORECASE),
    )),
    ("loan agreement", (
        re.compile(r"\bloan\s+agreement\b", re.IGNORECASE),
        re.compile(r"\bprincipal\s+loan\b", re.IGNORECASE),
        re.compile(r"\bborrower\b", re.IGNORECASE),
        re.compile(r"\bequated\s+monthly\s+instal", re.IGNORECASE),
    )),
    ("tax invoice", (
        re.compile(r"\btax\s+invoice\b", re.IGNORECASE),
        re.compile(r"\bgstin\b", re.IGNORECASE),
        re.compile(r"\bcgst\b", re.IGNORECASE),
        re.compile(r"\bsgst\b", re.IGNORECASE),
    )),
    ("electricity bill", (
        re.compile(r"\belectricity\s+bill\b", re.IGNORECASE),
        re.compile(r"\bbescom\b", re.IGNORECASE),
        re.compile(r"\bunits\s+consumed\b", re.IGNORECASE),
        re.compile(r"\bkwh\b", re.IGNORECASE),
        re.compile(r"\bconsumer\s+account\b", re.IGNORECASE),
    )),
]

_RENT_WORDS = [v for k in ("rent", "security deposit", "tenant", "landlord", "lease") for v in TERMS.get(k, {}).values() if v]
_INDIC_RENT_PATTERN = "|".join(re.escape(w) for w in _RENT_WORDS if len(w) >= 2)

_POSITIVE_SIGNALS: list[tuple[str, re.Pattern[str]]] = [
    ("rent", re.compile(r"\b(?:monthly\s+)?rents?\b" + (f"|{_INDIC_RENT_PATTERN}" if _INDIC_RENT_PATTERN else ""), re.IGNORECASE)),
    ("tenant", re.compile(r"\b(?:tenant|lessee|renter|licensee)\b", re.IGNORECASE)),
    ("landlord", re.compile(r"\b(?:landlord|lessor|owner|licensor)\b", re.IGNORECASE)),
    ("deposit", re.compile(r"\b(?:security\s+)?deposit\b", re.IGNORECASE)),
    ("premises", re.compile(r"\b(?:premises|demised|flat|apartment|house|room|residential)\b", re.IGNORECASE)),
    ("term", re.compile(r"\b(?:tenancy|lease|months?|term|period)\b", re.IGNORECASE)),
    ("schedule", re.compile(r"\bschedule\b", re.IGNORECASE)),
]

_LICENCE_PATTERNS = (
    re.compile(r"\bleave\s+(?:and|&)\s+licen[cs]e\b", re.IGNORECASE),
    re.compile(r"\blicensor\b", re.IGNORECASE),
    re.compile(r"\blicensee\b", re.IGNORECASE),
    re.compile(r"\blicen[cs]e\s+fee\b", re.IGNORECASE),
)

_COMMERCIAL_PATTERNS = (
    re.compile(r"\bcommercial\s+(?:lease|premises|space|property)\b", re.IGNORECASE),
    re.compile(r"\boffice\s+space\b", re.IGNORECASE),
    re.compile(r"\bretail\s+shop\b", re.IGNORECASE),
    re.compile(r"\bwarehouse\b", re.IGNORECASE),
    re.compile(r"\bshowroom\b", re.IGNORECASE),
    re.compile(r"\bgodown\b", re.IGNORECASE),
    re.compile(r"\bbusiness\s+(?:use|operations)\b", re.IGNORECASE),
)


class NotRentalDocumentError(ValueError):
    """Raised before any model call when uploaded text clearly is not a rental agreement."""

    def __init__(self, likely_kind: str | None = None, message: str | None = None) -> None:
        self.likely_kind = likely_kind or "non-rental document"
        self.code = "not_rental"
        msg = message or (
            f"This looks like a {self.likely_kind}, not a rental agreement. "
            "Please upload the rental agreement pages."
        )
        super().__init__(msg)


@dataclass
class DocTypeResult:
    doc_type: DocType
    likely_kind: str | None = None
    positive_signals: list[str] = field(default_factory=list)
    negative_signals: list[str] = field(default_factory=list)
    banner: str | None = None


def classify_document(text: str) -> DocTypeResult:
    """Deterministically classify the uploaded document before calling any model."""
    src = text or ""
    pos = [name for name, rx in _POSITIVE_SIGNALS if rx.search(src)]

    neg_matches: list[tuple[str, list[str]]] = []
    for kind, rxs in _NEGATIVE_KINDS:
        hits = [rx.pattern for rx in rxs if rx.search(src)]
        if hits:
            neg_matches.append((kind, hits))

    strong_lease_header = bool(
        re.search(r"\b(rental\s+agreement|lease\s+agreement|lease\s+deed|tenancy\s+agreement|leave\s+(?:and|&)\s+licen[cs]e)\b", src, re.IGNORECASE)
    )
    if neg_matches and not strong_lease_header:
        best_kind, best_hits = max(neg_matches, key=lambda x: len(x[1]))
        if not ("tenant" in pos and "landlord" in pos and "deposit" in pos):
            return DocTypeResult(
                doc_type="not_rental",
                likely_kind=best_kind,
                positive_signals=pos,
                negative_signals=[best_kind] + best_hits,
                banner=f"This looks like a {best_kind}, not a rental agreement. Please upload the rental agreement pages.",
            )

    lic_hits = sum(1 for rx in _LICENCE_PATTERNS if rx.search(src))
    if lic_hits >= 2 or re.search(r"\bleave\s+(?:and|&)\s+licen[cs]e\b", src, re.IGNORECASE):
        return DocTypeResult(
            doc_type="leave_and_licence",
            positive_signals=pos,
            banner=LEAVE_LICENCE_BANNER,
        )

    comm_hits = sum(1 for rx in _COMMERCIAL_PATTERNS if rx.search(src))
    if comm_hits >= 1 and not re.search(r"\bresidential\s+(?:rental|lease|flat|premises|tenancy)\b", src, re.IGNORECASE):
        return DocTypeResult(
            doc_type="commercial_lease",
            positive_signals=pos,
            banner=COMMERCIAL_BANNER,
        )

    # Indic scripts carrying glossary rent/deposit words without English headers
    indic_hits = sum(1 for w in _RENT_WORDS if len(w) >= 2 and w in src)
    if len(pos) >= 2 or indic_hits >= 2 or (indic_hits >= 1 and len(pos) >= 1):
        return DocTypeResult(
            doc_type="rental_agreement",
            positive_signals=pos,
        )

    return DocTypeResult(
        doc_type="unclear",
        positive_signals=pos,
        banner=UNCLEAR_BANNER,
    )


def detect_missing_pages(text: str) -> list[str]:
    """Detect structural signs that pages may be missing from the uploaded agreement."""
    findings: list[str] = []
    src = (text or "").strip()
    if not src:
        return findings

    # 1. Clause numbering skips (e.g. 1, 2, 4)
    nums = [int(m.group(1)) for m in re.finditer(r"^\s*(\d{1,2})[.)]\s+", src, re.MULTILINE)]
    if len(nums) >= 2:
        if nums[0] > 1:
            findings.append(f"Numbering starts at Clause {nums[0]} instead of 1 (earlier page may be missing).")
        for a, b in itertools.pairwise(nums):
            if b > a + 1:
                findings.append(
                    f"Clause numbering skips from {a} to {b} (Clause {a + 1} may be on a missing page)."
                )

    # 2. Last clause ends mid-sentence
    lines = [ln.strip() for ln in src.splitlines() if ln.strip()]
    sig_rx = re.compile(r"^(?:lessor|lessee|landlord|tenant|witness|witnesses)[:.\s]*$", re.IGNORECASE)
    body_lines = [ln for ln in lines if not sig_rx.match(ln)]
    if body_lines:
        last = body_lines[-1]
        words = last.split()
        if len(words) >= 5 and last[-1] not in ".?!:\")'" and not last.endswith("/-"):
            findings.append("The last visible clause appears to end mid-sentence without punctuation.")

    # 3. 'Schedule' referenced in body without a Schedule section
    if re.search(r"\bschedule\b", src, re.IGNORECASE) and not re.search(
        r"^\s*(?:SCHEDULE(?:\s+OF\s+PROPERTY|\s+PREMISES|\s+A\b)?\s*[:\-]|THE\s+SCHEDULE\b)",
        src,
        re.IGNORECASE | re.MULTILINE,
    ):
        findings.append("The text mentions a 'Schedule' but no Schedule section appears at the end.")

    # 4. Witness block mentioned without content
    if re.search(r"\b(?:in witness whereof|witnesses?)\b", src, re.IGNORECASE):
        m_w = re.search(r"\bwitnesses?\s*:?\s*$", src, re.IGNORECASE | re.MULTILINE)
        if m_w and not src[m_w.end():].strip():
            findings.append("The witness block heading is present with no witness details below it.")

    return findings
