"""Keyword-based stand-in for the LLM (LLM_PROVIDER=fake).

Lets the whole app run and be demonstrated without Ollama. It is NOT the real analysis:
it answers each prompt with simple patterns, and its answers still pass through the same
checks (allowed ids, verbatim evidence, validator) as a real model's would.
"""
import re

CAT_RULES = [
    ("landlord_entry", r"\b(enter|inspect|visit)\b.*\b(premises|house|flat)\b|\bat liberty to (enter|inspect)"),
    ("eviction_default", r"\bdefault\b|take possession|evict|disconnect|cut off"),
    ("damage_wear_and_tear", r"\b(repaint\w*|painting|wear and tear|original condition)\b"),
    ("lock_in_termination", r"lock-?in"),
    ("security_deposit", r"\bdeposit\b"),
    ("maintenance_repairs", r"\brepairs?\b|\bmaintenance work\b"),
    ("lock_in_termination", r"lock-?in|notice|terminat|vacat|renew|expiry"),
    ("rent_and_charges", r"\brent\b|charges|late fee|brokerage|electricity bill"),
    ("registration_duration", r"\bperiod of\b|\bmonths? commencing|\bregist"),
]

JUDGE_RULES = [  # (pattern, id, label, reason)
    (r"[^.]*\bforfeit\w*[^.]*", "CA-74", "CONFLICTS_WITH_BINDING_LAW",
     "A fixed amount is lost if you leave early; a court may allow only reasonable compensation."),
    (r"without (any )?prior notice", "MTA-17", "DEPARTS_FROM_BENCHMARK",
     "The landlord can enter without notice."),
    (r"take possession[^.]*without[^.]*", "TPA-111-114A", "DEPARTS_FROM_LEGAL_DEFAULT",
     "The landlord can take the house back without written notice."),
    (r"(disconnect|cut off)[^.]*(electricity|water)[^.]*", "KRA-49", "CONFLICTS_WITH_BINDING_LAW",
     "The landlord can cut essential supplies."),
    (r"(disconnect|cut off)[^.]*(electricity|water)[^.]*", "MTA-20", "DEPARTS_FROM_BENCHMARK",
     "The landlord can cut essential supplies."),
    (r"(repaint|painting charges)[^.]*", "TPA-108m", "DEPARTS_FROM_LEGAL_DEFAULT",
     "You pay for repainting, which is normally wear and tear."),
    (r"not be (responsible|liable)[^.]*|not (responsible|liable) for[^.]*", "REF-LIABILITY-WAIVER",
     "ONE_SIDED_VS_REFERENCE", "The landlord is not responsible for any loss to you."),
    (r"arbitrator appointed (?:solely )?by the (lessor|landlord|owner)", "REF-DISPUTE-FORUM", "ONE_SIDED_VS_REFERENCE",
     "Only an arbitrator chosen by the landlord decides disputes."),
    (r"(revise|change|increase)[^.]*(sole discretion|from time to time)", "REF-UNILATERAL-CHANGE",
     "ONE_SIDED_VS_REFERENCE", "The landlord can change terms alone."),
    (r"terminate[^.]*(at any time|without assigning)[^.]*", "REF-UNILATERAL-TERMINATION",
     "ONE_SIDED_VS_REFERENCE", "The landlord can end the agreement at any time."),
]

WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "eleven": 11, "twelve": 12,
            "fifteen": 15, "thirty": 30}
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}


def _clauses(user: str) -> list[tuple[int, str]]:
    return [(int(m.group(1)), m.group(2)) for m in re.finditer(r"^\[(\d+)\] (.*)$", user, re.M)]


def _amount(s: str) -> float | None:
    m = re.search(r"Rs\.?\s*([\d,]+)", s)
    return float(m.group(1).replace(",", "")) if m else None


def _num(word: str) -> int | None:
    return int(word) if word.isdigit() else WORD_NUM.get(word.lower())


def _period_days(s: str) -> int | None:
    m = re.search(r"\b(\w+)\s*(?:\(\w+\)\s*)?(month|day)(?:'s|s'|s)?\s+(?:prior\s+|written\s+|advance\s+)?notice", s, re.I)
    if not m or _num(m.group(1)) is None:
        return None
    return _num(m.group(1)) * (30 if m.group(2).lower() == "month" else 1)


