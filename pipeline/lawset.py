"""Load the verified legal reference set, compute version stamp and coverage, and look entries up."""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_PATH = DATA_DIR / "legal_reference_set.json"
REF_PATH = DATA_DIR / "reference_patterns.json"
VAGUE_PATH = DATA_DIR / "vague_terms.json"
LAW_TEXT_DIR = DATA_DIR / "law_text"

_AMENDMENT_RX = re.compile(r"as amended to [^)]+", re.IGNORECASE)
_DATE_RX = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")


class LawSet:
    def __init__(self, data: dict):
        self.meta = data["_meta"]
        self.entries = {e["id"]: e for e in data["entries"]}

    @classmethod
    def load(cls, path: Path = DEFAULT_PATH) -> "LawSet":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    @property
    def allowed_labels(self) -> list[str]:
        return self.meta["allowed_labels"]

    def get(self, entry_id: str) -> dict | None:
        return self.entries.get(entry_id)

    def by_category(self, category: str) -> list[dict]:
        """Retrieval step 1: only entries tagged with the clause's category."""
        return [e for e in self.entries.values() if category in e["clause_categories"]]


@lru_cache(maxsize=1)
def default_lawset() -> LawSet:
    return LawSet.load()


class ReferenceSet:
    """One-sided clause patterns with no matching law entry. Citable only as ONE_SIDED_VS_REFERENCE."""

    def __init__(self, data: dict):
        self.meta = data["_meta"]
        self.patterns = {p["id"]: p for p in data["patterns"]}

    @classmethod
    def load(cls, path: Path = REF_PATH) -> "ReferenceSet":
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def get(self, pattern_id: str) -> dict | None:
        return self.patterns.get(pattern_id)

    def by_category(self, category: str) -> list[dict]:
        return [p for p in self.patterns.values() if category in p["clause_categories"]]


@lru_cache(maxsize=1)
def default_refset() -> ReferenceSet:
    return ReferenceSet.load()


def compute_lawset_version(data_dir: Path | None = None) -> str:
    """Compute a deterministic 12-hex SHA-256 stamp + newest date + amendment mention from the three data files."""
    d = Path(data_dir) if data_dir else DATA_DIR
    files = (d / "legal_reference_set.json", d / "reference_patterns.json", d / "vague_terms.json")
    h = hashlib.sha256()
    for p in files:
        h.update(p.read_bytes())
        h.update(b"\x00")
    digest = h.hexdigest()[:12]

    law_raw = json.loads(files[0].read_text(encoding="utf-8"))
    dates: list[str] = []
    dates.extend(_DATE_RX.findall(str(law_raw.get("_meta", {}).get("researched_on", ""))))
    amendment = ""
    for e in law_raw.get("entries", []):
        vs = str(e.get("verification_status", ""))
        dates.extend(_DATE_RX.findall(vs))
        if not amendment:
            m = _AMENDMENT_RX.search(vs)
            if m:
                amendment = m.group(0)
    newest_date = max(dates) if dates else "unknown-date"
    suffix = f"{newest_date}; {amendment}" if amendment else newest_date
    return f"{digest} ({suffix})"


def lawset_coverage(data_dir: Path | None = None) -> dict:
    """Compute dynamic coverage statistics from the law set and data/law_text/."""
    d = Path(data_dir) if data_dir else DATA_DIR
    law_raw = json.loads((d / "legal_reference_set.json").read_text(encoding="utf-8"))
    entries = law_raw.get("entries", [])
    text_dir = d / "law_text"
    official_files = {p.stem for p in text_dir.glob("*.md") if p.name.upper() != "README.MD"} if text_dir.exists() else set()

    total = len(entries)
    kra = sum(1 for e in entries if e["id"].startswith("KRA-"))
    central_and_model = total - kra
    review_required = sum(1 for e in entries if e.get("review_required"))
    with_official_text = sum(1 for e in entries if e["id"] in official_files)
    kra_gated = sum(
        1 for e in entries
        if e.get("authority_type") == "binding_state_if_act_applies"
        and "applicability_gate" not in e.get("clause_categories", [])
    )
    by_category: dict[str, int] = {}
    for e in entries:
        for cat in e.get("clause_categories", []):
            by_category[cat] = by_category.get(cat, 0) + 1

    sentence = (
        f"RentRight checks {total} provisions: {central_and_model} central law and model-law references, "
        f"{kra} Karnataka Rent Act entries; {review_required} are awaiting lawyer verification."
    )
    return {
        "total": total,
        "central_and_model": central_and_model,
        "karnataka_rent_act": kra,
        "review_required": review_required,
        "with_official_text": with_official_text,
        "kra_gated": kra_gated,
        "by_category": dict(sorted(by_category.items())),
        "lawset_version": compute_lawset_version(d),
        "sentence": sentence,
    }
