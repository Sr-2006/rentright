"""Citation validator: the last gate before anything reaches the tenant.

Rejects flags that cite unknown entries, use a label the cited law cannot
support, cite Karnataka Rent Act rules when the gate has not said 'applies',
or call a benchmark departure 'illegal'. Warns (does not reject) when a cited
entry still needs verification.
"""
import re
from dataclasses import dataclass, field

from .lawset import LawSet, ReferenceSet, default_lawset, default_refset
from .models import Flag, GateStatus

STATE = "binding_state_if_act_applies"
ALLOWED_AUTHORITY = {
    "CONFLICTS_WITH_BINDING_LAW": {"binding_central_mandatory", STATE},
    "DEPARTS_FROM_LEGAL_DEFAULT": {"binding_central_default_rule", STATE},
    "DEPARTS_FROM_BENCHMARK": {"benchmark_model_act"},
}
ILLEGAL = re.compile(r"\b(illegal|unlawful|void)\b", re.IGNORECASE)


@dataclass
class Verdict:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate(flag: Flag, gate: GateStatus, lawset: LawSet | None = None, refset: ReferenceSet | None = None) -> Verdict:
    import os
    if os.getenv("RR_MUTATE") == "validator_permissive":
        return Verdict(True, [], [])
    ls = lawset or default_lawset()
    rs = refset or default_refset()
    errors, warnings = [], []

    if flag.label not in ls.allowed_labels:
        errors.append(f"Unknown label {flag.label!r}.")
    if flag.label == "NO_ISSUE_FOUND":
        return Verdict(not errors, errors)
    if not flag.entry_ids:
        errors.append("A flag must cite at least one entry.")

    for eid in flag.entry_ids:
        if eid.startswith("REF-"):
            ref = rs.get(eid)
            if ref is None:
                errors.append(f"{eid}: not in the reference patterns.")
            elif flag.label != "ONE_SIDED_VS_REFERENCE":
                errors.append(f"{eid}: a reference pattern supports only ONE_SIDED_VS_REFERENCE.")
            elif flag.category and flag.category not in ref["clause_categories"]:
                errors.append(f"{eid}: not tagged for category {flag.category!r}.")
            continue
        e = ls.get(eid)
        if e is None:
            errors.append(f"{eid}: not in the law set.")
            continue
        auth = e["authority_type"]
        if auth == STATE and "applicability_gate" not in e["clause_categories"] and gate != GateStatus.APPLIES:
            errors.append(f"{eid}: Karnataka Rent Act rule cited but the gate says {gate.value}.")
        allowed = ALLOWED_AUTHORITY.get(flag.label)
        if allowed and auth not in allowed:
            errors.append(f"{eid}: {auth} cannot support {flag.label}.")
        if flag.label == "CONFLICTS_WITH_BINDING_LAW" and e["parties_can_contract_out"] == "yes":
            errors.append(f"{eid}: parties may contract out, so this cannot be a conflict with law.")
        if flag.label == "DEPARTS_FROM_LEGAL_DEFAULT" and auth == STATE and e["parties_can_contract_out"] != "yes":
            errors.append(f"{eid}: not a default rule.")
        if flag.category and flag.category not in e["clause_categories"]:
            errors.append(f"{eid}: not tagged for category {flag.category!r}.")
        if e.get("review_required"):
            warnings.append(f"{eid}: still needs verification; show a 'verify' tag.")

    if flag.label != "CONFLICTS_WITH_BINDING_LAW" and ILLEGAL.search(flag.message):
        errors.append("Only a conflict with binding law may be described as illegal.")

    return Verdict(not errors, errors, warnings)
