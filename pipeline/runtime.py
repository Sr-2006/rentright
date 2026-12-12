"""Cooperative cancellation, timeout watchdog, and progress helpers for pipeline runs."""
import contextvars
from collections.abc import Callable


class JobCancelled(Exception):
    """Raised at pipeline checkpoints when the user cancels a running job."""


class JobTimeout(Exception):
    """Raised at pipeline checkpoints when a job exceeds its time budget."""


STOP_CHECK: contextvars.ContextVar[Callable[[], str | None] | None] = contextvars.ContextVar(
    "rentright_stop_check", default=None
)


def check_stop(fn: Callable[[], str | None] | None = None) -> None:
    """Raise JobCancelled or JobTimeout if the active job should stop."""
    checker = fn or STOP_CHECK.get()
    if checker is None:
        return
    reason = checker()
    if reason == "cancelled":
        raise JobCancelled("Check was cancelled.")
    if reason == "job_timeout":
        raise JobTimeout("Check timed out.")
