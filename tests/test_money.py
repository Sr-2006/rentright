"""Tests for WP-22 money view (`pipeline/money.py`)."""
import ast
import operator
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from i18n.languages import TRANSLATED
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from pipeline.models import Terms
from pipeline.run import Answers, analyse
from pipeline.splitter import split
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_TEXT = (ROOT / "tests" / "fixtures" / "sample_agreement.txt").read_text(encoding="utf-8")

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}


def _eval_formula(expr: str) -> float:
    """Safely evaluate simple arithmetic formulas like `250000 + 25000` or `round(25000 * 1.05)`."""
    node = ast.parse(expr, mode="eval").body

    def _ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](_ev(n.left), _ev(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -_ev(n.operand)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "round":
            return float(round(_ev(n.args[0])))
        raise AssertionError(f"Unsupported formula AST: {expr!r}")

    return float(_ev(node))


@pytest.mark.unit
def test_sample_agreement_golden():
    from pipeline.money import build_money_view

    rep = analyse(
        SAMPLE_TEXT,
        Answers(area="bengaluru", completion_year=2019),
        FakeLLM(responder),
        FakeTranslator(),
        "en",
        current_year=2026,
    )
    assert any("not a prediction" in (rep.money_note or "").lower() for _ in [0])
    by_key = {m.key: m for m in rep.money}
    assert by_key["cash_before_move_in"].amount == 275000
    assert by_key["deposit_months"].amount == 10.0
    assert by_key["lock_in_commitment"].amount == 150000
    assert by_key["late_fee_one_month"].amount == 500
    assert by_key["holdover_monthly"].amount == 50000

    # Escalation schedule check (25,000 Year 1 -> 26,250 Year 2 at 5%)
    mv = build_money_view(
        Terms(monthly_rent=25000, deposit=250000, term_months=24, escalation_pct=5.0),
        clauses=split(SAMPLE_TEXT),
    )
    sched = next(m for m in mv.lines if m.key == "rent_schedule")
    assert sched.yearly_schedule[0]["monthly_rent"] == 25000
    assert sched.yearly_schedule[1]["monthly_rent"] == 26250


@pytest.mark.unit
def test_unknown_inputs_yield_no_line():
    from pipeline.money import build_money_view

    mv = build_money_view(Terms())
    assert mv.lines == []


@pytest.mark.unit
def test_escalation_compounds_annually():
    from pipeline.money import build_money_view

    mv = build_money_view(Terms(monthly_rent=20000, term_months=36, escalation_pct=10.0))
    sched = next(m for m in mv.lines if m.key == "rent_schedule")
    rents = [row["monthly_rent"] for row in sched.yearly_schedule]
    assert rents == [20000, 22000, 24200]


@pytest.mark.unit
def test_early_exit_scenarios_only_when_clauses_exist():
    from pipeline.money import build_money_view

    plain = split("1. Monthly rent is Rs 20,000. 2. Security deposit is Rs 1,00,000.")
    mv_plain = build_money_view(Terms(monthly_rent=20000, deposit=100000), clauses=plain)
    keys_plain = {m.key for m in mv_plain.lines}
    assert "early_exit_forfeiture" not in keys_plain
    assert "notice_shortfall" not in keys_plain
    assert "holdover_monthly" not in keys_plain

    forf_clauses = split(
        "1. Monthly rent is Rs 20,000. 2. Deposit of Rs 1,00,000 shall be forfeited on early exit."
    )
    mv_forf = build_money_view(
        Terms(monthly_rent=20000, deposit=100000, tenant_notice_days=60, holdover_rent_multiple=2.0),
        clauses=forf_clauses,
    )
    by_key = {m.key: m for m in mv_forf.lines}
    assert "early_exit_forfeiture" in by_key
    assert "forfeited" not in by_key["early_exit_forfeiture"].note.lower() or "agreement says" in by_key["early_exit_forfeiture"].note.lower()
    assert by_key["notice_shortfall"].amount == 40000
    assert by_key["holdover_monthly"].amount == 40000


@pytest.mark.property
@given(
    rent=st.one_of(st.none(), st.integers(min_value=500, max_value=500000)),
    deposit=st.one_of(st.none(), st.integers(min_value=0, max_value=5000000)),
    term=st.one_of(st.none(), st.integers(min_value=1, max_value=120)),
    lock_in=st.one_of(st.none(), st.integers(min_value=0, max_value=60)),
    esc=st.one_of(st.none(), st.floats(min_value=0.0, max_value=50.0, allow_nan=False, allow_infinity=False)),
    notice=st.one_of(st.none(), st.integers(min_value=0, max_value=180)),
    holdover=st.one_of(st.none(), st.floats(min_value=1.0, max_value=10.0, allow_nan=False, allow_infinity=False)),
)
@settings(max_examples=40)
def test_no_negative_or_nan(rent, deposit, term, lock_in, esc, notice, holdover):
    from pipeline.money import build_money_view

    t = Terms(
        monthly_rent=float(rent) if rent is not None else None,
        deposit=float(deposit) if deposit is not None else None,
        term_months=term,
        lock_in_months=lock_in,
        escalation_pct=esc,
        tenant_notice_days=notice,
        holdover_rent_multiple=holdover,
    )
    mv = build_money_view(t)
    for line in mv.lines:
        assert line.amount == line.amount  # not NaN
        assert line.amount >= 0


@pytest.mark.unit
def test_formula_text_matches_numbers():
    from pipeline.money import build_money_view

    t = Terms(
        monthly_rent=25000,
        deposit=250000,
        brokerage=15000,
        term_months=24,
        lock_in_months=6,
        tenant_notice_days=60,
        escalation_pct=5.0,
        late_fee_annual_pct=24.0,
        holdover_rent_multiple=2.0,
        exit_fixed_charge=25000,
    )
    mv = build_money_view(t, clauses=split(SAMPLE_TEXT))
    for line in mv.lines:
        if line.formula:
            got = _eval_formula(line.formula)
            assert abs(got - float(line.amount)) <= 0.05, f"{line.key}: {line.formula} -> {got} != {line.amount}"


@pytest.mark.unit
def test_indian_grouping_and_locale_digits():
    from pipeline.money import format_inr

    assert format_inr(275000, "en") == "₹2,75,000"
    assert format_inr(1234567, "en") == "₹12,34,567"
    kn = format_inr(275000, "kn")
    assert "೨" in kn and "೭" in kn and "೫" in kn
    for code in TRANSLATED:
        s = format_inr(25000, code)
        assert s.startswith("₹")
