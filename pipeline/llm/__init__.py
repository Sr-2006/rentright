"""LLM layer: one interface, local by default (Ollama), switchable by .env."""
from .base import BaseLLM, LLMError, LLMUnavailable, NeedsManualReview, TransientError, UnmaskedInputError  # noqa: F401
from .cassette import CassetteLLM  # noqa: F401
from .factory import get_client  # noqa: F401
