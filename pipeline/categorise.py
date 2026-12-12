"""Assign each clause one of the 8 law-set categories, or 'other'."""
import logging
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel

from . import prompts
from .llm import NeedsManualReview
from .runtime import check_stop
from .splitter import Clause, format_clauses

log = logging.getLogger("rentright.categorise")

CATEGORIES = ("registration_duration", "security_deposit", "damage_wear_and_tear", "maintenance_repairs",
              "rent_and_charges", "lock_in_termination", "eviction_default", "landlord_entry", "other")
Category = Literal["registration_duration", "security_deposit", "damage_wear_and_tear", "maintenance_repairs",
                   "rent_and_charges", "lock_in_termination", "eviction_default", "landlord_entry", "other"]
BATCH = 8


class Item(BaseModel):
    clause: int
    category: Category


class CategoriseOut(BaseModel):
    items: list[Item]


def categorise(
    clauses: list[Clause],
    llm,
    on_batch: Callable[[int, int], None] | None = None,
) -> list[int]:
    """Set clause.category in place. Returns indexes that need manual review."""
    review: list[int] = []
    todo = [c for c in clauses if c.kind == "clause"]
    for c in clauses:
        c.category = "other"
    total_batches = max(1, (len(todo) + BATCH - 1) // BATCH) if todo else 0
    for batch_idx, i in enumerate(range(0, len(todo), BATCH), 1):
        check_stop()
        batch = todo[i:i + BATCH]
        version, system, user = prompts.render("categorise", clauses=format_clauses(batch))
        try:
            out = llm.generate_json("categorise", version, system, user, CategoriseOut)
        except NeedsManualReview as e:
            log.warning("categorisation failed for a batch: %s", e)
            review += [c.index for c in batch]
            if on_batch:
                on_batch(batch_idx, total_batches)
            continue
        got = {it.clause: it.category for it in out.items}
        for c in batch:
            c.category = got.get(c.index, "other")
        if on_batch:
            on_batch(batch_idx, total_batches)
    return review
