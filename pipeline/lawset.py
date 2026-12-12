"""Load the verified legal reference set and look entries up."""
import json
from functools import lru_cache
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "data" / "legal_reference_set.json"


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


REF_PATH = Path(__file__).resolve().parent.parent / "data" / "reference_patterns.json"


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
