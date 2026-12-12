"""LLM layer: one interface, local by default (Ollama), switchable by .env."""
from .base import (BaseLLM, LLMError, LLMUnavailable, NeedsManualReview,  # noqa: F401
                   TransientError, UnmaskedInputError)
from .factory import get_client  # noqa: F401
