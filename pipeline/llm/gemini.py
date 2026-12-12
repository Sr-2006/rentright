"""Optional cloud provider. Only used when LLM_PROVIDER=gemini. Imported lazily."""
from .base import BaseLLM, LLMUnavailable, TransientError


class GeminiClient(BaseLLM):
    provider = "gemini"

    def __init__(self, model: str, api_key: str, **kw):
        if not (model and api_key):
            raise LLMUnavailable("Set GEMINI_API_KEY and GEMINI_MODEL in .env to use Gemini.")
        try:
            from google import genai  # type: ignore
            from google.genai import types  # type: ignore
        except ImportError as e:
            raise LLMUnavailable("Install the optional extra: pip install google-genai") from e
        super().__init__(model, **kw)
        self._types = types
        self._client = genai.Client(api_key=api_key)

    def _complete(self, system: str, user: str, schema: dict) -> str:
        cfg = self._types.GenerateContentConfig(system_instruction=system, temperature=0,
                                                response_mime_type="application/json",
                                                response_json_schema=schema)
        try:
            resp = self._client.models.generate_content(model=self.model, contents=user, config=cfg)
        except Exception as e:  # SDK raises its own error classes
            msg = str(e)
            if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "503" in msg:
                raise TransientError(msg[:200]) from e
            raise LLMUnavailable(msg[:300]) from e
        return resp.text or ""
