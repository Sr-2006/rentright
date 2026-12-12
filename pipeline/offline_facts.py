"""Deterministic fact reader and keyword-lexicon categoriser (no LLM required)."""
import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from i18n.languages import to_ascii_digits

from .models import Terms
from .splitter import Clause

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000,
           "crore": 10_000_000, "crores": 10_000_000}

_MONTHS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6,
    "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

_LEXICON: list[tuple[str, re.Pattern[str]]] = [
    ("security_deposit", re.compile(r"\b(security\s+deposit|deposit|advance|forfeit|refund)\b", re.IGNORECASE)),
    ("lock_in_termination", re.compile(r"\b(lock-?in|notice\s+period|vacate|terminat|holdover|overstay|staying\s+on)\b", re.IGNORECASE)),
    ("registration_duration", re.compile(r"\b(tenancy\s+shall\s+be|lease\s+period|register|registration|sub-?registrar|commencing\s+from|term\s+of)\b", re.IGNORECASE)),
    ("maintenance_repairs", re.compile(r"\b(repair|wiring|plumbing|structural|maintenance)\b", re.IGNORECASE)),
    ("damage_wear_and_tear", re.compile(r"\b(repaint|painting|wear\s+and\s+tear|whitewash|damage)\b", re.IGNORECASE)),
    ("landlord_entry", re.compile(r"\b(enter|inspect|inspection|visit\s+the\s+premises)\b", re.IGNORECASE)),
    ("eviction_default", re.compile(r"\b(evict|disconnect|electricity\s+and\s+water|take\s+possession|re-?enter|default)\b", re.IGNORECASE)),
    ("rent_and_charges", re.compile(r"\b(monthly\s+rent|late\s+fee|interest|brokerage|enhanced\s+by|escalation|arbitrat|sub-?let)\b", re.IGNORECASE)),
]


@dataclass
class OfflineFacts:
    terms: Terms = field(default_factory=Terms)
    sources: dict[str, int] = field(default_factory=dict)
    confidence: dict[str, str] = field(default_factory=dict)
    raw_matches: dict[str, str] = field(default_factory=dict)


def categorise_by_lexicon(clauses: list[Clause]) -> None:
    """Assign fallback categories deterministically using keyword patterns."""
    for c in clauses:
        if c.kind != "clause":
            c.category = "other"
            continue
        assigned = "other"
        for cat, rx in _LEXICON:
            if rx.search(c.text):
                assigned = cat
                break
        c.category = assigned


def _words_to_number(text: str) -> float | None:
    words = re.findall(r"[a-z]+", text.lower())
    if not words:
        return None
    total = 0
    current = 0
    matched = False
    for w in words:
        if w in ("and", "rupees", "only", "rs", "inr"):
            continue
        if w in _UNITS:
            current += _UNITS[w]
            matched = True
        elif w in _TENS:
            current += _TENS[w]
            matched = True
        elif w == "hundred":
            current = (current or 1) * 100
            matched = True
        elif w in _SCALES:
            scale = _SCALES[w]
            total += (current or 1) * scale
            current = 0
            matched = True
        else:
            if matched:
                break
    return float(total + current) if matched else None


def _extract_amount(text: str) -> tuple[float | None, str | None]:
    t = to_ascii_digits(text)
    # 1. Currency symbol + number (Rs. 2,50,000/-, ₹40,000, INR 32,000)
    m = re.search(r"(?:Rs\.?|INR|₹)\s*([\d,]+(?:\.\d+)?)(?:\s*/-)?", t, re.IGNORECASE)
    if m:
        raw_num = m.group(1).replace(",", "")
        try:
            return float(raw_num), m.group(0)
        except ValueError:
            pass
    # 2. 2.5 lakhs / 1.5 crore
    m = re.search(r"\b(\d+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?)\b", t, re.IGNORECASE)
    if m:
        val = float(m.group(1))
        unit = m.group(2).lower()
        mult = 10_000_000 if unit.startswith("crore") else 100_000
        return round(val * mult, 2), m.group(0)
    # 3. 25k
    m = re.search(r"\b(\d+(?:\.\d+)?)\s*[kK]\b", t)
    if m:
        return round(float(m.group(1)) * 1000.0, 2), m.group(0)
    # 4. Rupees Two Lakh Fifty Thousand only
    m = re.search(r"\bRupees\s+([A-Za-z\s-]+?)(?:\s+only)?(?=[.,;)\n]|$)", t, re.IGNORECASE)
    if m:
        val = _words_to_number(m.group(1))
        if val is not None:
            return val, m.group(0)
    return None, None


def _extract_count(text: str) -> tuple[int | None, str | None]:
    t = to_ascii_digits(text)
    m = re.search(r"\b(\d+)\b", t)
    if m:
        return int(m.group(1)), m.group(1)
    for w in re.findall(r"[A-Za-z-]+", t):
        val = _words_to_number(w.replace("-", " "))
        if val is not None:
            return int(val), w
    return None, None


