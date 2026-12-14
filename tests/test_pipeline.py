import json
import unittest
from pathlib import Path

from pipeline.demo import demo_responder
from pipeline.llm.fake import FakeLLM
from pipeline.masking import mask
from pipeline.run import Answers, analyse
from pipeline.splitter import split
from tests.fixtures.sample_llm import responder

FIX = Path(__file__).parent / "fixtures"
TEXT = (FIX / "sample_agreement.txt").read_text(encoding="utf-8")
EXP = json.loads((FIX / "sample_expected.json").read_text(encoding="utf-8"))
ANS = Answers(area="bengaluru", completion_year=2019, monthly_rent=None)


def flags_by_clause(report):
    return {(int(c.number), f.label, tuple(x.id for x in f.citations))
            for c in report.clauses if c.number for f in c.flags}


class TestSplitter(unittest.TestCase):
    def test_sample_has_17_clauses_plus_preamble_and_end(self):
        cl = split(mask(TEXT).text)
        body = [c for c in cl if c.kind == "clause"]
        self.assertEqual([c.number for c in body], [str(i) for i in range(1, 18)])
        self.assertEqual(cl[0].kind, "preamble")
        self.assertEqual(cl[-1].kind, "end")
        self.assertTrue(body[6].text.startswith("7. There shall be a lock-in"))

    def test_unnumbered_text_falls_back_to_paragraphs(self):
        cl = split("Agreement between two people.\n\nThe rent is Rs. 10,000.\n\nThe deposit is Rs. 20,000.")
        self.assertEqual(len(cl), 3)
        self.assertEqual(cl[0].kind, "preamble")


class TestSampleAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.llm = FakeLLM(responder)
        cls.report = analyse(TEXT, ANS, cls.llm, current_year=2026)

    def test_gate(self):
        self.assertEqual(self.report.gate.status, EXP["expected_gate"])

    def test_every_expected_flag_and_nothing_else(self):
        got = flags_by_clause(self.report)
        for f in EXP["expected_flags"]:
            options = [f] + ([f["also_acceptable"]] if "also_acceptable" in f else [])
            hit = any(c == f["clause"] and lab == o["label"] and set(ids) & set(o["entry_ids_any"])
                      for c, lab, ids in got for o in options)
            self.assertTrue(hit, f"missing expected flag on clause {f['clause']}: {got}")
        self.assertEqual(len(got), len(EXP["expected_flags"]), got)

    def test_must_not_flag(self):
        got = flags_by_clause(self.report)
        for m in EXP["must_not_flag"]:
            if "clause" in m:
                self.assertFalse(any(c == m["clause"] for c, _, _ in got), m)
            else:
                cited = {i for _, _, ids in got for i in ids}
                self.assertFalse(any(i.startswith(m["entry_prefix"]) for i in cited))

    def test_key_facts(self):
        kf, et = self.report.key_facts, EXP["expected_terms"]
        for k in ("monthly_rent", "deposit", "start_date", "end_date", "lock_in_months", "escalation_pct",
                  "renewal", "tenant_notice_days", "landlord_notice_days"):
            self.assertEqual(getattr(kf, k), et[k], k)
        self.assertEqual(kf.deposit_months, 10.0)
        self.assertEqual(kf.late_fee_annual_pct, 24)

    def test_wording_notes(self):
        got = {(int(c.number), n.phrase) for c in self.report.clauses if c.number for n in c.notes}
        self.assertEqual(got, {(w["clause"], w["phrase"]) for w in EXP["expected_wording_notes"]})

    def test_llm_flags_have_verbatim_evidence(self):
        for c in self.report.clauses:
            for f in c.flags:
                if f.source == "llm":
                    self.assertEqual(c.text[f.span[0]:f.span[1]], f.evidence)

    def test_no_personal_data_reached_the_model(self):
        sent = "\n".join(u for _, u in self.llm.prompts)
        for secret in EXP["expected_masking"]:
            self.assertNotIn(secret, sent)

    def test_clause_offsets_point_into_original_text(self):
        c7 = next(c for c in self.report.clauses if c.number == "7")
        self.assertTrue(TEXT[c7.start:c7.end].startswith("7. There shall be a lock-in"))

    def test_summary_counts(self):
        s = self.report.summary
        self.assertEqual(s.attention + s.noting + s.standard, 17)
        self.assertEqual(s.attention, 6)  # clauses 5, 7, 8, 15, 16, 17
        self.assertEqual(s.noting, 5)     # clauses 3, 6, 9, 10, 11


class TestDemoModel(unittest.TestCase):
    def test_demo_model_finds_most_sample_issues(self):
        llm = FakeLLM(demo_responder)
        report = analyse(TEXT, ANS, llm, current_year=2026)
        got = flags_by_clause(report)
        expected = {(f["clause"], f["label"]) for f in EXP["expected_flags"]}
        found = {(c, lab) for c, lab, _ in got}
        self.assertEqual(expected, found)
        self.assertFalse(any(pid == "explain" for pid, _ in llm.prompts))

    def test_judge_hint_reused_and_illegal_word_blocked(self):
        from pipeline.explain import explain
        from pipeline.judge import judge_clause
        from pipeline.models import Flag, GateStatus
        from pipeline.splitter import Clause

        calls = []

        def fake(pid, user):
            calls.append(pid)
            return {
                "label": "DEPARTS_FROM_BENCHMARK",
                "entry_ids": ["MTA-21"],
                "reason": "Landlord may terminate on arbitrary notice.",
                "evidence": "without any reason",
                "what_it_says": "This lets the landlord end the tenancy without any reason.",
                "ask": "Can eviction require a statutory ground?",
            }

        c = Clause(index=1, kind="clause", number="1",
                   text="The landlord may evict the tenant without any reason.",
                   start=0, end=52, category="eviction_default")
        f = judge_clause(c, GateStatus.DOES_NOT_APPLY, FakeLLM(fake))
        self.assertIsNotNone(f)
        self.assertIsNotNone(f.explanation_hint)
        ex = explain(f, c.text, FakeLLM(fake))
        self.assertEqual(calls, ["judge"])
        self.assertEqual(ex.what_it_says, "This lets the landlord end the tenancy without any reason.")

        bad_flag = Flag("DEPARTS_FROM_BENCHMARK", ["MTA-21"], "One-sided eviction.",
                        explanation_hint=("This clause is illegal here.", "Benchmark rule.", "Ask to remove?"))
        ex_bad = explain(bad_flag, c.text, FakeLLM(fake))
        self.assertNotIn("illegal", ex_bad.what_it_says.lower())

        skipped = judge_clause(
            Clause(index=2, kind="clause", number="2", text="Deposit is 5 months rent.",
                   start=0, end=25, category="security_deposit"),
            GateStatus.DOES_NOT_APPLY, FakeLLM(fake), skip_entry_ids={"MTA-11-1"},
        )
        self.assertIsNone(skipped)


if __name__ == "__main__":
    unittest.main()
