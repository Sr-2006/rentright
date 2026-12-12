"""Disk cache for model responses, keyed by provider, model, prompt id/version and input.

Disabled by default (LLM_CACHE=off). When enabled, tracks entries in a manifest tagged
by job_id and creation timestamp so delete and TTL sweeps remove them cleanly.
"""
import contextvars
import hashlib
import json
import threading
import time
from pathlib import Path

CURRENT_JOB_ID: contextvars.ContextVar[str] = contextvars.ContextVar("rentright_job_id", default="")


class DiskCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.root / "manifest.json"
        self._lock = threading.Lock()

    @staticmethod
    def key(*parts: str) -> str:
        h = hashlib.sha256()
        for p in parts:
            h.update(p.encode("utf-8"))
            h.update(b"\x00")
        return h.hexdigest()

    def _load_manifest(self) -> dict[str, dict]:
        if not self.manifest_path.exists():
            return {}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _save_manifest(self, manifest: dict[str, dict]) -> None:
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def get(self, key: str) -> str | None:
        p = self.root / key[:2] / f"{key}.json"
        return p.read_text(encoding="utf-8") if p.exists() else None

    def put(self, key: str, value: str, job_id: str | None = None) -> None:
        d = self.root / key[:2]
        d.mkdir(parents=True, exist_ok=True)
        entry_path = d / f"{key}.json"
        entry_path.write_text(value, encoding="utf-8")
        jid = job_id if job_id is not None else CURRENT_JOB_ID.get()
        with self._lock:
            manifest = self._load_manifest()
            manifest[key] = {
                "job_id": jid,
                "created_at": time.time(),
                "rel_path": f"{key[:2]}/{key}.json",
            }
            self._save_manifest(manifest)

    def purge_job(self, job_id: str) -> int:
        if not job_id:
            return 0
        removed = 0
        with self._lock:
            manifest = self._load_manifest()
            for key, meta in list(manifest.items()):
                if meta.get("job_id") == job_id:
                    rel = meta.get("rel_path") or f"{key[:2]}/{key}.json"
                    p = self.root / rel
                    if p.exists():
                        p.unlink(missing_ok=True)
                        removed += 1
                    manifest.pop(key, None)
            self._save_manifest(manifest)
        return removed

    def purge_expired(self, ttl_hours: float = 24.0) -> int:
        cutoff = time.time() - (ttl_hours * 3600.0)
        removed = 0
        with self._lock:
            manifest = self._load_manifest()
            for key, meta in list(manifest.items()):
                if float(meta.get("created_at", 0)) < cutoff:
                    rel = meta.get("rel_path") or f"{key[:2]}/{key}.json"
                    p = self.root / rel
                    if p.exists():
                        p.unlink(missing_ok=True)
                        removed += 1
                    manifest.pop(key, None)
            self._save_manifest(manifest)
        return removed
