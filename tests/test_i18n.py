import json
import re
import unittest
from pathlib import Path
from typing import ClassVar

from i18n.languages import LANGUAGES, TRANSLATED, detect
from i18n.translate import (
    LABELS,
    PENDING_LABELS,
    SHARE_HEADING,
    TERMS,
    BaseTranslator,
    FakeTranslator,
    glossary_misses,
    protect,
    restore,
)
from pipeline.llm.fake import FakeLLM
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

FIX = Path(__file__).parent / "fixtures"
TEXT = (FIX / "sample_agreement.txt").read_text(encoding="utf-8")
WEB_I18N = Path(__file__).parent.parent / "web" / "i18n"


def sample_report():
    return analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), current_year=2026)


class DropTokens(BaseTranslator):
    def _translate_batch(self, sentences, src, tgt):
        return [s.replace("QZ0ZQ", "") for s in sentences]


class TestLanguageRegistry(unittest.TestCase):
    def test_five_translated_languages_plus_english(self):
        self.assertEqual(set(LANGUAGES), {"en", "kn", "hi", "te", "ta", "ml"})
        self.assertEqual(set(TRANSLATED), {"kn", "hi", "te", "ta", "ml"})
        self.assertIsNone(LANGUAGES["en"].indictrans)
        for code in TRANSLATED:
            self.assertTrue(LANGUAGES[code].indictrans, code)
            self.assertEqual(len(LANGUAGES[code].digits), 10, code)

    def test_scripts_do_not_overlap(self):
        ranges = [lg.script for lg in LANGUAGES.values() if lg.script]
        for i, a in enumerate(ranges):
            for b in ranges[i + 1:]:
                self.assertTrue(a[1] < b[0] or b[1] < a[0], f"{a} overlaps {b}")

    def test_detects_each_script(self):
        samples = {"kn": "ಬಾಡಿಗೆ ಒಪ್ಪಂದ", "hi": "किराया अनुबंध", "te": "అద్దె ఒప్పందం",
                   "ta": "வாடகை ஒப்பந்தம்", "ml": "വാടക കരാർ"}
        for code, text in samples.items():
            self.assertEqual(detect(text).code, code, text)
        self.assertIsNone(detect("Rental agreement for a flat in Bengaluru."))

    def test_each_script_digits_become_ascii(self):
        for code in TRANSLATED:
            lg = LANGUAGES[code]
            self.assertEqual(lg.to_ascii_digits(lg.digits), "0123456789", code)

    def test_digits_belong_to_their_own_script(self):
        # to_ascii_digits maps positionally, so it cannot catch a digit borrowed from
        # another script. Check each one sits inside its language's own Unicode block.
        for code in TRANSLATED:
            lg = LANGUAGES[code]
            lo, hi = lg.script
            for n, d in enumerate(lg.digits):
                self.assertTrue(lo <= d <= hi,
                                f"{code} digit {n} is {d!r} (U+{ord(d):04X}), outside "
                                f"U+{ord(lo):04X}-U+{ord(hi):04X}")

    def test_all_digits_has_no_duplicates(self):
        from i18n.languages import ALL_DIGITS
        self.assertEqual(len(ALL_DIGITS), len(set(ALL_DIGITS)))
        self.assertEqual(len(ALL_DIGITS), 10 * len(TRANSLATED))

    def test_ocr_pack_per_translated_language(self):
        from i18n.languages import OCR_PACKS
        self.assertEqual(set(OCR_PACKS), {LANGUAGES[c].tesseract for c in TRANSLATED})
        self.assertIsNone(LANGUAGES["en"].tesseract)


class TestGlossary(unittest.TestCase):
    def test_every_term_covers_every_language(self):
        for en, forms in TERMS.items():
            self.assertEqual(set(forms), set(TRANSLATED), f"term {en!r}")
            for code, word in forms.items():
                self.assertTrue(word.strip(), f"{en!r} is blank in {code}")

    def test_every_flag_label_covers_every_language(self):
        from pipeline.report import LABEL_TEXT
        self.assertEqual(set(LABELS), set(LABEL_TEXT.values()))
        for label, forms in LABELS.items():
            self.assertEqual(set(forms), set(TRANSLATED), f"label {label!r}")

    def test_share_heading_covers_every_language(self):
        self.assertEqual(set(SHARE_HEADING), set(TRANSLATED))

    def test_translations_are_marked_unreviewed_until_checked(self):
        meta = json.loads((Path(__file__).parent.parent / "i18n" / "glossary.json").read_text(encoding="utf-8"))
        self.assertEqual(set(meta["_meta"]["reviewed"]), set(TRANSLATED))


