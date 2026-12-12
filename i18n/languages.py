"""The languages RentRight speaks.

English plus the five Indian languages most spoken by tenants in Karnataka. Every
language-specific detail lives here, so nothing else in the code names a language.
"""
from dataclasses import dataclass

ASCII_DIGITS = "0123456789"


@dataclass(frozen=True)
class Language:
    code: str            # what the app and the API use
    english_name: str
    native_name: str     # shown on the language picker
    indictrans: str | None   # IndicTrans2 language code, None for English
    script: tuple[str, str] | None   # Unicode range of the script, None for Latin
    digits: str | None       # the script's own digits, in order 0-9
    locale: str          # for date formatting in the browser
    tesseract: str | None    # OCR language pack name, None for English (always present as "eng")
    honorifics: tuple[str, ...] = ()
    relation_words: tuple[str, ...] = ()

    def share_of(self, text: str) -> float:
        """How much of the text is written in this language's script (0 to 1)."""
        if self.script is None:
            return 0.0
        letters = [ch for ch in text if ch.isalpha()]
        if not letters:
            return 0.0
        lo, hi = self.script
        return sum(1 for ch in letters if lo <= ch <= hi) / len(letters)

    def to_ascii_digits(self, text: str) -> str:
        return text.translate(str.maketrans(self.digits, ASCII_DIGITS)) if self.digits else text


def block(start: int) -> tuple[str, str]:
    """A 128-code-point Unicode block, from its first code point."""
    return chr(start), chr(start + 127)


def digits(zero: int) -> str:
    """A script's ten digits, from the code point of its zero. Safer than typing them out."""
    return "".join(chr(zero + n) for n in range(10))


LANGUAGES: dict[str, Language] = {
    "en": Language("en", "English", "English", None, None, None, "en-IN", None),
    "kn": Language(
        "kn", "Kannada", "ಕನ್ನಡ", "kan_Knda", block(0x0C80), digits(0x0CE6), "kn-IN", "kan",
        honorifics=("ಶ್ರೀಮತಿ", "ಶ್ರೀ", "ಕುಮಾರಿ", "ಡಾ."),
        relation_words=("ಮಗ", "ಮಗಳು", "ಪತ್ನಿ", "ಪತಿ"),
    ),
    "hi": Language(
        "hi", "Hindi", "हिंदी", "hin_Deva", block(0x0900), digits(0x0966), "hi-IN", "hin",
        honorifics=("श्रीमती", "श्री", "सुश्री", "कुमारी", "डॉ."),
        relation_words=("पुत्र", "पुत्री", "पत्नी", "पति"),
    ),
    "te": Language(
        "te", "Telugu", "తెలుగు", "tel_Telu", block(0x0C00), digits(0x0C66), "te-IN", "tel",
        honorifics=("శ్రీమతి", "శ్రీ", "కుమారి", "డా."),
        relation_words=("కుమారుడు", "కుమార్తె", "భార్య"),
    ),
    "ta": Language(
        "ta", "Tamil", "தமிழ்", "tam_Taml", block(0x0B80), digits(0x0BE6), "ta-IN", "tam",
        honorifics=("திருமதி", "திரு", "செல்வி", "டாக்டர்"),
        relation_words=("மகன்", "மகள்", "மனைவி"),
    ),
    "ml": Language(
        "ml", "Malayalam", "മലയാളം", "mal_Mlym", block(0x0D00), digits(0x0D66), "ml-IN", "mal",
        honorifics=("ശ്രീമതി", "ശ്രീ", "കുമാരി", "ഡോ."),
        relation_words=("മകൻ", "മകൾ", "ഭാര്യ"),
    ),
}

CODES = list(LANGUAGES)
TRANSLATED = [c for c in CODES if c != "en"]   # languages the report is translated into
ALL_DIGITS = "".join(lang.digits or "" for lang in LANGUAGES.values())
# Tesseract pack -> English name, for the languages that need one.
OCR_PACKS = {lang.tesseract: lang.english_name for lang in LANGUAGES.values() if lang.tesseract}


def get(code: str) -> Language:
    try:
        return LANGUAGES[code]
    except KeyError:
        raise ValueError(f"Unknown language {code!r}; use one of {', '.join(CODES)}") from None


def is_supported(code: str) -> bool:
    return code in LANGUAGES


def detect(text: str, threshold: float = 0.3) -> Language | None:
    """The Indian language a document is written in, or None if it reads as English."""
    best = max((lang for lang in LANGUAGES.values() if lang.script),
               key=lambda lang: lang.share_of(text), default=None)
    return best if best and best.share_of(text) >= threshold else None


def to_ascii_digits(text: str) -> str:
    """Turn every supported script's digits into 0-9, whatever the language."""
    table = {}
    for lang in LANGUAGES.values():
        if lang.digits:
            table.update({ord(d): a for d, a in zip(lang.digits, ASCII_DIGITS)})
    return text.translate(table)
