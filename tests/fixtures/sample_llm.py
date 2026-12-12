"""Exact canned model answers for sample_agreement.txt (Phase 2 acceptance test)."""
import re

CATS = {1: "registration_duration", 2: "rent_and_charges", 3: "security_deposit", 4: "rent_and_charges",
        5: "maintenance_repairs", 6: "damage_wear_and_tear", 7: "lock_in_termination", 8: "lock_in_termination",
        9: "landlord_entry", 10: "eviction_default", 11: "eviction_default", 12: "other", 13: "rent_and_charges",
        14: "lock_in_termination", 15: "other", 16: "other", 17: "other"}

TERMS = {"monthly_rent": 25000, "rent_clause": 2, "deposit": 250000, "deposit_clause": 3, "term_months": 11,
         "term_clause": 1, "start_date": "2026-06-01", "end_date": None, "registered": None,
         "tenant_notice_days": 60, "landlord_notice_days": 30, "notice_clause": 8, "lock_in_months": 6,
         "lock_in_clause": 7, "late_fee_value": 2, "late_fee_unit": "percent_per_month", "late_fee_clause": 4,
         "brokerage": None, "holdover_rent_multiple": 2, "holdover_clause": 14, "escalation_pct": 5,
         "escalation_clause": 13, "renewal": "by_mutual_consent", "renewal_notice_days": None, "renewal_clause": 13,
         "tenant_repair_items": ["structural", "wiring", "plumbing_pipes"], "repair_clause": 5}

JUDGE = {
    6: ("DEPARTS_FROM_LEGAL_DEFAULT", ["TPA-108m"], "You must repaint at your own cost when leaving, even for normal wear.",
        "painting charges of Rs. 25,000/- shall be deducted from the security deposit"),
    7: ("CONFLICTS_WITH_BINDING_LAW", ["CA-74"], "Your whole deposit is lost if you leave during the lock-in.",
        "the entire security deposit shall stand forfeited"),
    9: ("DEPARTS_FROM_BENCHMARK", ["MTA-17"], "The landlord can enter at any time without telling you.",
        "at any time without prior notice"),
    10: ("DEPARTS_FROM_LEGAL_DEFAULT", ["TPA-111-114A"], "The landlord can take the house back without notice.",
         "take possession of the schedule premises without prior notice"),
    11: ("DEPARTS_FROM_BENCHMARK", ["MTA-20"], "The landlord can cut your electricity and water in a dispute.",
         "disconnect the electricity and water supply"),
    15: ("ONE_SIDED_VS_REFERENCE", ["REF-LIABILITY-WAIVER"], "The landlord is not responsible for any loss to your things.",
         "shall not be responsible for any loss or damage"),
    16: ("ONE_SIDED_VS_REFERENCE", ["REF-UNILATERAL-CHANGE"], "The landlord can change charges whenever he wants.",
         "may revise the maintenance charges from time to time at his sole discretion"),
    17: ("ONE_SIDED_VS_REFERENCE", ["REF-DISPUTE-FORUM"], "Only an arbitrator the landlord picks decides disputes.",
         "sole arbitrator appointed by the Lessor"),
}


def responder(prompt_id: str, user: str) -> dict:
    if prompt_id == "categorise":
        idx = [int(i) for i in re.findall(r"^\[(\d+)\]", user, re.M)]
        return {"items": [{"clause": i, "category": CATS.get(i, "other")} for i in idx]}
    if prompt_id == "extract_terms":
        return TERMS
    if prompt_id == "judge":
        i = int(re.search(r"^Clause (\d+) \(category", user, re.M).group(1))
        if i in JUDGE:
            label, ids, reason, ev = JUDGE[i]
            return {"label": label, "entry_ids": ids, "reason": reason, "evidence": ev}
        return {"label": "NO_ISSUE_FOUND", "entry_ids": [], "reason": "", "evidence": ""}
    if prompt_id == "explain":
        return {"what_it_says": "This clause works against you.",
                "why_it_matters": "The provision sets a fairer default.",
                "ask": "Can we change this clause before signing?"}
    raise KeyError(prompt_id)
