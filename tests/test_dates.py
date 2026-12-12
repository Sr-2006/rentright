"""Tests for WP-23 key dates (`pipeline/dates.py`)."""
from datetime import date
from pathlib import Path

import pytest

from pipeline.llm.fake import FakeLLM
from pipeline.models import Terms
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")


@pytest.mark.unit
def test_sample_dates_golden():
    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        current_year=2026,
    )
    by_key = {d.key: d for d in rep.dates}
    assert by_key["start"].date == "2026-06-01"
    assert by_key["end"].date == "2027-04-30"
    assert by_key["lock_in_end"].date == "2026-12-01"
    assert by_key["tenant_last_notice"].date == "2027-03-01"
    assert by_key["landlord_last_notice"].date == "2027-03-31"
    assert by_key["first_rent_increase"].date == "2027-06-01"
    assert "renewal_decision" not in by_key  # sample has no renewal_notice_days
    for ev in rep.dates:
        assert ev.arithmetic, f"Missing arithmetic on {ev.key}"
    assert "60 days" in by_key["tenant_last_notice"].arithmetic


@pytest.mark.unit
def test_month_end_rollover():
    from pipeline.dates import add_months_clamped, build_key_dates

    assert add_months_clamped(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months_clamped(date(2026, 3, 31), 1) == date(2026, 4, 30)
    dates = build_key_dates(Terms(start_date="2026-01-31", lock_in_months=1))
    lock_ev = next(d for d in dates if d.key == "lock_in_end")
    assert lock_ev.date == "2026-02-28"


@pytest.mark.unit
def test_leap_year():
    from pipeline.dates import add_months_clamped, build_key_dates

    assert add_months_clamped(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert add_months_clamped(date(2024, 2, 29), 12) == date(2025, 2, 28)
    dates = build_key_dates(Terms(start_date="2024-02-29", escalation_pct=5.0))
    esc_ev = next(d for d in dates if d.key == "first_rent_increase")
    assert esc_ev.date == "2025-02-28"


@pytest.mark.unit
def test_missing_inputs_produce_no_event():
    from pipeline.dates import build_key_dates

    assert build_key_dates(Terms()) == []
    partial = build_key_dates(Terms(start_date="2026-06-01", end_date="2027-04-30"))
    keys = {d.key for d in partial}
    assert keys == {"start", "end"}


@pytest.mark.unit
def test_notice_date_before_end_date():
    from pipeline.dates import build_key_dates

    dates = build_key_dates(
        Terms(
            start_date="2026-06-01",
            end_date="2027-04-30",
            tenant_notice_days=60,
            landlord_notice_days=30,
            renewal_notice_days=45,
        )
    )
    by_key = {d.key: d for d in dates}
    end_d = date.fromisoformat(by_key["end"].date)
    assert date.fromisoformat(by_key["tenant_last_notice"].date) < end_d
    assert date.fromisoformat(by_key["landlord_last_notice"].date) < end_d
    assert date.fromisoformat(by_key["renewal_decision"].date) < end_d