def _parse_date_in_text(text: str) -> tuple[str | None, str | None]:
    t = to_ascii_digits(text)
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", t)
    if m:
        try:
            return date.fromisoformat(m.group(1)).isoformat(), m.group(1)
        except ValueError:
            pass
    m = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?("
        + "|".join(_MONTHS)
        + r")[,\s]+(\d{4})\b",
        t,
        re.IGNORECASE,
    )
    if m:
        day, mon, yr = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
        try:
            return date(yr, mon, day).isoformat(), m.group(0)
        except ValueError:
            pass
    m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", t)
    if m:
        d, mo, yr = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(yr, mo, d).isoformat(), m.group(0)
        except ValueError:
            pass
    return None, None


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _notice_days_in_sentence(sent: str) -> tuple[int | None, str | None]:
    m = re.search(r"\b(\d+|[a-z]+)\s*\(?\s*(?:\d+\s*\)?\s*)?(months?|days?|weeks?)\s*(?:'|’)?s?\s*(?:prior\s+)?notice\b", sent, re.IGNORECASE)
    if not m:
        m = re.search(r"\bnotice\s+(?:of|is)\s+(\d+|[a-z]+)\s*(months?|days?|weeks?)\b", sent, re.IGNORECASE)
    if not m:
        return None, None
    cnt, _ = _extract_count(m.group(1))
    if cnt is None:
        return None, None
    unit = m.group(2).lower()
    if unit.startswith("month"):
        return cnt * 30, m.group(0)
    if unit.startswith("week"):
        return cnt * 7, m.group(0)
    return cnt, m.group(0)


