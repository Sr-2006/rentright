"""Offline cassette replay client for recorded model prompts & responses (WP-30)."""
import hashlib
import json
from pathlib import Path

from ..masking import find_personal_data
from .base import BaseLLM, LLMUnavailable, UnmaskedInputError

DEFAULT_CASSETTE_DIR = Path(__file__).resolve().parents[2] / "tests" / "cassettes"


def cassette_key(prompt_id: str, prompt_version: str, user: str) -> str:
    payload = f"{prompt_id}\0{prompt_version}\0{user}".encode()
    return hashlib.sha256(payload).hexdigest()[:24]


def save_cassette_entry(
    cassette_dir: Path | str,
    *,
    prompt_id: str,
    prompt_version: str,
    user: str,
    response: dict | str,
    model: str,
    provider: str,
    source: str = "recorded",
) -> Path:
    """Persist one prompt-and-response pair after verifying zero PII leaks."""
    found = find_personal_data(user)
    if found:
        raise UnmaskedInputError(f"Refused unmasked cassette user input: {', '.join(found)}")
    resp_text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
    found_resp = find_personal_data(resp_text)
    if found_resp:
        raise UnmaskedInputError(f"Refused unmasked cassette response: {', '.join(found_resp)}")

    cdir = Path(cassette_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    key = cassette_key(prompt_id, prompt_version, user)
    safe_ver = prompt_version.replace(".", "_")
    path = cdir / f"{prompt_id}__{safe_ver}__{key[:16]}.json"
    record = {
        "key": key,
        "prompt_id": prompt_id,
        "prompt_version": prompt_version,
        "provider": provider,
        "model": model,
        "source": source,
        "user": user,
        "response": json.loads(resp_text) if isinstance(response, str) else response,
    }
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


class CassetteLLM(BaseLLM):
    """Replays pre-recorded JSON outputs keyed by (prompt_id, prompt_version, input_hash)."""

    provider = "cassette"

    def __init__(self, cassette_dir: Path | str | None = None, model: str = "cassette-replay", **kw):
        super().__init__(model, cache=None, **kw)
        self.cassette_dir = Path(cassette_dir or DEFAULT_CASSETTE_DIR)
        self.entries: dict[str, dict] = {}
        self._current_key = ""
        self._load()

    def _load(self) -> None:
        if not self.cassette_dir.exists():
            return
        for p in sorted(self.cassette_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            key = data.get("key") or cassette_key(
                str(data.get("prompt_id", "")),
                str(data.get("prompt_version", "")),
                str(data.get("user", "")),
            )
            self.entries[key] = data

    @property
    def cassette_count(self) -> int:
        return len(self.entries)

    def generate_json(self, prompt_id: str, prompt_version: str, system: str, user: str, schema):
        self._current_key = cassette_key(prompt_id, prompt_version, user)
        return super().generate_json(prompt_id, prompt_version, system, user, schema)

    def _complete(self, system: str, user: str, schema: dict) -> str:
        entry = self.entries.get(self._current_key) if self._current_key else None
        if entry is None:
            entry = next((e for e in self.entries.values() if e.get("user") == user), None)
        if entry is None:
            raise LLMUnavailable(f"No recorded cassette entry for {self._current_key or 'prompt'}.")
        resp = entry["response"]
        return resp if isinstance(resp, str) else json.dumps(resp, ensure_ascii=False)