class TestUiStrings(unittest.TestCase):
    def test_every_language_has_every_english_key(self):
        en = json.loads((WEB_I18N / "en.json").read_text(encoding="utf-8"))
        keys = {k for k in en if not k.startswith("_")}
        for code in LANGUAGES:
            d = json.loads((WEB_I18N / f"{code}.json").read_text(encoding="utf-8"))
            self.assertEqual({k for k in d if not k.startswith("_")}, keys, f"{code}.json")

    def test_placeholders_match_english(self):
        def holders(s):
            return {p.split("}")[0] for p in s.split("{")[1:]}
        en = json.loads((WEB_I18N / "en.json").read_text(encoding="utf-8"))
        for code in LANGUAGES:
            d = json.loads((WEB_I18N / f"{code}.json").read_text(encoding="utf-8"))
            for k, v in en.items():
                if not k.startswith("_"):
                    self.assertEqual(holders(d[k]), holders(v), f"{code}.json {k}")

    def test_read_aloud_strings_are_gone(self):
        for code in LANGUAGES:
            d = json.loads((WEB_I18N / f"{code}.json").read_text(encoding="utf-8"))
            self.assertNotIn("read_aloud", d, code)
            self.assertNotIn("no_voice", d, code)


class TestProtection(unittest.TestCase):
    def test_tokens_survive_in_50_strings_in_every_language(self):
        r = sample_report()
        strings = []
        for c in r.clauses:
            for f in c.flags:
                strings += [f.message, f.explanation.why_it_matters, f.explanation.ask]
        strings += [r.gate.text, r.disclaimer, r.notifications_note,
                    "Rent Rs. 25,000/- due on 2026-06-05 under the Transfer of Property Act, 1882, s.106.",
                    "Late fee of 24% a year; see KRA-16 and ss.111, 114A.", "Deposit is 10.0 months' rent."]
        strings = (strings * 3)[:50]
        self.assertEqual(len(strings), 50)
        for code in TRANSLATED:
            t = FakeTranslator()
            for s in strings:
                _, found = protect(s)
                out = t.translate(s, code)
                for token in found:
                    self.assertIn(token, out, f"{code}: {s}")
            self.assertEqual(t.fallbacks, 0, code)

    def test_protect_restore_roundtrip(self):
        s = "Pay Rs. 2,50,000/- by 2026-06-01 (Indian Contract Act, 1872, s.74; MTA-11-1; 12%)."
        prot, found = protect(s)
        self.assertNotIn("2,50,000", prot)
        self.assertNotIn("Contract Act", prot)
        self.assertEqual(restore(prot, found), s)

    def test_lost_token_falls_back_to_english(self):
        t = DropTokens()
        s = "Deposit is 10 months' rent."
        self.assertEqual(t.translate(s, "hi"), s)
        self.assertEqual(t.fallbacks, 1)

    def test_glossary_misses(self):
        self.assertEqual(glossary_misses("The security deposit", "ಭದ್ರತಾ ಠೇವಣಿ", "kn"), [])
        self.assertIn("security deposit", glossary_misses("The security deposit", "ಹಣ", "kn"))
        self.assertEqual(glossary_misses("The security deposit", "सुरक्षा जमा", "hi"), [])
        self.assertIn("security deposit", glossary_misses("The security deposit", "पैसा", "hi"))

    def test_english_is_never_translated(self):
        t = FakeTranslator()
        self.assertEqual(t.translate("Deposit is 10 months' rent.", "en"), "Deposit is 10 months' rent.")

    def test_sentence_split_keeps_abbreviations(self):
        from i18n.translate import split_sentences
        self.assertEqual(split_sentences("Pay Rs. 25,000 under s. 106. Then Mr. Rao signs. Done."),
                         ["Pay Rs. 25,000 under s. 106.", "Then Mr. Rao signs.", "Done."])


class TestReportTranslation(unittest.TestCase):
    def test_report_in_each_language(self):
        for code in TRANSLATED:
            r = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), code,
                        current_year=2026)
            self.assertEqual(r.language, code)
            f = next(f for c in r.clauses for f in c.flags if f.label == "CONFLICTS_WITH_BINDING_LAW")
            self.assertEqual(f.label_text, PENDING_LABELS["May conflict with law (lawyer check pending)"][code], code)
            self.assertTrue(f.explanation.ask.startswith(f"[{LANGUAGES[code].native_name}]"), code)
            # citations are never translated
            self.assertEqual(f.citations[0].title, "Indian Contract Act, 1872, s.74")
            c3 = next(c for c in r.clauses if c.number == "3")
            self.assertIn("10.0", c3.flags[0].message, code)
            glossed = "".join(f.explanation.why_it_matters for c in r.clauses for f in c.flags)
            self.assertIn(TERMS["deposit"][code], glossed, code)

    def test_english_report_is_untouched(self):
        r = analyse(TEXT, Answers(completion_year=2019), FakeLLM(responder), FakeTranslator(), "en",
                    current_year=2026)
        self.assertEqual(r.language, "en")
        f = next(f for c in r.clauses for f in c.flags if f.label == "CONFLICTS_WITH_BINDING_LAW")
        self.assertEqual(f.label_text, "May conflict with law (lawyer check pending)")


