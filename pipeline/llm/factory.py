"""Build the configured client from environment variables (.env)."""
import os
from pathlib import Path

from .base import BaseLLM, LLMUnavailable
from .cache import DiskCache

ROOT = Path(__file__).resolve().parents[2]


def get_client(provider: str | None = None) -> BaseLLM:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    provider = (provider or os.getenv("LLM_PROVIDER", "ollama")).lower()
    cache = None if os.getenv("LLM_CACHE", "on").lower() == "off" else DiskCache(ROOT / ".cache" / "llm")
    timeout = float(os.getenv("LLM_TIMEOUT_S", "120"))
    if provider == "ollama":
        from .ollama import OllamaClient
        return OllamaClient(os.getenv("OLLAMA_MODEL", ""), os.getenv("OLLAMA_URL", "http://localhost:11434"),
                            int(os.getenv("OLLAMA_NUM_CTX", "8192")), cache=cache, timeout_s=timeout)
    if provider == "gemini":
        from .gemini import GeminiClient
        return GeminiClient(os.getenv("GEMINI_MODEL", ""), os.getenv("GEMINI_API_KEY", ""), cache=cache,
                            timeout_s=timeout)
    if provider == "fake":
        from .fake import FakeLLM
        from ..demo import demo_responder
        return FakeLLM(demo_responder, cache=None)
    raise LLMUnavailable(f"Unknown LLM_PROVIDER {provider!r}; use ollama, gemini or fake")
