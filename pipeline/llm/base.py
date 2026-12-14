"""Base client: structured JSON output, schema validation, retry, cache, masking guard."""
import json
import logging
import os
import threading
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from ..masking import find_personal_data
from ..runtime import check_stop
from .cache import DiskCache

log = logging.getLogger("rentright.llm")
M = TypeVar("M", bound=BaseModel)


class LLMError(Exception):
    pass


class LLMUnavailable(LLMError):
    """The provider cannot be reached or the model is not installed."""


class UnmaskedInputError(LLMError):
    """Refused: the text still contains personal data."""


class NeedsManualReview(LLMError):
    """The model did not return valid output after a retry."""


class TransientError(LLMError):
    """Rate limit or timeout; worth retrying."""


class BaseLLM:
    provider = "base"

    def __init__(self, model: str, cache: DiskCache | None = None, timeout_s: float = 60,
                 retry_budget_s: float | None = None):
        self.model = model
        self.cache = cache
        self.timeout_s = timeout_s
        self.retry_budget_s = float(os.getenv("LLM_RETRY_BUDGET_S", "90")) if retry_budget_s is None else retry_budget_s
        self.calls = 0
        self.seconds = 0.0
        self._prompt_ctx = threading.local()

    # Subclasses implement this: return the model's raw text answer.
    def _complete(self, system: str, user: str, schema: dict) -> str:
        raise NotImplementedError

    def generate_json(self, prompt_id: str, prompt_version: str, system: str, user: str,
                      schema: type[M]) -> M:
        found = find_personal_data(user)
        if found:
            log.warning("refusing unmasked input to %s: kinds=%s", self.provider, ",".join(found))
            raise UnmaskedInputError(
                f"Personal details ({', '.join(found)}) could not be hidden safely, so the check was stopped."
            )
        json_schema = schema.model_json_schema()
        system_full = (system.rstrip() + "\n\nReply with JSON only, matching this JSON schema:\n"
                       + json.dumps(json_schema, ensure_ascii=False))
        key = None
        if self.cache:
            key = self.cache.key(self.provider, self.model, prompt_id, prompt_version, user)
            hit = self.cache.get(key)
            if hit is not None:
                try:
                    return schema.model_validate_json(hit)
                except ValidationError:
                    pass
        last_err: Exception | None = None
        prompt = user
        self._prompt_ctx.prompt_id = prompt_id
        try:
            for attempt in range(2):
                found_prompt = find_personal_data(prompt)
                if found_prompt:
                    log.warning("refusing unmasked prompt to %s: kinds=%s", self.provider, ",".join(found_prompt))
                    raise UnmaskedInputError(
                        f"Personal details ({', '.join(found_prompt)}) could not be hidden safely, so the check was stopped."
                    )
                raw = self._call_with_backoff(system_full, prompt, json_schema)
                try:
                    result = schema.model_validate_json(_strip_fences(raw))
                except (ValidationError, ValueError) as e:
                    last_err = e
                    log.warning("%s: invalid output on attempt %d: %s", prompt_id, attempt + 1, str(e)[:200])
                    prompt = (user + "\n\nYour previous answer was not valid JSON for the schema. "
                              "Reply again with JSON only.")
                    continue
                if self.cache and key:
                    self.cache.put(key, result.model_dump_json())
                return result
        finally:
            self._prompt_ctx.prompt_id = None
        raise NeedsManualReview(f"{prompt_id}: {last_err}")

    def _call_with_backoff(self, system: str, user: str, schema: dict) -> str:
        delay = 2.0
        budget_start = time.monotonic()
        for attempt in range(3):
            check_stop()
            t0 = time.monotonic()
            try:
                out = self._complete(system, user, schema)
                return out
            except TransientError as e:
                elapsed_budget = time.monotonic() - budget_start
                if attempt == 2 or elapsed_budget + delay >= self.retry_budget_s:
                    raise LLMUnavailable(str(e)) from e
                log.warning("transient error, retrying in %.0fs: %s", delay, e)
                end_sleep = time.monotonic() + delay
                while time.monotonic() < end_sleep:
                    check_stop()
                    time.sleep(min(0.25, max(0.01, end_sleep - time.monotonic())))
                delay *= 2
            finally:
                dt = time.monotonic() - t0
                self.calls += 1
                self.seconds += dt
                log.info("%s call %.1fs", self.provider, dt)
        raise LLMUnavailable("unreachable")


def _strip_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    return t.strip()
