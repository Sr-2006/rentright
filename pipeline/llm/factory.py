"""Build the configured client from environment variables (.env)."""
import os
from pathlib import Path

from .base import BaseLLM, LLMUnavailable
from .cache import DiskCache

ROOT = Path(__file__).resolve().parents[2]


def strict_local_enabled() -> bool:
    return os.getenv("RENTRIGHT_STRICT_LOCAL", "1").strip() != "0"


def get_client(provider: str | None = None) -> BaseLLM:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    provider = (provider or os.getenv("LLM_PROVIDER", "ollama")).lower()
    cache_env = os.getenv("LLM_CACHE", "off").strip().lower()
    if os.getenv("RR_MUTATE") == "cache_forced_on":
        cache_env = "on"
    cache = DiskCache(ROOT / ".cache" / "llm") if cache_env in ("on", "1", "true", "yes") else None
    timeout = float(os.getenv("LLM_TIMEOUT_S", "60"))
    if provider == "ollama":
        from .ollama import OllamaClient
        return OllamaClient(os.getenv("OLLAMA_MODEL", ""), os.getenv("OLLAMA_URL", "http://localhost:11434"),
                            int(os.getenv("OLLAMA_NUM_CTX", "8192")), cache=cache, timeout_s=timeout)
    if provider == "gemini":
        if strict_local_enabled():
            raise LLMUnavailable(
                "RENTRIGHT_STRICT_LOCAL=1 refuses cloud LLM_PROVIDER=gemini. "
                "Set RENTRIGHT_STRICT_LOCAL=0 in .env to opt in."
            )
        from .gemini import GeminiClient
        return GeminiClient(os.getenv("GEMINI_MODEL", ""), os.getenv("GEMINI_API_KEY", ""), cache=cache,
                            timeout_s=timeout)
    if provider == "fake":
        from ..demo import demo_responder
        from .fake import FakeLLM
        return FakeLLM(demo_responder, cache=None)
    if provider == "cassette":
        from .cassette import CassetteLLM
        return CassetteLLM()
    raise LLMUnavailable(f"Unknown LLM_PROVIDER {provider!r}; use ollama, gemini, cassette or fake")
