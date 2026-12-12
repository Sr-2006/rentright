"""Deterministic money view ("What this will cost me", WP-22)."""
import math
import re
from dataclasses import dataclass

from i18n.languages import get as get_language

from .models import Terms
from .report import MONEY_NOTE, MoneyLine
from .splitter import Clause

_FORFEIT_RE = re.compile(r"\bforfeit\w*\b", re.IGNORECASE)


@dataclass(frozen=True)
class MoneyView:
    lines: list[MoneyLine]
    note: str = MONEY_NOTE


def format_inr(amount: float | None, lang: str = "en") -> str:
    """Format an amount with Indian digit grouping (2,75,000) and language script digits."""
    if amount is None:
        return "not stated"
    n = round(float(amount))
    sign = "-" if n < 0 else ""
    s = str(abs(n))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.append(head[-2:])
            head = head[:-2]
        if head:
            parts.append(head)
        grouped = ",".join(reversed(parts)) + "," + tail
    else:
        grouped = s
    out = f"{sign}₹{grouped}"
    spec = get_language(lang)
    if spec.digits and len(spec.digits) == 10:
        table = str.maketrans("0123456789", spec.digits)
        out = out.translate(table)
    return out


def _clean_num(val: float | None) -> float | None:
    if val is None:
        return None
    f = float(val)
    if not math.isfinite(f) or f < 0:
        return None
    return f


def money_at_stake_for_flag(entry_ids: list[str], terms: Terms) -> float | None:
    """Estimate money at stake from confirmed Terms for priority ranking (WP-16 / WP-22)."""
    rent = _clean_num(terms.monthly_rent)
    dep = _clean_num(terms.deposit)
    ids = set(entry_ids)

    if ids & {"MTA-11-1", "KRA-GAP-DEPOSIT", "MTA-11-2"}:
        if dep is not None and rent is not None and dep > 2 * rent:
            return round(dep - 2 * rent)
        return round(dep) if dep is not None else None
    if "CA-74" in ids:
        if dep is not None:
            return round(dep)
        if rent is not None and terms.lock_in_months:
            return round(rent * terms.lock_in_months)
    if ids & {"TPA-108m", "KRA-47-48-wear"} and terms.exit_fixed_charge:
        return round(float(terms.exit_fixed_charge))
    if "TPA-106" in ids and rent is not None and terms.tenant_notice_days:
        l_days = terms.landlord_notice_days or 0
        diff = abs(terms.tenant_notice_days - l_days)
        days = diff if diff > 0 else terms.tenant_notice_days
        return float(round(rent * days / 30))
    if "KRA-16" in ids and rent is not None and terms.late_fee_annual_pct:
        return float(round(rent * terms.late_fee_annual_pct / 1200))
    if "KRA-R20" in ids and terms.brokerage:
        return float(round(terms.brokerage))
    if "TPA-116-MTA-23" in ids and rent is not None and terms.holdover_rent_multiple:
        return float(round(rent * terms.holdover_rent_multiple))
    if ids & {"KRA-9-10", "MTA-9"} and rent is not None and terms.escalation_pct:
        return float(round(rent * 12 * terms.escalation_pct / 100))
    return None


