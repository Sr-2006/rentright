"""Deterministic rule checks on extracted key terms. No LLM involved.

Each check returns Flags that cite entries from the law set. Checks that rest on
Karnataka Rent Act provisions only fire when the gate says the Act applies.
"""
from .models import Flag, GateStatus, Terms

PART_A_ITEMS = {"structural", "wiring", "plumbing_pipes", "periodic_painting"}  # Fifth Schedule Part A


def run_all(t: Terms, gate: GateStatus) -> list[Flag]:
    flags: list[Flag] = []
    for check in (deposit, registration, notice_asymmetry, late_fee, brokerage, repair_split, holdover):
        flags.extend(check(t, gate))
    return flags


def deposit(t: Terms, gate: GateStatus) -> list[Flag]:
    if not (t.deposit and t.monthly_rent):
        return []
    months = t.deposit / t.monthly_rent
    if months > 2:
        return [Flag("DEPARTS_FROM_BENCHMARK", ["MTA-11-1"],
                     f"Deposit is {months:.1f} months' rent, above the model law's 2-month benchmark. "
                     "Common in Bengaluru and negotiable.", "security_deposit")]
    return []


def registration(t: Terms, gate: GateStatus) -> list[Flag]:
    if t.term_months is not None and t.term_months > 12 and t.registered is not True:
        detail = "no registration is mentioned" if t.registered is None else "it is not registered"
        return [Flag("CONFLICTS_WITH_BINDING_LAW", ["TPA-107", "RA-17-49"],
                     f"The lease runs {t.term_months} months but {detail}. Leases over one year must be registered.",
                     "registration_duration")]
    return []


def notice_asymmetry(t: Terms, gate: GateStatus) -> list[Flag]:
    tn, ln = t.tenant_notice_days, t.landlord_notice_days
    if tn is not None and ln is not None and tn > ln:
        return [Flag("ONE_SIDED_VS_REFERENCE", ["TPA-106"],
                     f"You must give {tn} days' notice to leave, but the landlord gives only {ln}.",
                     "lock_in_termination")]
    if tn is not None and ln is None:
        return [Flag("ONE_SIDED_VS_REFERENCE", ["TPA-106"],
                     f"You must give {tn} days' notice, but no notice period is set for the landlord.",
                     "lock_in_termination")]
    return []


def late_fee(t: Terms, gate: GateStatus) -> list[Flag]:
    if gate == GateStatus.APPLIES and t.late_fee_annual_pct is not None and t.late_fee_annual_pct > 12:
        return [Flag("CONFLICTS_WITH_BINDING_LAW", ["KRA-16"],
                     f"Late-payment charge works out to {t.late_fee_annual_pct:g}% a year; the Act sets 12% simple interest.",
                     "rent_and_charges")]
    return []


def brokerage(t: Terms, gate: GateStatus) -> list[Flag]:
    if gate == GateStatus.APPLIES and t.brokerage and t.monthly_rent and t.brokerage > 0.5 * t.monthly_rent:
        return [Flag("CONFLICTS_WITH_BINDING_LAW", ["KRA-R20"],
                     f"Brokerage of Rs {t.brokerage:,.0f} exceeds half a month's rent.", "rent_and_charges")]
    return []


def repair_split(t: Terms, gate: GateStatus) -> list[Flag]:
    shifted = sorted(PART_A_ITEMS & set(t.tenant_repair_items))
    if not shifted:
        return []
    entry = "KRA-47" if gate == GateStatus.APPLIES else "MTA-15-2-6"
    return [Flag("ONE_SIDED_VS_REFERENCE", [entry],
                 "Major repairs normally handled by the landlord are put on you: " + ", ".join(shifted).replace("_", " ") + ".",
                 "maintenance_repairs")]


def holdover(t: Terms, gate: GateStatus) -> list[Flag]:
    if t.holdover_rent_multiple is not None and t.holdover_rent_multiple > 4:
        return [Flag("ONE_SIDED_VS_REFERENCE", ["TPA-116-MTA-23"],
                     f"Staying past the end date costs {t.holdover_rent_multiple:g}x rent; the model law suggests 2x to 4x.",
                     "lock_in_termination")]
    return []
