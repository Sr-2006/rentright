"""Deterministic stand-in for tests and demos. Never touches the network."""
import json
from typing import Callable

from .base import BaseLLM

Responder = Callable[[str, str], dict]


class FakeLLM(BaseLLM):
    provider = "fake"

    def __init__(self, responder: Responder | dict, **kw):
        super().__init__("fake", **kw)
        self.responder = responder
        self.prompts: list[tuple[str, str]] = []
        self._current = ""

    def generate_json(self, prompt_id, prompt_version, system, user, schema):
        self._current = prompt_id
        return super().generate_json(prompt_id, prompt_version, system, user, schema)

    def _complete(self, system: str, user: str, schema: dict) -> str:
        self.prompts.append((self._current, user))
        r = self.responder
        out = r(self._current, user) if callable(r) else r[self._current]
        return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
