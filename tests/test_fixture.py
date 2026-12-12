import json
import unittest
from pathlib import Path

from pipeline import rules
from pipeline.gate import evaluate
from pipeline.models import Flag, GateInput, Terms
from pipeline.validator import validate

FIX = Path(__file__).parent / "fixtures"


class TestSampleFixture(unittest.TestCase):
    """Keeps sample_expected.json consistent with the gate, rules and validator."""

    @classmethod
    def setUpClass(cls):
        cls.exp = json.loads((FIX / "sample_expected.json").read_text(encoding="utf-8"))
        cls.gate = evaluate(GateInput(**cls.exp["gate_input"]))

    def test_gate(self):
        self.assertEqual(self.gate.status.value, self.exp["expected_gate"])

    def test_expected_flags_pass_validator(self):
        for f in self.exp["expected_flags"]:
            options = [f] + ([f["also_acceptable"]] if "also_acceptable" in f else [])
            for o in options:
                v = validate(Flag(o["label"], o["entry_ids_any"][:1], "x"), self.gate.status)
                self.assertTrue(v.ok, f"clause {f['clause']}: {v.errors}")

    def test_rule_flags_match_expected(self):
        t = self.exp["expected_terms"]
        terms = Terms(monthly_rent=t["monthly_rent"], deposit=t["deposit"], term_months=t["term_months"],
                      tenant_notice_days=t["tenant_notice_days"], landlord_notice_days=t["landlord_notice_days"],
                      late_fee_annual_pct=t["late_fee_annual_pct"], holdover_rent_multiple=t["holdover_rent_multiple"],
                      tenant_repair_items=t["tenant_repair_items_include"])
        got = {(f.label, f.entry_ids[0]) for f in rules.run_all(terms, self.gate.status)}
        want = {(f["label"], f["entry_ids_any"][0]) for f in self.exp["expected_flags"] if f["source"] == "rule"}
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
