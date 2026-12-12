"""Shared helpers for evaluation scripts."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA, RESULTS = ROOT / "data", ROOT / "results"
DOC_EXT = (".txt", ".pdf", ".jpg", ".jpeg", ".png")


def agreements(split: str | None = None, include_synthetic: bool = False):
    """Yield (id, document path, labels) for labelled agreements."""
    for lab in sorted(DATA.glob("*.json")):
        labels = json.loads(lab.read_text(encoding="utf-8"))
        if split and labels.get("split") != split:
            continue
        if labels.get("synthetic") and not include_synthetic:
            continue
        doc = next((DATA / f"{lab.stem}{e}" for e in DOC_EXT if (DATA / f"{lab.stem}{e}").exists()), None)
        if doc:
            yield lab.stem, doc, labels


def read_text(path: Path) -> str:
    if path.suffix == ".txt":
        return path.read_text(encoding="utf-8")
    from ingest import read_document
    return read_document([path]).text