def extract(user: str) -> dict:
    out: dict = {"tenant_repair_items": []}
    for i, t in _clauses(user):
        low = t.lower()
        m_dep = re.search(r"(?:security\s+)?deposit[^.\n]*?(?:Rs\.?|₹)\s*([\d,]+)", t, re.I)
        if m_dep and out.get("deposit") is None:
            out["deposit"], out["deposit_clause"] = float(m_dep.group(1).replace(",", "")), i
        elif "deposit" in low and "rent" not in low and out.get("deposit") is None and _amount(t):
            out["deposit"], out["deposit_clause"] = _amount(t), i
        m_rent = re.search(r"(?:monthly\s+rent|rent\s+of)\s*(?:is\s+|of\s+|shall\s+be\s+)?(?:Rs\.?|₹)\s*([\d,]+)", t, re.I)
        if m_rent and out.get("monthly_rent") is None:
            out["monthly_rent"], out["rent_clause"] = float(m_rent.group(1).replace(",", "")), i
        elif re.search(r"\brent of\b|monthly rent", low) and "deposit" not in low and out.get("monthly_rent") is None and _amount(t):
            out["monthly_rent"], out["rent_clause"] = _amount(t), i
        if "brokerage" in low and out.get("brokerage") is None and _amount(t):
            out["brokerage"], out["brokerage_clause"] = _amount(t), i
        if "unregistered" in low and out.get("registered") is None:
            out["registered"] = False
        elif re.search(r"\bshall be registered\b", low) and out.get("registered") is None:
            out["registered"] = True
        m_due = re.search(r"by (?:the )?(\d{1,2})(?:st|nd|rd|th)? of (?:each|the) month", low)
        if m_due and out.get("rent_due_day") is None:
            out["rent_due_day"], out["rent_due_day_clause"] = int(m_due.group(1)), i
        m = re.search(r"period of (\w+)(?: \(\w+\))? months", low)
        if m and _num(m.group(1)) and "lock" not in low:
            out["term_months"], out["term_clause"] = _num(m.group(1)), i
            d = re.search(r"(\d{1,2})(?:st|nd|rd|th)? (\w+) (\d{4})", t)
            if d and d.group(2).lower() in MONTHS:
                out["start_date"] = f"{d.group(3)}-{MONTHS[d.group(2).lower()]:02d}-{int(d.group(1)):02d}"
        m = re.search(r"lock-?in period (?:of|is) (\w+) months", low)
        if m and _num(m.group(1)):
            out["lock_in_months"], out["lock_in_clause"] = _num(m.group(1)), i
        if "notice" in low and ("vacat" in low or "terminat" in low or "shall give" in low or "may give" in low):
            parts = re.split(r"(?<=\.)\s|;\s*", t)
            for p in parts:
                days = _period_days(p)
                if days is None:
                    continue
                if re.search(r"\beither\b.*\b(lessee|tenant)\b.*\b(lessor|landlord)\b|\beither\s+party\b", p, re.I):
                    out["tenant_notice_days"] = days
                    out["landlord_notice_days"] = days
                elif re.search(r"\b(lessee|tenant)\b", p, re.I) and not re.search(r"\b(lessor|landlord)\b[^.]*(terminat|give)", p, re.I):
                    out["tenant_notice_days"] = days
                else:
                    out["landlord_notice_days"] = days
                out["notice_clause"] = i
        m = re.search(r"late fee of (\d+(?:\.\d+)?)% (?:of the monthly rent for every|per) month", low)
        if m:
            out.update(late_fee_value=float(m.group(1)), late_fee_unit="percent_per_month", late_fee_clause=i)
        m = re.search(r"(twice|double|three times|thrice|(\d+(?:\.\d+)?)\s*x)\s+the monthly rent", low)
        if m:
            mult_map = {"twice": 2.0, "double": 2.0, "three times": 3.0, "thrice": 3.0}
            out["holdover_rent_multiple"] = float(m.group(2)) if m.group(2) else mult_map[m.group(1)]
            out["holdover_clause"] = i
        m = re.search(r"(?:(?:enhanced|increase)\s+by|capped at(?:\s+a\s+maximum\s+of)?)\s+(\d+(?:\.\d+)?)%", low)
        if m:
            out["escalation_pct"], out["escalation_clause"] = float(m.group(1)), i
            out["renewal"], out["renewal_clause"] = ("by_mutual_consent" if "on renewal" in low else "not_mentioned"), i
        if re.search(r"\brepairs?\b", low) and re.search(r"\b(lessee|tenant)\b", low):
            items = []
            for part in re.split(r"[.;]", low):
                if re.search(r"\b(lessee|tenant)\b", part) and not re.search(r"borne by (?:the )?(?:lessor|landlord)", part):
                    for k, rx in (("structural", r"structural"), ("wiring", r"wiring|electrical"), ("plumbing_pipes", r"plumbing|pipes")):
                        if re.search(rx, part) and k not in items:
                            items.append(k)
            if items:
                out["tenant_repair_items"], out["repair_clause"] = items, i
    return out


def judge(user: str) -> dict:
    text = re.search(r'"""\n(.*?)\n"""', user, re.S).group(1)
    allowed = set(re.findall(r"^- ([A-Z0-9-]+[A-Za-z0-9-]*) \(", user, re.M))
    low = text.lower()
    for pattern, eid, label, reason in JUDGE_RULES:
        if eid not in allowed:
            continue
        if eid == "TPA-108m" and ("documented damage" in low or "normal wear and tear is excluded" in low):
            continue
        m = re.search(pattern, text, re.I)
        if m:
            return {
                "label": label,
                "entry_ids": [eid],
                "reason": reason,
                "evidence": m.group(0).strip(" ,;"),
                "what_it_says": reason,
                "ask": "Can we change this clause before signing?",
            }
    return {"label": "NO_ISSUE_FOUND", "entry_ids": [], "reason": "", "evidence": ""}


def demo_responder(prompt_id: str, user: str) -> dict:
    if prompt_id == "categorise":
        items = []
        for i, t in _clauses(user):
            cat = next((c for c, rx in CAT_RULES if re.search(rx, t, re.I)), "other")
            if re.search(r"not be (responsible|liable)|arbitrat|rules framed|sub-?let", t, re.I):
                cat = "other"
            items.append({"clause": i, "category": cat})
        return {"items": items}
    if prompt_id == "extract_terms":
        return extract(user)
    if prompt_id == "judge":
        return judge(user)
    if prompt_id == "explain":
        prov = re.search(r"^Provision: (.*)$", user, re.M)
        reason = re.search(r"^Reason flagged: (.*)$", user, re.M)
        return {"what_it_says": reason.group(1) if reason else "This clause works against you as written.",
                "why_it_matters": (prov.group(1) if prov else "The cited provision sets a fairer default."),
                "ask": "Can we change this clause before signing?"}
    if prompt_id == "warmup":
        return {"ok": True}
    if prompt_id == "split":
        return {"first_words": []}
    if prompt_id == "ask":
        return {"answer": "The demo model cannot answer free questions. Install Ollama for this feature.",
                "answerable": False, "false_premise": None, "evidence": [], "citations": []}
    raise KeyError(prompt_id)
