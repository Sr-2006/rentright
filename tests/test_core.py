import itertools
import subprocess
import sys
import unittest
from pathlib import Path

from pipeline.gate import evaluate
from pipeline.lawset import default_lawset
from pipeline.models import Flag, GateInput, GateStatus, Terms
from pipeline import rules
from pipeline.validator import validate


class TestLawSet(unittest.TestCase):
    def test_loads_and_retrieves_by_category(self):
        ls = default_lawset()
        self.assertEqual(len(ls.entries), 44)
        ids = {e["id"] for e in ls.by_category("landlord_entry")}
        self.assertEqual(ids, {"TPA-108m", "KRA-48-3", "TPA-108c", "MTA-17"})


class TestGate(unittest.TestCase):
    def test_new_bengaluru_flat_is_excluded(self):
        r = evaluate(GateInput(area="bengaluru", monthly_rent=25000, completion_year=2018))
        self.assertEqual(r.status, GateStatus.DOES_NOT_APPLY)
        self.assertIn("KRA-2-3f", [eid for eid, _ in r.reasons])

    def test_old_bengaluru_building_high_rent_is_likely_not(self):
        r = evaluate(GateInput(area="bengaluru", monthly_rent=25000, completion_year=1995))
        self.assertEqual(r.status, GateStatus.LIKELY_NOT)

    def test_unknown_age_is_uncertain(self):
        r = evaluate(GateInput(area="other_corporation", monthly_rent=3000, completion_year=None))
        self.assertEqual(r.status, GateStatus.UNCERTAIN)

    def test_old_cheap_room_stays_uncertain(self):
        r = evaluate(GateInput(area="other_corporation", monthly_rent=3000, completion_year=1980))
        # rent near ceiling -> standard rent unknown -> still uncertain, never a confident 'applies'
        self.assertEqual(r.status, GateStatus.UNCERTAIN)

    def test_government_landlord_excluded(self):
        r = evaluate(GateInput(area="other_corporation", monthly_rent=1500, completion_year=1970,
                               landlord_type="government"))
        self.assertEqual(r.status, GateStatus.DOES_NOT_APPLY)

    def test_office_excluded_small_shop_not(self):
        office = evaluate(GateInput(area="other_corporation", monthly_rent=1500, completion_year=1970, use="commercial",
                                    plinth_area_sqm=60))
        self.assertEqual(office.status, GateStatus.DOES_NOT_APPLY)
        shop = evaluate(GateInput(area="other_corporation", monthly_rent=1500, completion_year=1970, use="commercial",
                                  plinth_area_sqm=12))
        self.assertNotEqual(shop.status, GateStatus.DOES_NOT_APPLY)

    def test_notification_note_always_present(self):
        r = evaluate(GateInput(area="bengaluru", monthly_rent=25000, completion_year=2018))
        self.assertEqual(r.reasons[-1][0], "KRA-2-3h")


class TestRules(unittest.TestCase):
    def test_typical_bengaluru_agreement(self):
        t = Terms(monthly_rent=20000, deposit=200000, term_months=11, tenant_notice_days=60, landlord_notice_days=30)
        labels = {f.entry_ids[0]: f.label for f in rules.run_all(t, GateStatus.DOES_NOT_APPLY)}
        self.assertEqual(labels, {"MTA-11-1": "DEPARTS_FROM_BENCHMARK", "TPA-106": "ONE_SIDED_VS_REFERENCE"})

    def test_two_year_unregistered_lease(self):
        flags = rules.registration(Terms(term_months=24), GateStatus.DOES_NOT_APPLY)
        self.assertEqual(flags[0].label, "CONFLICTS_WITH_BINDING_LAW")
        self.assertIn("no registration is mentioned", flags[0].message)

    def test_kra_rules_silent_unless_act_applies(self):
        t = Terms(monthly_rent=10000, late_fee_annual_pct=24, brokerage=10000)
        self.assertEqual(rules.late_fee(t, GateStatus.LIKELY_NOT), [])
        self.assertEqual(rules.brokerage(t, GateStatus.UNCERTAIN), [])
        self.assertEqual(len(rules.late_fee(t, GateStatus.APPLIES)), 1)

    def test_repair_split_switches_to_benchmark(self):
        t = Terms(tenant_repair_items=["structural", "taps"])
        self.assertEqual(rules.repair_split(t, GateStatus.APPLIES)[0].entry_ids, ["KRA-47"])
        self.assertEqual(rules.repair_split(t, GateStatus.UNCERTAIN)[0].entry_ids, ["MTA-15-2-6"])


class TestValidator(unittest.TestCase):
    def test_every_rule_flag_passes_validation_in_every_gate_state(self):
        t = Terms(monthly_rent=10000, deposit=100000, term_months=24, tenant_notice_days=60,
                  landlord_notice_days=15, late_fee_annual_pct=24, brokerage=10000,
                  holdover_rent_multiple=6, tenant_repair_items=["structural", "wiring"])
        for gate in GateStatus:
            for f in rules.run_all(t, gate):
                v = validate(f, gate)
                self.assertTrue(v.ok, f"{gate} {f.entry_ids}: {v.errors}")

    def test_rejects_unknown_entry(self):
        v = validate(Flag("ONE_SIDED_VS_REFERENCE", ["KRA-99"], "x"), GateStatus.APPLIES)
        self.assertFalse(v.ok)

    def test_rejects_benchmark_as_conflict(self):
        v = validate(Flag("CONFLICTS_WITH_BINDING_LAW", ["MTA-11-1"], "x"), GateStatus.APPLIES)
        self.assertFalse(v.ok)

    def test_rejects_kra_citation_when_gate_not_applies(self):
        v = validate(Flag("CONFLICTS_WITH_BINDING_LAW", ["KRA-27"], "x"), GateStatus.UNCERTAIN)
        self.assertFalse(v.ok)

    def test_rejects_default_rule_as_conflict(self):
        v = validate(Flag("CONFLICTS_WITH_BINDING_LAW", ["TPA-106"], "x"), GateStatus.APPLIES)
        self.assertFalse(v.ok)

    def test_rejects_word_illegal_on_benchmark(self):
        v = validate(Flag("DEPARTS_FROM_BENCHMARK", ["MTA-11-1"], "This deposit is illegal."), GateStatus.APPLIES)
        self.assertFalse(v.ok)

    def test_rejects_wrong_category(self):
        v = validate(Flag("DEPARTS_FROM_BENCHMARK", ["MTA-11-1"], "x", category="landlord_entry"),
                     GateStatus.APPLIES)
        self.assertFalse(v.ok)

    def test_warns_on_unverified_entry(self):
        v = validate(Flag("CONFLICTS_WITH_BINDING_LAW", ["TPA-107"], "x"), GateStatus.UNCERTAIN)
        self.assertTrue(v.ok)
        self.assertTrue(v.warnings)


class TestPython311Compatibility(unittest.TestCase):
    """pyproject sets requires-python >= 3.11, but CI and dev machines may run 3.13,
    where backslashes inside f-string expressions are legal (PEP 701). They are a
    SyntaxError on 3.11, so nothing catches them here except this test."""

    def test_no_backslash_in_fstring_expressions(self):
        root = Path(__file__).parent.parent
        r = subprocess.run([sys.executable, "tools/check_py311.py"], cwd=root,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_requires_python_is_declared(self):
        txt = (Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("requires-python", txt)


if __name__ == "__main__":
    unittest.main()
