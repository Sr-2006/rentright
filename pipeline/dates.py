"""Key agreement dates and RFC 5545 `.ics` calendar export (WP-23)."""
import calendar
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from .models import Terms
from .report import DateEvent

IST = ZoneInfo("Asia/Kolkata")


def add_months_clamped(d: date, months: int) -> date:
    """Add calendar months, clamping to the target month's last day (no business-day shift)."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    year, month_zero = divmod(total_months, 12)
    month = month_zero + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(d.day, last_day))


def _parse_iso(s: str | None) -> date | None:
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _due_date_for_month(start_d: date, due_day: int) -> date:
    last_day = calendar.monthrange(start_d.year, start_d.month)[1]
    candidate = date(start_d.year, start_d.month, min(due_day, last_day))
    if candidate < start_d:
        nxt = add_months_clamped(date(start_d.year, start_d.month, 1), 1)
        nxt_last = calendar.monthrange(nxt.year, nxt.month)[1]
        candidate = date(nxt.year, nxt.month, min(due_day, nxt_last))
    return candidate


def build_key_dates(terms: Terms) -> list[DateEvent]:
    """Compute dated events strictly from confirmed Terms (never invents missing dates)."""
    events: list[DateEvent] = []
    start_d = _parse_iso(terms.start_date)
    end_d = _parse_iso(terms.end_date)
    if end_d is None and start_d is not None and terms.term_months and terms.term_months > 0:
        end_d = add_months_clamped(start_d, terms.term_months) - timedelta(days=1)

    if start_d is not None:
        events.append(DateEvent(
            key="start",
            title="Agreement start date",
            english_title="Agreement start date",
            date=start_d.isoformat(),
            arithmetic="Stated start date",
        ))

    if start_d is not None and terms.lock_in_months and terms.lock_in_months > 0:
        lock_d = add_months_clamped(start_d, terms.lock_in_months)
        events.append(DateEvent(
            key="lock_in_end",
            title="Lock-in period ends",
            english_title="Lock-in period ends",
            date=lock_d.isoformat(),
            arithmetic=f"Start date ({start_d.isoformat()}) + {terms.lock_in_months} months lock-in",
        ))

    if start_d is not None and terms.escalation_pct is not None and terms.escalation_pct > 0:
        esc_d = add_months_clamped(start_d, 12)
        events.append(DateEvent(
            key="first_rent_increase",
            title=f"First rent increase ({terms.escalation_pct:g}%)",
            english_title=f"First rent increase ({terms.escalation_pct:g}%)",
            date=esc_d.isoformat(),
            arithmetic=f"Start date ({start_d.isoformat()}) + 12 months",
        ))

    if end_d is not None and terms.tenant_notice_days and terms.tenant_notice_days > 0:
        t_notice_d = end_d - timedelta(days=terms.tenant_notice_days)
        events.append(DateEvent(
            key="tenant_last_notice",
            title="Last day for tenant to give end-of-term notice",
            english_title="Last day for tenant to give end-of-term notice",
            date=t_notice_d.isoformat(),
            arithmetic=f"End date ({end_d.isoformat()}) minus {terms.tenant_notice_days} days notice",
        ))

    if end_d is not None and terms.landlord_notice_days and terms.landlord_notice_days > 0:
        l_notice_d = end_d - timedelta(days=terms.landlord_notice_days)
        events.append(DateEvent(
            key="landlord_last_notice",
            title="Last day for landlord to give end-of-term notice",
            english_title="Last day for landlord to give end-of-term notice",
            date=l_notice_d.isoformat(),
            arithmetic=f"End date ({end_d.isoformat()}) minus {terms.landlord_notice_days} days notice",
        ))

    if end_d is not None and terms.renewal_notice_days and terms.renewal_notice_days > 0:
        ren_d = end_d - timedelta(days=terms.renewal_notice_days)
        events.append(DateEvent(
            key="renewal_decision",
            title="Renewal decision deadline",
            english_title="Renewal decision deadline",
            date=ren_d.isoformat(),
            arithmetic=f"End date ({end_d.isoformat()}) minus {terms.renewal_notice_days} days renewal notice",
        ))

    if end_d is not None:
        if start_d is not None and terms.term_months and not terms.end_date:
            arith = f"Start date ({start_d.isoformat()}) + {terms.term_months} months minus 1 day"
        else:
            arith = "Stated agreement end date"
        events.append(DateEvent(
            key="end",
            title="Agreement end date",
            english_title="Agreement end date",
            date=end_d.isoformat(),
            arithmetic=arith,
        ))

    if start_d is not None and terms.rent_due_day and 1 <= terms.rent_due_day <= 31:
        first_due = _due_date_for_month(start_d, terms.rent_due_day)
        rrule = f"FREQ=MONTHLY;BYMONTHDAY={terms.rent_due_day}"
        if terms.term_months and terms.term_months > 0:
            rrule += f";COUNT={terms.term_months}"
        events.append(DateEvent(
            key="rent_due_monthly",
            title=f"Monthly rent due (day {terms.rent_due_day})",
            english_title=f"Monthly rent due (day {terms.rent_due_day})",
            date=first_due.isoformat(),
            arithmetic=f"Day {terms.rent_due_day} of each month starting {first_due.isoformat()}",
            rrule=rrule,
        ))

    return events


def _escape_ics_text(text: str) -> str:
    """Escape backslashes, newlines, semicolons and commas per RFC 5545 Section 3.3.11."""
    s = text.replace("\\", "\\\\")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    s = s.replace("\n", "\\n")
    s = s.replace(";", "\\;")
    s = s.replace(",", "\\,")
    return s


def _fold_ics_line(line: str, limit: int = 75) -> str:
    """Fold content line to at most `limit` UTF-8 octets using CRLF + single space."""
    if len(line.encode("utf-8")) <= limit:
        return line
    chunks: list[str] = []
    cur: list[str] = []
    cur_bytes = 0
    max_bytes = limit
    for ch in line:
        ch_b = len(ch.encode("utf-8"))
        if cur_bytes + ch_b > max_bytes and cur:
            chunks.append("".join(cur))
            cur = [ch]
            cur_bytes = ch_b
            max_bytes = limit - 1  # account for leading space on continuation lines
        else:
            cur.append(ch)
            cur_bytes += ch_b
    if cur:
        chunks.append("".join(cur))
    return "\r\n ".join(chunks)


def _add_alarm(out: list[str], trigger: str, label: str) -> None:
    out.append("BEGIN:VALARM")
    out.append("ACTION:DISPLAY")
    out.append(f"DESCRIPTION:{_escape_ics_text(label)}")
    out.append(f"TRIGGER:{trigger}")
    out.append("END:VALARM")


def build_ics(
    events: list[DateEvent],
    job_id: str = "report",
    lang: str = "en",
    translator=None,
) -> str:
    """Render DateEvents as a strict RFC 5545 iCalendar string (CRLF, 75-octet fold, alarms)."""
    now_ist = datetime.now(IST)
    dtstamp = now_ist.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    raw_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RentRight//Rental Dates//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-TIMEZONE:Asia/Kolkata",
    ]
    for ev in events:
        d0 = date.fromisoformat(ev.date)
        d1 = d0 + timedelta(days=1)
        summary = ev.title
        if lang != "en" and translator is not None and summary == ev.english_title:
            summary = translator.translate(summary, lang)
        desc = f"{ev.english_title} ({ev.arithmetic}). Timezone: {ev.timezone}."

        raw_lines.append("BEGIN:VEVENT")
        raw_lines.append(f"UID:{job_id}-{ev.key}@rentright.local")
        raw_lines.append(f"DTSTAMP:{dtstamp}")
        raw_lines.append(f"DTSTART;VALUE=DATE:{d0.strftime('%Y%m%d')}")
        raw_lines.append(f"DTEND;VALUE=DATE:{d1.strftime('%Y%m%d')}")
        if ev.rrule:
            raw_lines.append(f"RRULE:{ev.rrule}")
        raw_lines.append(f"SUMMARY:{_escape_ics_text(summary)}")
        raw_lines.append(f"DESCRIPTION:{_escape_ics_text(desc)}")
        _add_alarm(raw_lines, "-P7D", f"In 7 days: {ev.english_title}")
        _add_alarm(raw_lines, "-P1D", f"Tomorrow: {ev.english_title}")
        raw_lines.append("END:VEVENT")

    raw_lines.append("END:VCALENDAR")
    folded = [_fold_ics_line(line) for line in raw_lines]
    return "\r\n".join(folded) + "\r\n"
