"""Plain-English explanation for each flag: what it says, why it matters, what to ask.

Rule flags and reference-pattern flags use fixed, reviewed wording. LLM flags citing law get an
LLM explanation that is checked for forbidden wording, with a fixed fallback.
"""
import logging
import re
from dataclasses import dataclass

from pydantic import BaseModel

from . import prompts
from .lawset import default_lawset, default_refset
from .llm import NeedsManualReview
from .models import Flag

log = logging.getLogger("rentright.explain")
ILLEGAL = re.compile(r"\b(illegal|unlawful|void)\b", re.I)


@dataclass
class Explanation:
    what_it_says: str
    why_it_matters: str
    ask: str


class ExplainOut(BaseModel):
    what_it_says: str
    why_it_matters: str
    ask: str


FIXED = {
    "MTA-11-1": ("The Model Tenancy Act, a national model law, suggests a deposit of at most 2 months' rent for a home. "
                 "Karnataka has not made this binding, and higher deposits are common in Bengaluru, so this is negotiable and permitted.",
                 "Can the deposit be lower, or can part of it be adjusted against the last months' rent?"),
    "TPA-107": ("A lease longer than one year must be registered under the Transfer of Property Act. "
                "If it is not, a court may not accept it as proof of its terms.",
                "Will we register this agreement at the sub-registrar's office, or keep the term to 11 months?"),
    "TPA-106": ("By default, the law gives both sides the same 15 days' notice. An agreement can set its own periods, "
                "but here the landlord's is shorter or missing.",
                "Can the notice period be the same for both of us?"),
    "KRA-16": ("Where the Karnataka Rent Act applies, late rent attracts simple interest of 12% a year.",
               "Can the late fee be limited to 12% a year?"),
    "KRA-R20": ("Where the Karnataka Rent Act applies, a broker may take at most half of one month's rent.",
                "Can the brokerage be limited to half a month's rent?"),
    "KRA-47": ("Major repairs such as the structure, wiring, plumbing pipes and painting every three years are "
               "normally the landlord's job. This clause moves them to you.",
               "Can major repairs stay with the landlord, with me handling only small day-to-day ones?"),
    "MTA-15-2-6": ("Under the national model law, major repairs such as the structure, wiring and plumbing pipes are "
                   "the landlord's job. This clause moves them to you.",
                   "Can major repairs stay with the landlord, with me handling only small day-to-day ones?"),
    "TPA-116-MTA-23": ("The national model law suggests twice the rent for the first two months of staying on after "
                       "the end, and four times after that.",
                       "Can the charge for staying on match the model law?"),
}


def explain(flag: Flag, clause_text: str | None, llm) -> Explanation:
    first = flag.entry_ids[0]
    if first in FIXED and flag.source == "rule":
        why, ask = FIXED[first]
        return Explanation(flag.message, why, ask)
    if first.startswith("REF-"):
        ref = default_refset().get(first)
        return Explanation(flag.message or ref["pattern"], ref["why_it_matters"], ref["ask"])

    entry = default_lawset().get(first)
    fallback = Explanation(flag.message, entry["rule"] if entry else "", "Can we discuss this clause before signing?")
    if flag.explanation_hint:
        h_what, h_why, h_ask = flag.explanation_hint
        hint_txt = f"{h_what} {h_why} {h_ask}"
        if flag.label != "CONFLICTS_WITH_BINDING_LAW" and ILLEGAL.search(hint_txt):
            log.info("explanation hint used forbidden wording; using fixed text")
            return fallback
        return Explanation(
            h_what.strip() or flag.message,
            h_why.strip() or (entry["rule"] if entry else ""),
            h_ask.strip() or fallback.ask,
        )
    if llm is None or not clause_text or entry is None:
        return fallback
    version, system, user = prompts.render(
        "explain", label=flag.label, reason=flag.message or "-", clause_text=clause_text,
        provision=f"{entry['act']}, {entry['section']}: {entry['rule']}")
    try:
        out = llm.generate_json("explain", version, system, user, ExplainOut)
    except NeedsManualReview:
        return fallback
    text = " ".join((out.what_it_says, out.why_it_matters, out.ask))
    if flag.label != "CONFLICTS_WITH_BINDING_LAW" and ILLEGAL.search(text):
        log.info("explanation used forbidden wording; using fixed text")
        return fallback
    return Explanation(out.what_it_says.strip(), out.why_it_matters.strip(), out.ask.strip())
