"""Ask your agreement: grounded answers about the tenant's own clauses.

The model sees only the most relevant clauses and the provisions retrieved for them.
Citations outside that list and evidence not found verbatim are removed. Known false
premises (such as a '30-day deposit refund rule') are corrected by fixed rules first.
"""
import re

from pydantic import BaseModel

from . import prompts
from .judge import GATE_TEXT, allowed_labels, candidates, describe
from .lawset import default_lawset, default_refset
from .llm import NeedsManualReview
from .models import GateStatus
from .report import Citation, Report, citation

STOP = set("a an the is are was can my me i to of in on for and or if do does will be it this that what how when "
           "who why with at by from have has as about".split())
TOPIC_CATEGORY = [
    (r"deposit|advance|refund|forfeit", "security_deposit"),
    (r"repair|fix|leak|maintenance work|paint", "maintenance_repairs"),
    (r"damage|wear|condition|clean", "damage_wear_and_tear"),
    (r"rent|charge|late|increase|hike|broker|receipt|bill", "rent_and_charges"),
    (r"leave|vacate|notice|lock-?in|terminate|end|renew|overstay", "lock_in_termination"),
    (r"evict|throw|possession|default|electricity|water|cut", "eviction_default"),
    (r"enter|visit|inspect|key|privacy", "landlord_entry"),
    (r"register|stamp|term|period|month", "registration_duration"),
]
FALSE_PREMISES = [
    (r"30[- ]?days?", r"deposit|refund", "KRA-GAP-DEPOSIT",
     "There is no 30-day deposit refund rule in the Karnataka Rent Act or the Model Tenancy Act. "
     "The Model Tenancy Act links the refund to the day you hand back the house, without a fixed number of days."),
    (r"illegal|not allowed|banned", r"deposit.*(more than|above|over)|(more than|above|over).*deposit", "MTA-11-1",
     "A deposit above 2 months' rent is not illegal in Karnataka. The 2-month limit is in the Model Tenancy Act, "
     "a national model law that Karnataka has not made binding."),
]


class AskOut(BaseModel):
    answer: str
    answerable: bool = True
    false_premise: str | None = None
    evidence: list[str] = []
    citations: list[str] = []


class AskAnswer(BaseModel):
    answer: str
    answerable: bool
    false_premise: str | None = None
    evidence: list[dict] = []          # {"clause": number, "text": exact words}
    citations: list[Citation] = []


def _tokens(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", s.lower()) if w not in STOP and len(w) > 2}


def relevant_clauses(report: Report, question: str, k: int = 4):
    q = _tokens(question)
    cats = {c for rx, c in TOPIC_CATEGORY if re.search(rx, question, re.I)}
    scored = []
    for c in report.clauses:
        if c.kind != "clause":
            continue
        score = len(q & _tokens(c.text)) + (3 if c.category in cats else 0) + (1 if c.flags else 0)
        if score:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]


def ask(report: Report, question: str, llm) -> AskAnswer:
    question = question.strip()[:500]
    for q_rx, topic_rx, entry_id, correction in FALSE_PREMISES:
        if re.search(q_rx, question, re.I) and re.search(topic_rx, question, re.I):
            return AskAnswer(answer=correction, answerable=True, false_premise=correction,
                             citations=[citation(entry_id)] if not entry_id.startswith("KRA-GAP") else [])
    clauses = relevant_clauses(report, question)
    if not clauses:
        return AskAnswer(answer="I can't tell from this agreement. None of its clauses seem to cover this.",
                         answerable=False)
    gate = GateStatus(report.gate.status)
    law, refs, seen = [], [], set()
    for c in clauses:
        lw, rf = candidates(c.category, gate, default_lawset(), default_refset())
        law += [e for e in lw if e["id"] not in seen and not seen.add(e["id"])]
        refs += [r for r in rf if r["id"] not in seen and not seen.add(r["id"])]
    clause_text = "\n".join(f"[Clause {c.number or c.index}] {' '.join(c.text.split())}" for c in clauses)
    version, system, user = prompts.render("ask", gate=GATE_TEXT[gate], question=question, clauses=clause_text,
                                           candidates=describe(law, refs) or "(none)")
    try:
        out = llm.generate_json("ask", version, system, user, AskOut)
    except NeedsManualReview:
        return AskAnswer(answer="Sorry, I couldn't work out an answer. Please read the clauses listed.",
                         answerable=False)
    allowed = {e["id"]: allowed_labels(e) for e in law} | {r["id"]: ["ONE_SIDED_VS_REFERENCE"] for r in refs}
    cites = [i for i in out.citations if i in allowed]
    evidence = []
    for ev in out.evidence:
        norm = " ".join(ev.split()).lower()
        for c in clauses:
            if norm and norm in " ".join(c.text.split()).lower():
                evidence.append({"clause": c.number or str(c.index), "text": ev.strip()})
                break
    answer = out.answer.strip()
    if re.search(r"\b(illegal|unlawful)\b", answer, re.I) and not any(
            "CONFLICTS_WITH_BINDING_LAW" in allowed[i] for i in cites):
        answer = ("I can't confirm whether this is against the law from the provisions RentRight has verified. "
                  "Please check with a lawyer or the District Legal Services Authority.")
    return AskAnswer(answer=answer, answerable=out.answerable, false_premise=out.false_premise,
                     evidence=evidence, citations=[citation(i) for i in cites])
