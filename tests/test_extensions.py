import json
import re
import unittest
from pathlib import Path

from pipeline.lawset import default_lawset, default_refset
from pipeline.models import Flag, GateStatus
from pipeline.validator import validate
from pipeline.wording import find_vague

FIX = Path(__file__).parent / "fixtures"


def clauses(text: str) -> dict[int, str]:
    parts = re.split(r"\n\s*(\d+)\.\s+", "\n" + text)
    return {int(parts[i]): parts[i + 1].split("\n\n")[0] for i in range(1, len(parts) - 1, 2)}


class TestReferencePatterns(unittest.TestCase):
    def test_law_set_untouched(self):
        self.assertEqual(len(default_lawset().entries), 44)
        self.assertEqual(len(default_refset().patterns), 5)

    def test_reference_pattern_accepted_for_one_sided(self):
        f = Flag("ONE_SIDED_VS_REFERENCE", ["REF-LIABILITY-WAIVER"], "x", category="maintenance_repairs")
        self.assertTrue(validate(f, GateStatus.UNCERTAIN).ok)

    def test_reference_pattern_rejected_for_other_labels(self):
        for label in ("CONFLICTS_WITH_BINDING_LAW", "DEPARTS_FROM_LEGAL_DEFAULT", "DEPARTS_FROM_BENCHMARK"):
            self.assertFalse(validate(Flag(label, ["REF-DISPUTE-FORUM"], "x"), GateStatus.APPLIES).ok)

    def test_unknown_reference_rejected(self):
        self.assertFalse(validate(Flag("ONE_SIDED_VS_REFERENCE", ["REF-NOPE"], "x"), GateStatus.APPLIES).ok)

    def test_reference_category_checked(self):
        f = Flag("ONE_SIDED_VS_REFERENCE", ["REF-DISPUTE-FORUM"], "x", category="security_deposit")
        self.assertFalse(validate(f, GateStatus.APPLIES).ok)

    def test_illegal_wording_blocked(self):
        f = Flag("ONE_SIDED_VS_REFERENCE", ["REF-LIABILITY-WAIVER"], "This waiver is illegal.")
        self.assertFalse(validate(f, GateStatus.APPLIES).ok)


class TestWording(unittest.TestCase):
    def test_finds_phrases_with_offsets(self):
        text = "The Lessor may revise charges from time to time at his sole discretion."
        notes = find_vague(text, 0)
        self.assertEqual([n.phrase for n in notes], ["from time to time", "sole discretion"])
        self.assertEqual(text[notes[0].start:notes[0].end], "from time to time")

    def test_no_partial_word_matches(self):
        self.assertEqual(find_vague("This is unreasonable.", 0), [])

    def test_sample_agreement_notes_match_expected(self):
        exp = json.loads((FIX / "sample_expected.json").read_text(encoding="utf-8"))
        cl = clauses((FIX / "sample_agreement.txt").read_text(encoding="utf-8"))
        got = {(i, n.phrase) for i, t in cl.items() for n in find_vague(t, i)}
        want = {(w["clause"], w["phrase"]) for w in exp["expected_wording_notes"]}
        self.assertEqual(got, want)


if __name__ == "__main__":
    unittest.main()
