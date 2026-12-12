import unittest

from eval.ocr_cer import cer
from eval.run_eval import macro_f1, score


class TestEvalMath(unittest.TestCase):
    def test_score_counts_tp_fp_fn(self):
        exp = [{"clause": 7, "label": "CONFLICTS_WITH_BINDING_LAW", "entry_ids_any": ["CA-74"]},
               {"clause": 9, "label": "DEPARTS_FROM_BENCHMARK", "entry_ids_any": ["MTA-17"]}]
        preds = [{"clause": 7, "label": "CONFLICTS_WITH_BINDING_LAW", "ids": ["CA-74"]},
                 {"clause": 3, "label": "DEPARTS_FROM_BENCHMARK", "ids": ["MTA-11-1"]}]
        s = score([(preds, exp)])["ALL"]
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (1, 1, 1))
        self.assertEqual(s["precision"], 0.5)

    def test_wrong_label_is_not_a_match(self):
        exp = [{"clause": 7, "label": "CONFLICTS_WITH_BINDING_LAW", "entry_ids_any": ["CA-74"]}]
        preds = [{"clause": 7, "label": "ONE_SIDED_VS_REFERENCE", "ids": ["CA-74"]}]
        self.assertEqual(score([(preds, exp)])["ALL"]["tp"], 0)

    def test_macro_f1(self):
        self.assertEqual(macro_f1([("a", "a"), ("b", "b")]), 1.0)
        self.assertEqual(macro_f1([("a", "b"), ("b", "a")]), 0.0)

    def test_cer(self):
        self.assertEqual(cer("abc", "abc"), 0)
        self.assertAlmostEqual(cer("abcd", "abxd"), 0.25)


if __name__ == "__main__":
    unittest.main()
