"""Translation with protected tokens and glossary checks.

Act names, section numbers, entry ids, amounts, percentages and dates are swapped for
placeholder tokens before translation and restored afterwards. A string whose tokens do
not survive falls back to English rather than showing a wrong number or section.

Every language-specific detail comes from i18n/languages.py and i18n/glossary.json;
nothing here names a single language.
"""
import copy
import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

from .languages import Language, detect, get, to_ascii_digits

log = logging.getLogger("rentright.i18n")
ROOT = Path(__file__).resolve().parent
_GLOSSARY = json.loads((ROOT / "glossary.json").read_text(encoding="utf-8"))
TERMS: dict[str, dict[str, str]] = _GLOSSARY["terms"]
LABELS: dict[str, dict[str, str]] = _GLOSSARY["labels"]
PENDING_LABELS: dict[str, dict[str, str]] = _GLOSSARY.get("pending_labels", {})
SHARE_HEADING: dict[str, str] = _GLOSSARY["share_sheet_heading"]
REVIEWED: dict[str, bool] = _GLOSSARY["_meta"]["reviewed"]

ACTS = r"(?:Karnataka Rent (?:Act|Rules)(?:, \d{4})?|Model Tenancy Act(?:, \d{4})?|Transfer of Property Act(?:, \d{4})?|" \
       r"Indian Contract Act(?:, \d{4})?|Registration Act(?:, \d{4})?|Contract Act)"
PROTECT_PARTS = (
    ACTS,
    r"\[[A-Z][A-Z0-9_]*\]",                                                                 # template placeholders [DAYS], [AMOUNT]
    r"\bss?\.\s?\d+[A-Za-z]?(?:\(\w+\))*(?:\s?(?:-|–|,|and)\s?\d*[A-Za-z]?(?:\(\w+\))*)*",  # s.106, ss.111, 114A
    r"\b(?:KRA|TPA|MTA|CA|RA)-[A-Za-z0-9-]+\b|\bREF-[A-Z-]+\b",                            # entry ids
    r"(?:Rs\.?\s?|₹\s?)[\d,]+(?:\.\d+)?(?:/-)?",                                           # amounts
    r"\b\d{4}-\d{2}-\d{2}\b",                                                              # ISO dates
    r"\b\d+(?:\.\d+)?\s?%",                                                                # percentages
    r"\b\d+(?:[.,]\d+)*\b",                                                                # other numbers
)
PROTECT = re.compile("|".join(PROTECT_PARTS))
TOKEN = "QZ{}ZQ"
ABBREV = {"rs", "s", "ss", "no", "mr", "mrs", "ms", "dr", "smt", "sri", "shri", "st", "vs", "etc", "e.g", "i.e"}


