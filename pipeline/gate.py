"""Applicability gate: does the Karnataka Rent Act govern these premises?

Deterministic. Every reason cites a KRA-2-* entry. When the facts are not
enough to decide, the answer is UNCERTAIN, never a guess.
"""
from .models import GateInput, GateResult, GateStatus

EXCLUDED_LANDLORDS = {
    "government", "local_authority", "religious_or_charitable",
    "wakf", "cooperative_society", "market_committee",
}
PART_A_CEILING = 3500   # Rs/month, s.2(3)(e)(i)
OTHER_CEILING = 2000    # Rs/month, s.2(3)(e)(ii)
# Standard rent is computed from construction cost, not the agreed rent, so the
# agreed rent only settles the question when it is far above the ceiling.
CLEAR_MARGIN = 3


def evaluate(g: GateInput) -> GateResult:
    import os
    if os.getenv("RR_MUTATE") == "gate_forced_applies":
        return GateResult(GateStatus.APPLIES, [_notification_note()])
    out: list[tuple[GateStatus, str, str]] = []

    if g.landlord_type in EXCLUDED_LANDLORDS:
        out.append((GateStatus.DOES_NOT_APPLY, "KRA-2-3a-d",
                    "The landlord is a body the Act excludes."))

    if g.use != "residential":
        small_shop = g.use == "commercial" and g.plinth_area_sqm is not None and g.plinth_area_sqm <= 14
        if not small_shop:
            out.append((GateStatus.DOES_NOT_APPLY, "KRA-2-3g",
                        "The Act does not cover non-residential premises (except shops of 14 sq m or less)."))

    if g.completion_year is None:
        out.append((GateStatus.UNCERTAIN, "KRA-2-3f",
                    "Building age not given; buildings under 15 years old are excluded."))
    elif g.current_year - g.completion_year < 15:
        out.append((GateStatus.DOES_NOT_APPLY, "KRA-2-3f",
                    f"Building completed about {g.completion_year}, under 15 years ago."))

    if g.area == "bengaluru":
        out.append((GateStatus.UNCERTAIN, "KRA-2-1",
                    "Not confirmed whether Bengaluru's new city corporations are a First Schedule Part A area."))
        ceiling = PART_A_CEILING  # the higher ceiling, so the check stays conservative
    elif g.area == "other_corporation":
        ceiling = PART_A_CEILING
    elif g.area == "city_municipal_council":
        ceiling = OTHER_CEILING
    else:
        out.append((GateStatus.DOES_NOT_APPLY, "KRA-2-1",
                    "The premises are not in an area listed in the First Schedule."))
        ceiling = OTHER_CEILING

    if g.monthly_rent is None:
        out.append((GateStatus.UNCERTAIN, "KRA-2-3e", "Monthly rent not known."))
    elif g.monthly_rent > CLEAR_MARGIN * ceiling:
        out.append((GateStatus.LIKELY_NOT, "KRA-2-3e",
                    f"Rent of Rs {g.monthly_rent:,.0f} is far above the Rs {ceiling:,} standard-rent ceiling."))
    else:
        out.append((GateStatus.UNCERTAIN, "KRA-2-3e",
                    "Rent is near the ceiling; standard rent must be computed from construction cost to decide."))

    for status in (GateStatus.DOES_NOT_APPLY, GateStatus.LIKELY_NOT, GateStatus.UNCERTAIN):
        hits = [(eid, why) for s, eid, why in out if s == status]
        if hits:
            return GateResult(status, hits + [_notification_note()])
    return GateResult(GateStatus.APPLIES, [_notification_note()])


def _notification_note() -> tuple[str, str]:
    return ("KRA-2-3h", "Government exemption notifications were not checked.")
