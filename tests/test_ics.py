"""Tests for WP-23 RFC 5545 calendar `.ics` export."""
from datetime import timedelta
from pathlib import Path

import icalendar
import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.models import Terms
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_parses_with_icalendar_and_has_expected_events():
    import time

    from pipeline.dates import build_ics, build_key_dates

    dates = build_key_dates(
        Terms(
            start_date="2026-06-01",
            end_date="2027-04-30",
            term_months=11,
            lock_in_months=6,
            tenant_notice_days=60,
            landlord_notice_days=30,
            escalation_pct=5.0,
            rent_due_day=5,
        )
    )
    raw = build_ics(dates, job_id="job123", lang="en")
    cal = icalendar.Calendar.from_ical(raw)
    events = [c for c in cal.walk() if c.name == "VEVENT"]
    assert len(events) == len(dates)
    uids = {str(e["UID"]) for e in events}
    assert len(uids) == len(events)
    assert all("job123" in u for u in uids)
    assert all(e["DTSTART"].params.get("VALUE") == "DATE" for e in events)
    assert any("RRULE" in e for e in events)

    app = create_app(FakeLLM(responder), FakeTranslator())
    with TestClient(app) as client:
        res = client.post("/api/analyze", data={"text": SAMPLE_TEXT, "area": "bengaluru", "completion_year": "2019"})
        assert res.status_code in (200, 202)
        job_id = res.json()["job_id"]
        for _ in range(50):
            st = client.get(f"/api/jobs/{job_id}").json()
            if st["status"] == "done":
                break
            time.sleep(0.05)
        ics_resp = client.get(f"/api/reports/{job_id}/calendar.ics?lang=en")
        assert ics_resp.status_code == 200
        assert "text/calendar" in ics_resp.headers["content-type"]
        cal2 = icalendar.Calendar.from_ical(ics_resp.content)
        assert any(c.name == "VEVENT" for c in cal2.walk())


@pytest.mark.unit
def test_line_folding_and_escaping():
    from pipeline.dates import DateEvent, build_ics

    ev = DateEvent(
        key="start",
        title="ಒಪ್ಪಂದದ ಪ್ರಾರಂಭ, ದಿನಾಂಕ; ಪೂರ್ಣ ವಿವರಗಳು\nದಯವಿಟ್ಟು ಗಮನಿಸಿ",
        english_title="Agreement start, key date; full details\nplease check",
        date="2026-06-01",
        arithmetic="Start date, line; check\nAsia/Kolkata",
    )
    raw = build_ics([ev], job_id="j1", lang="kn", translator=FakeTranslator())
    for line in raw.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75, f"Line exceeds 75 octets: {len(line.encode('utf-8'))} -> {line!r}"
    cal = icalendar.Calendar.from_ical(raw)
    vevent = next(c for c in cal.walk() if c.name == "VEVENT")
    assert "," in str(vevent["SUMMARY"]) and ";" in str(vevent["SUMMARY"])
    assert "Agreement start" in str(vevent["DESCRIPTION"])


@pytest.mark.unit
def test_crlf_endings():
    from pipeline.dates import DateEvent, build_ics

    ev = DateEvent(key="start", title="Agreement start", english_title="Agreement start", date="2026-06-01", arithmetic="Stated start date")
    raw = build_ics([ev], job_id="j2", lang="en")
    assert "\r\n" in raw
    stripped = raw.replace("\r\n", "")
    assert "\n" not in stripped and "\r" not in stripped


@pytest.mark.unit
def test_alarms_present():
    from pipeline.dates import DateEvent, build_ics

    ev = DateEvent(key="tenant_last_notice", title="Last notice date", english_title="Last notice date", date="2027-03-01", arithmetic="End date minus 60 days")
    raw = build_ics([ev], job_id="j3", lang="en")
    cal = icalendar.Calendar.from_ical(raw)
    alarms = [c for c in cal.walk() if c.name == "VALARM"]
    triggers = {c["TRIGGER"].dt for c in alarms}
    assert timedelta(days=-7) in triggers
    assert timedelta(days=-1) in triggers