class ScriptToEnglish(FakeTranslator):
    """Stands in for IndicTrans2 when reading an agreement written in an Indian script."""
    MAP: ClassVar[dict[str, str]] = {
        "ಭದ್ರತಾ ಠೇವಣಿ ರೂ. ೨,೦೦,೦೦೦.": "The Lessee has paid a security deposit of Rs. 2,00,000/-.",
        "ಮಾಸಿಕ ಬಾಡಿಗೆ ರೂ. ೨೦,೦೦೦.": "The Lessee shall pay a monthly rent of Rs. 20,000/-.",
        "सुरक्षा जमा रु. २,००,०००.": "The Lessee has paid a security deposit of Rs. 2,00,000/-.",
        "मासिक किराया रु. २०,०००.": "The Lessee shall pay a monthly rent of Rs. 20,000/-.",
    }

    def to_english(self, text, lang=None):
        body = text.strip()
        for prefix in ("೧. ", "೨. ", "१. ", "२. "):
            if body.startswith(prefix):
                body = body[len(prefix):]
                return prefix + self.MAP.get(body, super().to_english(body, lang))
        return self.MAP.get(body) or super().to_english(text, lang)


class TestAgreementInIndianScript(unittest.TestCase):
    CASES: ClassVar[dict[str, str]] = {
        "kn": "ಬಾಡಿಗೆ ಒಪ್ಪಂದ\n\n೧. ಭದ್ರತಾ ಠೇವಣಿ ರೂ. ೨,೦೦,೦೦೦.\n\n೨. ಮಾಸಿಕ ಬಾಡಿಗೆ ರೂ. ೨೦,೦೦೦.",
        "hi": "किराया अनुबंध\n\n१. सुरक्षा जमा रु. २,००,०००.\n\n२. मासिक किराया रु. २०,०००.",
    }

    def test_clauses_translated_before_analysis(self):
        from pipeline.demo import demo_responder
        for code, text in self.CASES.items():
            r = analyse(text, Answers(completion_year=2015), FakeLLM(demo_responder), ScriptToEnglish(),
                        current_year=2026)
            self.assertTrue(r.analysed_on_translation, code)
            c1 = r.clauses[1]
            self.assertEqual(c1.source_language, code)
            self.assertIsNotNone(c1.original_text, code)
            self.assertIn("security deposit", c1.text, code)
            self.assertEqual(r.key_facts.deposit_months, 10.0, code)
            self.assertTrue(any(f.citations[0].id == "MTA-11-1" for f in c1.flags), code)

    def test_without_translator_warns_naming_the_language(self):
        from pipeline.demo import demo_responder
        r = analyse("೧. ಭದ್ರತಾ ಠೇವಣಿ.\n\n೨. ಬಾಡಿಗೆ.", Answers(), FakeLLM(demo_responder))
        self.assertTrue(any("Kannada" in p for p in r.problems), r.problems)
        r = analyse("१. सुरक्षा जमा.\n\n२. किराया.", Answers(), FakeLLM(demo_responder))
        self.assertTrue(any("Hindi" in p for p in r.problems), r.problems)


class TestScopeNote(unittest.TestCase):
    def test_outside_karnataka_says_state_law_not_checked(self):
        r = analyse(TEXT, Answers(area="other", completion_year=2019), FakeLLM(responder), current_year=2026)
        self.assertIsNotNone(r.scope_note)
        self.assertIn("Karnataka", r.scope_note)

    def test_inside_karnataka_has_no_scope_note(self):
        r = analyse(TEXT, Answers(area="bengaluru", completion_year=2019), FakeLLM(responder), current_year=2026)
        self.assertIsNone(r.scope_note)


class TestReadAloudRemoved(unittest.TestCase):
    def test_tts_module_is_gone(self):
        self.assertFalse((Path(__file__).parent.parent / "i18n" / "tts.py").exists())

    def test_no_tts_route(self):
        from api.main import create_app
        paths = [getattr(r, "path", "") for r in create_app(llm=FakeLLM(responder)).routes]
        self.assertNotIn("/api/tts", paths)

    def test_no_speech_code_in_web_app(self):
        js = (Path(__file__).parent.parent / "web" / "app.js").read_text(encoding="utf-8")
        for banned in ("speechSynthesis", "SpeechSynthesisUtterance", "api/tts", "pickVoice"):
            self.assertNotIn(banned, js, banned)