def protect(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def sub(m):
        found.append(m.group(0))
        return TOKEN.format(len(found) - 1)
    return PROTECT.sub(sub, text), found


def restore(text: str, found: list[str]) -> str | None:
    """Put protected tokens back. None if any token was lost or duplicated."""
    for i, original in enumerate(found):
        tok = TOKEN.format(i)
        if text.count(tok) != 1:
            return None
        text = text.replace(tok, original)
    return text


def glossary_misses(english: str, translated: str, lang: str) -> list[str]:
    """Glossary terms present in the English that did not reach the translation.

    Terms are matched longest first and the matched span is consumed, so "security deposit"
    is not also counted as the shorter term "deposit" sitting inside it.
    """
    misses, taken = [], []
    for en in sorted(TERMS, key=len, reverse=True):
        want = TERMS[en].get(lang)
        if not want:
            continue
        for m in re.finditer(r"\b" + re.escape(en) + r"\b", english, re.IGNORECASE):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue   # inside a longer term already checked
            taken.append((m.start(), m.end()))
            if want not in translated:
                misses.append(en)
            break
    return misses


def split_sentences(text: str) -> list[str]:
    """Split at sentence ends, but not after abbreviations such as Rs. or s. (s.106)."""
    out, start = [], 0
    for m in re.finditer(r"[.!?]\s+(?=[A-Z\"'(])", text):
        prev = re.search(r"([\w.]+)[.!?]$", text[start:m.start() + 1])
        if prev and prev.group(1).lower().rstrip(".") in ABBREV:
            continue
        out.append(text[start:m.start() + 1].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [p for p in out if p]


def label_for(label_text: str, lang: str) -> str:
    return LABELS.get(label_text, {}).get(lang) or PENDING_LABELS.get(label_text, {}).get(lang, label_text)


class BaseTranslator:
    """Translates between English and any language in the registry."""
    name = "base"
    is_local = True

    def __init__(self):
        self._cache: dict[tuple[str, str, str], str] = {}
        self.fallbacks = 0
        self.misses: list[str] = []

    # Subclasses implement this on lists of plain sentences.
    def _translate_batch(self, sentences: list[str], src: Language, tgt: Language) -> list[str]:
        raise NotImplementedError

    def supports(self, lang: str) -> bool:
        return get(lang).indictrans is not None

    def _guard_non_local(self, text: str) -> None:
        if not self.is_local:
            from pipeline.llm.base import UnmaskedInputError
            from pipeline.masking import find_personal_data
            found = find_personal_data(text)
            if found:
                log.warning("refusing unmasked text to %s translator: kinds=%s", self.name, ",".join(found))
                raise UnmaskedInputError(
                    f"Personal details ({', '.join(found)}) could not be hidden safely before translation."
                )

    def translate(self, text: str, lang: str) -> str:
        """English into the given language, keeping protected tokens intact."""
        if lang == "en" or not text or not text.strip():
            return text
        self._guard_non_local(text)
        target, english = get(lang), get("en")
        key = (lang, "out", text)
        if key in self._cache:
            return self._cache[key]
        out = []
        for sentence in split_sentences(text):
            prot, found = protect(sentence)
            restored = None
            for _ in range(2):
                restored = restore(self._translate_batch([prot], english, target)[0], found)
                if restored is not None:
                    break
            if restored is None:
                self.fallbacks += 1
                log.warning("translation lost a protected token; keeping English: %r", sentence[:60])
                restored = sentence
            else:
                self.misses += glossary_misses(sentence, restored, lang)
            out.append(restored)
        self._cache[key] = " ".join(out)
        return self._cache[key]

    def to_english(self, text: str, lang: str | None = None) -> str:
        """Any supported language into English. The language is detected when not given."""
        source = get(lang) if lang else detect(text)
        if source is None or source.code == "en":
            return text
        self._guard_non_local(text)
        key = (source.code, "in", text)
        if key not in self._cache:
            prot, found = protect(text)
            out = self._translate_batch([prot], source, get("en"))[0]
            self._cache[key] = to_ascii_digits(restore(out, found) or out)
        return self._cache[key]

    def translate_report(self, report, lang: str):
        if lang == "en":
            return report
        r = copy.deepcopy(report)
        r.en_clauses = [
            {
                "index": c.index,
                "text": c.original_text or c.text,
                "flags": [
                    {
                        "label_text": f.label_text,
                        "what_it_says": f.explanation.what_it_says,
                        "why_it_matters": f.explanation.why_it_matters,
                        "ask": f.explanation.ask,
                    }
                    for f in c.flags
                ],
            }
            for c in report.clauses
        ]
        def t(s): return self.translate(s, lang)
        r.language = lang
        r.gate.text = t(r.gate.text)
        if getattr(r, "which_law", None):
            r.which_law.applies_line = t(r.which_law.applies_line)
            r.which_law.why_line = t(r.which_law.why_line)
            if r.which_law.rent_source_note:
                r.which_law.rent_source_note = t(r.which_law.rent_source_note)
        for item in getattr(r, "confirm_items", []):
            if isinstance(item, dict) and item.get("message"):
                item["message"] = t(item["message"])
        if getattr(r, "degraded_banner", None):
            r.degraded_banner = t(r.degraded_banner)
        if getattr(r, "doc_type_banner", None):
            r.doc_type_banner = t(r.doc_type_banner)
        if getattr(r, "missing_pages_warnings", None):
            r.missing_pages_warnings = [t(w) for w in r.missing_pages_warnings]
        if getattr(r, "degraded_reasons", None):
            r.degraded_reasons = [t(x) for x in r.degraded_reasons]
        r.problems = [t(p) for p in r.problems]
        r.disclaimer = t(r.disclaimer)
        r.notifications_note = t(r.notifications_note)
        if getattr(r, "scope_note", None):
            r.scope_note = t(r.scope_note)
        for f in r.agreement_flags + [f for c in r.clauses for f in c.flags]:
            f.label_text = label_for(f.label_text, lang)
            f.message = t(f.message)
            if getattr(f, "verification_note", None):
                f.verification_note = t(f.verification_note)
            f.explanation.what_it_says = t(f.explanation.what_it_says)
            f.explanation.why_it_matters = t(f.explanation.why_it_matters)
            f.explanation.ask = t(f.explanation.ask)
        for c in r.clauses:
            for n in c.notes:
                n.why = t(n.why)
        if getattr(r, "gaps_heading", None):
            r.gaps_heading = t(r.gaps_heading)
        if getattr(r, "gaps_note", None):
            r.gaps_note = t(r.gaps_note)
        for g in getattr(r, "gaps", []):
            g.title = t(g.title)
            if g.status_note:
                g.status_note = t(g.status_note)
            g.why_it_matters = t(g.why_it_matters)
            g.ask = t(g.ask)
        if getattr(r, "money_note", None):
            r.money_note = t(r.money_note)
        for m in getattr(r, "money", []):
            m.label = t(m.label)
            if m.note:
                m.note = t(m.note)
        for d in getattr(r, "dates", []):
            d.title = t(d.title)
            d.arithmetic = t(d.arithmetic)
        for mc in getattr(r, "myths", []):
            mc.claim = t(mc.claim)
            mc.verdict_text = t(mc.verdict_text)
            if mc.caveat:
                mc.caveat = t(mc.caveat)
        for pr in getattr(r, "priorities", []):
            pr.title = t(pr.title)
            pr.label_text = t(pr.label_text)
        for neg in getattr(r, "negotiation", []):
            neg.title = t(neg.title)
            neg.ask_polite = t(neg.ask_polite)
            neg.ask_firm = t(neg.ask_firm)
            neg.suggested_clause = t(neg.suggested_clause)
            neg.fallback = t(neg.fallback)
            neg.reason_line = t(neg.reason_line)
        if getattr(r, "receipt", None):
            r.receipt.runtime_location = t(r.receipt.runtime_location)
            r.receipt.not_checked = [t(x) for x in r.receipt.not_checked]
        r.model = {**r.model, "translator": self.name, "translation_fallbacks": self.fallbacks,
                   "glossary_reviewed": REVIEWED.get(lang, False)}
        return r


class FakeTranslator(BaseTranslator):
    """For tests and the demo: marks text without disturbing protected tokens."""
    name = "fake"

    def _translate_batch(self, sentences, src, tgt):
        if tgt.code == "en":
            return list(sentences)
        out = []
        for s in sentences:
            for en, forms in TERMS.items():
                if forms.get(tgt.code):
                    s = re.sub(r"\b" + re.escape(en) + r"\b", forms[tgt.code], s, flags=re.IGNORECASE)
            out.append(f"[{tgt.native_name}] " + s)
        return out


class IndicTrans2Translator(BaseTranslator):
    """AI4Bharat IndicTrans2 distilled models, run locally on CPU (or GPU if available)."""
    name = "indictrans2"
    EN_INDIC = "ai4bharat/indictrans2-en-indic-dist-200M"
    INDIC_EN = "ai4bharat/indictrans2-indic-en-dist-200M"

    def __init__(self):
        super().__init__()
        try:
            import torch  # noqa: F401
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer  # noqa: F401
            try:
                from IndicTransToolkit.processor import IndicProcessor
            except ImportError:
                from IndicTransToolkit import IndicProcessor  # older releases
        except ImportError as e:
            raise RuntimeError("IndicTrans2 needs: pip install torch transformers IndicTransToolkit") from e
        self._ip = IndicProcessor(inference=True)
        self._models: dict = {}

    def _load(self, name):
        if name not in self._models:
            from transformers import AutoModelForSeq2SeqLM, AutoTokenizer
            tok = AutoTokenizer.from_pretrained(name, trust_remote_code=True)
            model = AutoModelForSeq2SeqLM.from_pretrained(name, trust_remote_code=True).eval()
            self._models[name] = (tok, model)
        return self._models[name]

    def _translate_batch(self, sentences, src, tgt):
        import torch
        name = self.INDIC_EN if tgt.code == "en" else self.EN_INDIC
        src_code = src.indictrans or "eng_Latn"
        tgt_code = tgt.indictrans or "eng_Latn"
        tok, model = self._load(name)
        batch = self._ip.preprocess_batch(sentences, src_lang=src_code, tgt_lang=tgt_code)
        inputs = tok(batch, truncation=True, padding="longest", return_tensors="pt", return_attention_mask=True)
        with torch.no_grad():
            gen = model.generate(**inputs, use_cache=True, min_length=0, max_length=256, num_beams=5,
                                 num_return_sequences=1)
        decoded = tok.batch_decode(gen, skip_special_tokens=True, clean_up_tokenization_spaces=True)
        return self._ip.postprocess_batch(decoded, lang=tgt_code)


class GeminiTranslator(BaseTranslator):
    """Optional cloud translator (TRANSLATOR=gemini)."""
    name = "gemini"
    is_local = False

    def __init__(self):
        super().__init__()
        from pipeline.llm import get_client
        self._llm = get_client("gemini")

    def _translate_batch(self, sentences, src, tgt):
        from pydantic import BaseModel

        class Out(BaseModel):
            translations: list[str]
        lang = tgt if tgt.code != "en" else src
        terms = "\n".join(f"{en} = {forms[lang.code]}" for en, forms in TERMS.items() if forms.get(lang.code))
        system = (f"Translate each sentence from {src.english_name} to {tgt.english_name}. "
                  f"Keep every token like QZ0ZQ exactly as it is. Use these legal terms:\n{terms}")
        out = self._llm.generate_json("translate", "2", system, json.dumps(sentences, ensure_ascii=False), Out)
        return out.translations if len(out.translations) == len(sentences) else list(sentences)


@lru_cache(maxsize=1)
def get_translator(kind: str | None = None) -> BaseTranslator:
    kind = (kind or os.getenv("TRANSLATOR", "indictrans2")).lower()
    if kind == "indictrans2":
        return IndicTrans2Translator()
    if kind == "gemini":
        return GeminiTranslator()
    if kind == "fake":
        return FakeTranslator()
    raise RuntimeError(f"Unknown TRANSLATOR {kind!r}; use indictrans2, gemini or fake")
