"""Extract key terms into models.Terms, with range checks and a check that amounts appear in the text."""
import calendar
import logging
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel

from . import prompts
from .llm import NeedsManualReview
from .models import Terms
from .splitter import Clause, format_clauses

log = logging.getLogger("rentright.extract")

RepairItem = Literal["structural", "wiring", "plumbing_pipes", "periodic_painting", "minor"]


class TermsOut(BaseModel):
    monthly_rent: float | None = None
    rent_clause: int | None = None
    deposit: float | None = None
    deposit_clause: int | None = None
    term_months: int | None = None
    term_clause: int | None = None
    start_date: str | None = None
    end_date: str | None = None
    registered: bool | None = None
    tenant_notice_days: int | None = None
    landlord_notice_days: int | None = None
    notice_clause: int | None = None
    lock_in_months: int | None = None
    lock_in_clause: int | None = None
    late_fee_value: float | None = None
    late_fee_unit: Literal["percent_per_month", "percent_per_year", "fixed_per_day", "fixed_per_month",
                           "none"] | None = None
    late_fee_clause: int | None = None
    brokerage: float | None = None
    brokerage_clause: int | None = None
    holdover_rent_multiple: float | None = None
    holdover_clause: int | None = None
    exit_fixed_charge: float | None = None
    exit_fixed_charge_clause: int | None = None
    escalation_pct: float | None = None
    escalation_clause: int | None = None
    renewal: Literal["automatic", "by_mutual_consent", "not_mentioned"] | None = None
    renewal_notice_days: int | None = None
    renewal_clause: int | None = None
    rent_due_day: int | None = None
    rent_due_day_clause: int | None = None
    tenant_repair_items: list[RepairItem] = []
    repair_clause: int | None = None


def _digits(text: str) -> str:
    return re.sub(r"(?<=\d)[,\s](?=\d)", "", text)


def amount_in_text(value: float, text: str) -> bool:
    """True if the amount appears in the text in any common Indian format."""
    return str(int(round(value))) in _digits(text)


def _in_range(v, lo, hi):
    return v if v is not None and lo <= v <= hi else None


def _iso(d: str | None) -> str | None:
    try:
        return date.fromisoformat(d).isoformat() if d else None
    except ValueError:
        return None


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def extract(clauses: list[Clause], llm) -> tuple[Terms, dict[str, int], list[str]]:
    """Returns (terms, field -> clause index, problems)."""
    problems: list[str] = []
    version, system, user = prompts.render("extract_terms", clauses=format_clauses(clauses, 900))
    try:
        o = llm.generate_json("extract_terms", version, system, user, TermsOut)
    except NeedsManualReview as e:
        log.warning("term extraction failed: %s", e)
        return Terms(), {}, ["Key terms could not be read automatically; check them by hand."]

    full = "\n".join(c.text for c in clauses)
    by_index = {c.index: c.text for c in clauses}

    def checked_amount(value, clause_idx, name):
        if value is None:
            return None
        src = by_index.get(clause_idx, full) if clause_idx is not None else full
        if not (amount_in_text(value, src) or amount_in_text(value, full)):
            problems.append(f"The {name} read from the agreement ({value:,.0f}) was not found in its text and was ignored.")
            return None
        return value

    rent = checked_amount(_in_range(o.monthly_rent, 500, 500_000), o.rent_clause, "monthly rent")
    deposit = checked_amount(o.deposit, o.deposit_clause, "deposit")
    if deposit is not None and rent and deposit > 60 * rent:
        deposit = None
    brokerage = checked_amount(o.brokerage, o.brokerage_clause, "brokerage")
    exit_fixed = checked_amount(o.exit_fixed_charge, o.exit_fixed_charge_clause, "exit deduction")
    if exit_fixed is not None and rent and exit_fixed > 60 * rent:
        exit_fixed = None

    late_pct = None
    if o.late_fee_value is not None and o.late_fee_unit not in (None, "none"):
        v = o.late_fee_value
        if o.late_fee_unit == "percent_per_month":
            late_pct = v * 12
        elif o.late_fee_unit == "percent_per_year":
            late_pct = v
        elif rent and o.late_fee_unit == "fixed_per_month":
            late_pct = v / rent * 100 * 12
        elif rent and o.late_fee_unit == "fixed_per_day":
            late_pct = v * 30 / rent * 100 * 12

    start, end = _iso(o.start_date), _iso(o.end_date)
    term = _in_range(o.term_months, 1, 240)
    if start and term and not end:
        from datetime import timedelta
        end = (_add_months(date.fromisoformat(start), term) - timedelta(days=1)).isoformat()

    due_day = _in_range(o.rent_due_day, 1, 31)
    if due_day is not None:
        due_src = by_index.get(o.rent_due_day_clause, full) if o.rent_due_day_clause is not None else full
        if not (re.search(rf"\b{due_day}(?:st|nd|rd|th)?\b", due_src) or re.search(rf"\b{due_day}(?:st|nd|rd|th)?\b", full)):
            due_day = None

    terms = Terms(
        monthly_rent=rent, deposit=deposit, term_months=term, registered=o.registered,
        tenant_notice_days=_in_range(o.tenant_notice_days, 0, 365),
        landlord_notice_days=_in_range(o.landlord_notice_days, 0, 365),
        late_fee_annual_pct=round(late_pct, 2) if late_pct is not None else None,
        brokerage=brokerage, holdover_rent_multiple=_in_range(o.holdover_rent_multiple, 1, 20),
        exit_fixed_charge=exit_fixed,
        tenant_repair_items=[i for i in o.tenant_repair_items if i != "minor"],
        start_date=start, end_date=end, lock_in_months=_in_range(o.lock_in_months, 0, 120),
        escalation_pct=_in_range(o.escalation_pct, 0, 100), renewal=o.renewal,
        renewal_notice_days=_in_range(o.renewal_notice_days, 0, 365),
        rent_due_day=due_day,
    )
    valid = set(by_index)
    sources = {k[:-7]: v for k, v in o.model_dump().items() if k.endswith("_clause") and v in valid}
    return terms, sources, problems