class TestWP20SixLanguages(unittest.TestCase):
    ROOT = Path(__file__).parent.parent

    def test_key_and_placeholder_parity_all_languages(self):
        en = json.loads((self.ROOT / "web" / "i18n" / "en.json").read_text(encoding="utf-8"))
        en_keys = [k for k in en if not k.startswith("_")]
        self.assertGreaterEqual(len(en_keys), 105)
        for code in TRANSLATED:
            d = json.loads((self.ROOT / "web" / "i18n" / f"{code}.json").read_text(encoding="utf-8"))
            keys = [k for k in d if not k.startswith("_")]
            self.assertEqual(set(keys), set(en_keys), code)
            for k in en_keys:
                want = {p.split("}")[0] for p in en[k].split("{")[1:]}
                got = {p.split("}")[0] for p in d[k].split("{")[1:]}
                self.assertEqual(got, want, f"{code}.{k}")

    def test_new_server_texts_survive_translation_with_tokens_intact(self):
        from i18n.translate import FakeTranslator
        gaps = json.loads((self.ROOT / "data" / "gaps.json").read_text(encoding="utf-8"))["gaps"]
        myths = json.loads((self.ROOT / "data" / "myths.json").read_text(encoding="utf-8"))["myths"]
        samples = [
            "Rs. 25,000/- rent and Rs. 2,50,000/- deposit under MTA-11-1.",
            "End date (2027-04-30) minus 60 days notice under TPA-106.",
            "Escalation of 5% yearly capped after 12 months under KRA-9-10.",
            "Late fee at 24% per annum exceeds Karnataka Rent Act, 1999, s.16.",
            "Brokerage Rs. 15,000/- under KRA-R20.",
            "Transfer of Property Act, 1882, s.107 requires registration above 11 months.",
            "Model Tenancy Act, 2021, s.11 allows up to 2 months security deposit.",
            "Agreement start date 2026-06-01 to 2027-04-30 in Bengaluru.",
            "Forfeiture of Rs. 2,50,000/- on early exit under CA-74.",
            "Holding over charge at 2x rent under TPA-116-MTA-23.",
            "Monthly rent due on day 5 each month (2026-06-05) via NEFT.",
        ]
        for g in gaps:
            samples.append(g["why_it_matters"])
            samples.append(g["ask"])
        for m in myths:
            samples.append(m["verdict_text"])
        samples = samples[:50]
        self.assertEqual(len(samples), 50)
        tr = FakeTranslator()
        for text in samples:
            for code in TRANSLATED:
                out = tr.translate(text, code)
                self.assertTrue(out.startswith("["), (code, out))
                for tok in re.findall(r"(?:KRA|TPA|MTA|CA|RA)-[A-Za-z0-9-]+|\d{4}-\d{2}-\d{2}|Rs\.?\s?[\d,]+(?:/-)?", text):
                    self.assertIn(tok, out, f"{tok} lost in {code}")

    def test_glossary_covers_new_terms(self):
        gloss = json.loads((self.ROOT / "i18n" / "glossary.json").read_text(encoding="utf-8"))["terms"]
        required = (
            "lock-in", "holdover", "deposit refund", "inventory", "escalation",
            "renewal notice", "brokerage", "painting charges", "wear and tear",
            "sub-let", "registration", "stamp duty", "calendar", "negotiation",
        )
        for term in required:
            self.assertIn(term, gloss, f"Missing glossary term {term!r}")
            for code in TRANSLATED:
                self.assertTrue(gloss[term].get(code), f"Missing {code} for glossary term {term!r}")

    def test_no_reviewed_flag_flipped(self):
        import subprocess
        cur = json.loads((self.ROOT / "i18n" / "glossary.json").read_text(encoding="utf-8"))
        for code, val in cur["_meta"]["reviewed"].items():
            self.assertFalse(val, f"reviewed flag {code} must stay false")
        prev_raw = subprocess.check_output(
            ["git", "show", "HEAD:i18n/glossary.json"], cwd=str(self.ROOT), text=True, encoding="utf-8"
        )
        prev = json.loads(prev_raw)
        for code, was in prev["_meta"]["reviewed"].items():
            if not was:
                self.assertFalse(cur["_meta"]["reviewed"].get(code, False))

    def test_native_review_sheet_exists(self):
        doc = self.ROOT / "docs" / "NATIVE_REVIEW.md"
        self.assertTrue(doc.exists(), "docs/NATIVE_REVIEW.md missing")
        content = doc.read_text(encoding="utf-8")
        for code in TRANSLATED:
            self.assertIn(f"({code})", content)


if __name__ == "__main__":
    unittest.main()