def extract_offline_facts(clauses: list[Clause]) -> OfflineFacts:
    """Deterministically extract key agreement terms from English clauses."""
    out = OfflineFacts()
    t = out.terms

    def set_fact(field_name: str, val, clause_idx: int, raw: str | None) -> None:
        if val is None or getattr(t, field_name) is not None:
            return
        setattr(t, field_name, val)
        out.sources[field_name] = clause_idx
        out.confidence[field_name] = "pattern"
        if raw:
            out.raw_matches[field_name] = raw

    deposit_months_hint: tuple[int, int, str] | None = None

    for c in clauses:
        if c.kind == "end":
            continue
        txt = c.text
        low = txt.lower()

        # Monthly rent (including when phrased as "with rent Rs. X" inside an advance clause)
        m_rent_phrase = re.search(r"\brent(?:\s+of|\s+is|\s+shall\s+be)?\s+(?:Rs\.?|INR|₹)\s*[\d,]+", txt, re.IGNORECASE)
        if m_rent_phrase:
            val, raw = _extract_amount(m_rent_phrase.group(0))
            if val is not None and 500 <= val <= 500_000:
                set_fact("monthly_rent", val, c.index, raw)
                out.sources["rent"] = c.index
        elif "rent" in low and "deposit" not in low and "late fee" not in low and "overstay" not in low and "occupy" not in low:
            val, raw = _extract_amount(txt)
            if val is not None and 500 <= val <= 500_000:
                set_fact("monthly_rent", val, c.index, raw)
                out.sources["rent"] = c.index

        # Deposit
        if "deposit" in low or ("advance" in low and "rent" not in low):
            non_rent_txt = re.sub(
                r"\brent(?:\s+of|\s+is|\s+shall\s+be)?\s+(?:Rs\.?|INR|₹)\s*[\d,]+(?:\s*/-)?",
                "",
                txt,
                flags=re.IGNORECASE,
            )
            val, raw = _extract_amount(non_rent_txt)
            if val is not None:
                set_fact("deposit", val, c.index, raw)
            else:
                m_adv = re.search(r"\b(\d+|[a-z]+)\s+months?(?:'|\s)+advance\b", txt, re.IGNORECASE)
                if m_adv:
                    cnt, _ = _extract_count(m_adv.group(1))
                    if cnt:
                        deposit_months_hint = (cnt, c.index, m_adv.group(0))

        # Brokerage
        if "brokerage" in low or "broker" in low:
            val, raw = _extract_amount(txt)
            if val is not None:
                set_fact("brokerage", val, c.index, raw)

        # Term & start date
        if any(w in low for w in ("tenancy", "lease", "term", "period", "commencing", "commence")):
            m_term = re.search(
                r"\b(\d+|[a-z]+)\s*(?:\([a-z\s]+\)\s*)?(months?|years?)\b",
                txt,
                re.IGNORECASE,
            )
            if m_term and "notice" not in low and "lock" not in low:
                cnt, _ = _extract_count(m_term.group(1))
                if cnt and 1 <= cnt <= 240:
                    months = cnt * 12 if m_term.group(2).lower().startswith("year") else cnt
                    set_fact("term_months", months, c.index, m_term.group(0))
                    out.sources["term"] = c.index
            d_iso, d_raw = _parse_date_in_text(txt)
            if d_iso:
                set_fact("start_date", d_iso, c.index, d_raw)
            if "not registered" in low or "unregistered" in low:
                t.registered = False
            elif "shall be registered" in low:
                t.registered = True

        # Lock-in
        if "lock-in" in low or "lock in" in low:
            m_li = re.search(r"lock[-\s]?in(?:\s+period)?[^\d\n]{0,20}?\b(\d+|[a-z]+)\s*months?\b", txt, re.IGNORECASE)
            if m_li:
                cnt, _ = _extract_count(m_li.group(1))
                if cnt is not None and 0 <= cnt <= 120:
                    set_fact("lock_in_months", cnt, c.index, m_li.group(0))
                    out.sources["lock_in"] = c.index

        # Notice periods (tenant vs landlord by earliest subject mention in segment)
        if "notice" in low and "enter" not in low and "possession" not in low:
            for seg in re.split(r"(?<=[.!?;])\s+|,\s+(?:or|and)?\s*", txt):
                s_low = seg.lower()
                days, n_raw = _notice_days_in_sentence(seg)
                if days is None:
                    continue
                t_m = re.search(r"\b(lessee|tenant|licensee)\b", s_low)
                l_m = re.search(r"\b(lessor|landlord|owner|licensor)\b", s_low)
                t_pos = t_m.start() if t_m else 10**9
                l_pos = l_m.start() if l_m else 10**9
                if t_pos < l_pos:
                    set_fact("tenant_notice_days", days, c.index, n_raw)
                    out.sources["notice"] = c.index
                elif l_pos < t_pos:
                    set_fact("landlord_notice_days", days, c.index, n_raw)
                    out.sources["notice"] = c.index

        # Escalation
        if any(w in low for w in ("escalat", "enhanc", "annual increase", "yearly increase")) or (
            any(w in low for w in ("increase", "hike")) and "rent" in low
        ):
            m_pct = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:%|percent\b)", txt, re.IGNORECASE)
            if m_pct:
                set_fact("escalation_pct", float(m_pct.group(1)), c.index, m_pct.group(0))
                out.sources["escalation"] = c.index

        # Late fee
        if "late" in low or ("delay" in low and "rent" in low) or ("interest" in low and "deposit" not in low):
            m_pct = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:%|percent\b)", txt, re.IGNORECASE)
            if m_pct:
                v = float(m_pct.group(1))
                annual = v * 12.0 if "month" in low and "annum" not in low and "year" not in low else v
                set_fact("late_fee_annual_pct", round(annual, 2), c.index, m_pct.group(0))
                out.sources["late_fee"] = c.index

        # Monthly rent due day (1..31)
        if "rent" in low and any(w in low for w in ("payable", "due", "paid by", "not paid by", "on or before", "every month")):
            m_due = re.search(
                r"\b(?:by\s+the|on\s+or\s+before\s+(?:the\s+)?|every\s+month\s+(?:on\s+)?(?:the\s+)?)(\d{1,2})(?:st|nd|rd|th)?(?:\s+day)?(?:\s+of|\s+every)",
                txt,
                re.IGNORECASE,
            )
            if m_due:
                d_val = int(m_due.group(1))
                if 1 <= d_val <= 31:
                    set_fact("rent_due_day", d_val, c.index, m_due.group(0))
                    out.sources["rent_due_day"] = c.index

        # Holdover
        if any(w in low for w in ("continue", "occupy", "overstay", "holding over", "expiry")):
            m_x = re.search(r"\b(\d+(?:\.\d+)?)\s*x\b", txt, re.IGNORECASE)
            if m_x:
                set_fact("holdover_rent_multiple", float(m_x.group(1)), c.index, m_x.group(0))
                out.sources["holdover"] = c.index
            else:
                for word, mult in (("twice", 2.0), ("double", 2.0), ("thrice", 3.0), ("three times", 3.0),
                                   ("four times", 4.0), ("five times", 5.0)):
                    m_w = re.search(rf"\b{word}\b", txt, re.IGNORECASE)
                    if m_w:
                        set_fact("holdover_rent_multiple", mult, c.index, m_w.group(0))
                        out.sources["holdover"] = c.index
                        break

        # Repair items
        if any(w in low for w in ("lessee", "tenant")) and any(w in low for w in ("repair", "repaint", "painting", "bear")):
            items = list(t.tenant_repair_items)
            for key, kw in (
                ("structural", "structural"),
                ("wiring", "wiring"),
                ("plumbing_pipes", "plumbing"),
                ("periodic_painting", "paint"),
            ):
                if kw in low and key not in items:
                    items.append(key)
            if items != t.tenant_repair_items:
                t.tenant_repair_items = items
                out.sources.setdefault("repair", c.index)

        # Fixed exit / painting / cleaning charge
        if any(w in low for w in ("paint", "whitewash", "cleaning", "vacating")) and any(
            w in low for w in ("deduct", "charge", "charges", "fee", "cost")
        ):
            val, raw = _extract_amount(txt)
            if val is not None and 500 <= val <= 500_000:
                set_fact("exit_fixed_charge", val, c.index, raw)
                out.sources["exit_fixed_charge"] = c.index

    if t.deposit is None and deposit_months_hint and t.monthly_rent:
        cnt, cidx, raw = deposit_months_hint
        set_fact("deposit", float(cnt * t.monthly_rent), cidx, raw)

    if t.start_date and t.term_months and not t.end_date:
        t.end_date = (_add_months(date.fromisoformat(t.start_date), t.term_months) - timedelta(days=1)).isoformat()

    return out
