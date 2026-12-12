"""Local model through Ollama's HTTP API (default provider). Standard library only."""
import json
import socket
import urllib.error
import urllib.request

from .base import BaseLLM, LLMUnavailable, TransientError


class OllamaClient(BaseLLM):
    provider = "ollama"

    def __init__(self, model: str, url: str = "http://localhost:11434", num_ctx: int = 8192, **kw):
        if not model:
            raise LLMUnavailable("OLLAMA_MODEL is not set in .env. Pull a model first: ollama pull <model>")
        super().__init__(model, **kw)
        self.url = url.rstrip("/")
        self.num_ctx = num_ctx

    def _complete(self, system: str, user: str, schema: dict) -> str:
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "stream": False,
            "format": schema,
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
        }
        req = urllib.request.Request(self.url + "/api/chat", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            if e.code == 404 or "not found" in detail.lower():
                raise LLMUnavailable(f"Model '{self.model}' is not installed. Run: ollama pull {self.model}") from e
            if e.code in (429, 500, 502, 503):
                raise TransientError(f"Ollama HTTP {e.code}: {detail[:200]}") from e
            raise LLMUnavailable(f"Ollama HTTP {e.code}: {detail[:200]}") from e
        except (socket.timeout, TimeoutError) as e:
            raise TransientError(f"Ollama timed out after {self.timeout_s:.0f}s") from e
        except urllib.error.URLError as e:
            raise LLMUnavailable(f"Ollama is not running at {self.url}. Start it with: ollama serve") from e
        return data.get("message", {}).get("content", "")

    def ping(self) -> list[str]:
        """Names of installed models. Raises LLMUnavailable if Ollama is not running."""
        try:
            with urllib.request.urlopen(self.url + "/api/tags", timeout=5) as r:
                return [m["name"] for m in json.loads(r.read().decode("utf-8")).get("models", [])]
        except (urllib.error.URLError, socket.timeout) as e:
            raise LLMUnavailable(f"Ollama is not running at {self.url}. Start it with: ollama serve") from e
