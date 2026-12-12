"""Disk cache for model responses, keyed by provider, model, prompt id/version and input."""
import hashlib
from pathlib import Path


class DiskCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def key(*parts: str) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p.encode("utf-8"))
            h.update(b"\x00")
        return h.hexdigest()

    def get(self, key: str) -> str | None:
        p = self.root / key[:2] / f"{key}.json"
        return p.read_text(encoding="utf-8") if p.exists() else None

    def put(self, key: str, value: str) -> None:
        d = self.root / key[:2]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{key}.json").write_text(value, encoding="utf-8")