def build_money_view(
    terms: Terms,
    clauses: list[Clause] | None = None,
    sources: dict[str, int] | None = None,
    confidence: dict[str, str] | None = None,
) -> MoneyView:
    """Compute pure cost lines from confirmed Terms. Show lines only when their inputs exist."""
    src = sources or {}
    conf = confidence or {}
    lines: list[MoneyLine] = []

    rent = _clean_num(terms.monthly_rent)
    dep = _clean_num(terms.deposit)
    brok = _clean_num(terms.brokerage)
    term_m = terms.term_months if (terms.term_months is not None and terms.term_months > 0) else None
    lock_m = terms.lock_in_months if (terms.lock_in_months is not None and terms.lock_in_months > 0) else None
    esc = _clean_num(terms.escalation_pct)
    notice_d = terms.tenant_notice_days if (terms.tenant_notice_days is not None and terms.tenant_notice_days > 0) else None
    hold_x = _clean_num(terms.holdover_rent_multiple)
    late_pct = _clean_num(terms.late_fee_annual_pct)
    exit_fixed = _clean_num(terms.exit_fixed_charge)

    # 1. Cash needed before you move in
    if rent is not None and dep is not None:
        upfront = dep + rent + (brok or 0.0)
        parts = [str(round(dep)), str(round(rent))]
        if brok and brok > 0:
            parts.append(str(round(brok)))
        lines.append(MoneyLine(
            key="cash_before_move_in",
            label="Cash needed before you move in",
            amount=float(round(upfront)),
            formula=" + ".join(parts),
            note="Deposit plus first month's rent" + (" plus brokerage" if brok and brok > 0 else ""),
            source_clause=src.get("deposit") or src.get("rent"),
            confidence=conf.get("deposit", "confirmed"),
        ))

    # 2. Deposit in months of rent
    if dep is not None and rent is not None and rent > 0:
        dep_months = round(dep / rent, 2)
        lines.append(MoneyLine(
            key="deposit_months",
            label="Security deposit in months of rent",
            amount=dep_months,
            unit="months",
            formula=f"{round(dep)} / {round(rent)}",
            source_clause=src.get("deposit"),
            confidence=conf.get("deposit", "confirmed"),
        ))

    # 3. Rent over the agreement term
    if rent is not None and term_m is not None:
        total_term = round(rent * term_m)
        lines.append(MoneyLine(
            key="rent_over_term",
            label=f"Total rent over {term_m} months",
            amount=float(total_term),
            formula=f"{round(rent)} * {term_m}",
            source_clause=src.get("rent") or src.get("term"),
            confidence=conf.get("monthly_rent", "confirmed"),
        ))

    # 4. Rent schedule with annual escalation (compounded annually, rounded to rupee)
    if rent is not None and esc is not None:
        years = max(2, math.ceil(term_m / 12)) if term_m else 2
        schedule: list[dict[str, float | int]] = []
        for yr in range(years):
            m_rent = round(rent * ((1.0 + esc / 100.0) ** yr))
            schedule.append({"year": yr + 1, "monthly_rent": m_rent})
        lines.append(MoneyLine(
            key="rent_schedule",
            label=f"Yearly monthly rent with {esc:g}% annual increase",
            amount=float(schedule[-1]["monthly_rent"]),
            formula=f"round({round(rent)} * (1 + {esc} / 100) ** {years - 1})",
            note="Rounded to the nearest rupee for each year",
            source_clause=src.get("escalation"),
            confidence=conf.get("escalation_pct", "confirmed"),
            yearly_schedule=schedule,
        ))

    # 5. Locked-in commitment
    if rent is not None and lock_m is not None:
        lines.append(MoneyLine(
            key="lock_in_commitment",
            label=f"Rent across {lock_m}-month lock-in period",
            amount=float(round(rent * lock_m)),
            formula=f"{round(rent)} * {lock_m}",
            source_clause=src.get("lock_in"),
            confidence=conf.get("lock_in_months", "confirmed"),
        ))

    # 6a. Early-exit scenario: forfeiture clause (only if clause mentions forfeit)
    forfeit_clause = next(
        (c.index for c in (clauses or []) if _FORFEIT_RE.search(c.text)),
        None,
    )
    if forfeit_clause is not None and dep is not None and dep > 0:
        lines.append(MoneyLine(
            key="early_exit_forfeiture",
            label="Deposit stated as forfeited on early exit",
            amount=float(round(dep)),
            formula=str(round(dep)),
            note="The agreement says this much is lost.",
            source_clause=forfeit_clause,
            confidence="clause",
        ))

    # 6b. Early-exit scenario: full missing notice shortfall
    if rent is not None and notice_d is not None:
        shortfall = round(rent * notice_d / 30)
        lines.append(MoneyLine(
            key="notice_shortfall",
            label=f"Rent in place of {notice_d} days notice",
            amount=float(shortfall),
            formula=f"round({round(rent)} * {notice_d} / 30)",
            source_clause=src.get("notice"),
            confidence=conf.get("tenant_notice_days", "confirmed"),
        ))

    # 6c. Early-exit / overstay scenario: holdover rent per month
    if rent is not None and hold_x is not None and hold_x > 0:
        hold_amt = round(rent * hold_x)
        lines.append(MoneyLine(
            key="holdover_monthly",
            label=f"Monthly charge if staying past end ({hold_x:g}x rent)",
            amount=float(hold_amt),
            formula=f"round({round(rent)} * {hold_x})",
            source_clause=src.get("holdover"),
            confidence=conf.get("holdover_rent_multiple", "confirmed"),
        ))

    # 7. Late fee for one late month
    if rent is not None and late_pct is not None and late_pct > 0:
        late_amt = round(rent * late_pct / 1200)
        lines.append(MoneyLine(
            key="late_fee_one_month",
            label="Late fee for one month delayed rent",
            amount=float(late_amt),
            formula=f"round({round(rent)} * {late_pct} / 1200)",
            source_clause=src.get("late_fee"),
            confidence=conf.get("late_fee_annual_pct", "confirmed"),
        ))

    # 8. Fixed exit / painting deduction
    if exit_fixed is not None and exit_fixed > 0:
        lines.append(MoneyLine(
            key="exit_fixed_charge",
            label="Stated painting or exit deduction",
            amount=float(round(exit_fixed)),
            formula=str(round(exit_fixed)),
            source_clause=src.get("exit_fixed_charge"),
            confidence=conf.get("exit_fixed_charge", "confirmed"),
        ))

    return MoneyView(lines=lines)
