"""Masking v2 and strict guard tests (L2 / L5)."""
import logging

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import BaseModel

from i18n.translate import BaseTranslator
from pipeline.llm import UnmaskedInputError
from pipeline.llm.fake import FakeLLM
from pipeline.llm.ollama import OllamaClient
from pipeline.masking import find_personal_data, mask
from pipeline.run import Answers, analyse
from tests.fixtures.sample_llm import responder

GOLDEN_PII = [
    ("phone_spaced", "Call 98450 12345 today."),
    ("phone_plus91", "Call +91 98450 12345 today."),
    ("phone_paren91", "Call (+91) 98450 12345 today."),
    ("phone_dashed", "Call 98450-12345 today."),
    ("phone_dotted", "Call 98450.12345 today."),
    ("phone_0_prefix", "Call 09845012345 today."),
    ("phone_91_prefix", "Call 91 9845012345 today."),
    ("phone_kannada_digits", "ದೂರವಾಣಿ ೯೮೪೫೦ ೧೨೩೪೫ ಸಂಪರ್ಕಿಸಿ."),
    ("phone_hindi_digits", "फ़ोन ९८४५०१२३४५ पर कॉल करें।"),
    ("landline_std", "Office 080-23456789."),
    ("landline_paren", "Office (080) 2345 6789."),
    ("aadhaar_spaced", "Aadhaar 2345 6789 0123."),
    ("aadhaar_dashed", "Aadhaar 2345-6789-0123."),
    ("aadhaar_compact", "Aadhaar 234567890123."),
    ("aadhaar_kannada", "ಆಧಾರ್ ೨೩೪೫ ೬೭೮೯ ೦೧೨೩."),
    ("aadhaar_hindi", "आधार २३४५-६७८९-०१२३."),
    ("aadhaar_telugu", "ఆధార్ ౨౩౪౫ ౬౭౮౯ ౦౧౨౩."),
    ("aadhaar_tamil", "ஆதார் ௨௩௪௫ ௬௭௮௯ ௦௧௨௩."),
    ("aadhaar_malayalam", "ആധാർ ൨൩൪൫ ൬൭൮൯ ൦൧൨൩."),
    ("pan", "PAN ABCDE1234F on file."),
    ("email", "Email tenant.test+1@example.co.in please."),
    ("upi_oksbi", "Pay via UPI ramesh99@oksbi."),
    ("upi_ybl", "UPI id anil.rao@ybl."),
    ("ifsc", "IFSC SBIN0001234 branch."),
    ("bank_account", "Transfer to account 123456789012."),
    ("bank_ac", "Credit to A/c No: 98765432109."),
    ("passport", "Holder of passport Z1234567."),
    ("driving_licence", "DL No KA01 20180012345."),
    ("driving_licence_dash", "Licence KA-01-2019-0012345."),
    ("voter_id", "Voter ID ABC1234567."),
    ("gstin", "GSTIN 29ABCDE1234F1Z5."),
    ("vehicle_spaced", "Parking for KA 01 AB 1234."),
    ("vehicle_compact", "Vehicle KA05MN9876."),
    ("pin_after_city", "Bengaluru 560034."),
    ("pin_after_hyphen", "Indiranagar - 560038."),
    ("pin_after_pin_word", "PIN 560001."),
    ("pin_after_pincode", "pincode: 560076."),
    ("address_no", "Residing at No. 14, 3rd Cross, Indiranagar."),
    ("address_door", "At Door No. 12, 4th Main, Jayanagar."),
    ("address_flat", "Flat No. 302, Sunrise Apartments, HSR Layout."),
    ("address_road", "Shop at 15 MG Road, Shivajinagar."),
    ("address_nagar", "Plot 8, Vidyanagar, Sector 2."),
    ("address_block", "House 22, Koramangala 4th Block, HAL Extension."),
    ("name_relation_so", "Rajesh Kumar S/o Venkatesh Murthy."),
    ("name_relation_do", "Priya Sharma D/o Mohan Sharma."),
    ("name_relation_wo", "Lakshmi Devi W/o Suresh Babu."),
    ("name_between_and", "BETWEEN Vikram Hegde AND Deepak Nair."),
    ("name_signature_caps", "Signed below:\nRAGHAVENDRA SHETTY\nLESSOR"),
    ("name_kannada_honorific", "ಶ್ರೀ ರಮೇಶ್ ಕುಮಾರ್ ಅವರು ಒಪ್ಪಂದ ಮಾಡಿಕೊಂಡಿದ್ದಾರೆ."),
    ("name_hindi_honorific", "श्री राजेश वर्मा किरायेदार हैं।"),
]


@pytest.mark.privacy
@pytest.mark.parametrize(("case_name", "sample"), GOLDEN_PII)
def test_golden_table(case_name, sample):
    res = mask(sample)
    # Extract the sensitive core token(s) that must be gone
    assert res.text != sample, f"{case_name}: nothing was masked in {sample!r}"
    assert "[" in res.text and "]" in res.text, f"{case_name}: expected mask tag in {res.text!r}"


@pytest.mark.privacy
def test_native_digit_aadhaar_and_phone_masked():
    txt = "ಆಧಾರ್ ೨೩೪೫ ೬೭೮೯ ೦೧೨೩ ಮತ್ತು ಫೋನ್ ೯೮೪೫೦ ೧೨೩೪೫"
    res = mask(txt)
    assert "೨೩೪೫" not in res.text
    assert "೯೮೪೫೦" not in res.text
    assert "[AADHAAR]" in res.text
    assert "[PHONE]" in res.text


@pytest.mark.privacy
def test_name_before_son_of_masked_without_honorific():
    txt = "Executed by Rajesh Kumar S/o Venkatesh Rao, aged 40 years, hereinafter called the LESSOR."
    res = mask(txt)
    assert "Rajesh Kumar" not in res.text
    assert "Venkatesh" not in res.text


@pytest.mark.privacy
def test_kannada_name_after_honorific_masked():
    txt = "ಶ್ರೀಮತಿ ಕಾವ್ಯ ಹೆಗ್ಡೆ, ಬಾಡಿಗೆದಾರರು."
    res = mask(txt)
    assert "ಕಾವ್ಯ" not in res.text
    assert "ಹೆಗ್ಡೆ" not in res.text


@pytest.mark.privacy
def test_rupee_amounts_and_dates_never_masked():
    txt = (
        "Monthly rent Rs. 2,50,000/- or Rs 560034 due from 20260601. "
        "Reference number 1234567890 is not a mobile. PIN 560034 is Bengaluru."
    )
    res = mask(txt)
    assert "2,50,000" in res.text
    assert "Rs 560034" in res.text
    assert "20260601" in res.text
    assert "1234567890" in res.text
    assert "PIN [PIN]" in res.text


@pytest.mark.privacy
def test_pin_code_masked_in_address_but_not_as_rent():
    txt = "Rent is Rs. 560034 per year for premises in Bengaluru, 560034."
    res = mask(txt)
    assert "Rs. 560034" in res.text
    assert "Bengaluru, [PIN]" in res.text


@pytest.mark.property
@given(
    prefix=st.text(alphabet=st.characters(whitelist_categories=("L", "Zs"), min_codepoint=32, max_codepoint=122), max_size=40),
    suffix=st.text(alphabet=st.characters(whitelist_categories=("L", "Zs"), min_codepoint=32, max_codepoint=122), max_size=40),
    phone=st.from_regex(r"9[0-9]{4} [0-9]{5}", fullmatch=True),
)
@settings(max_examples=100)
def test_offsets_roundtrip(prefix, suffix, phone):
    text = f"{prefix} {phone} {suffix} marker_word"
    res = mask(text)
    assert phone not in res.text
    idx = res.text.index("marker_word")
    orig_idx = res.to_original(idx)
    assert text[orig_idx:orig_idx + len("marker_word")] == "marker_word"
    # Mapping inside the [PHONE] tag lands inside the original phone span
    tag_idx = res.text.index("[PHONE]")
    orig_tag = res.to_original(tag_idx + 2)
    orig_phone_start = text.index(phone)
    assert orig_phone_start <= orig_tag < orig_phone_start + len(phone)


@pytest.mark.property
@given(
    secret=st.sampled_from([
        "98450 12345", "+91 98450 12345", "2345 6789 0123", "ABCDE1234F",
        "user@example.com", "ramesh@oksbi", "SBIN0001234", "29ABCDE1234F1Z5",
        "KA 01 AB 1234", "Bengaluru 560034", "No. 14, 3rd Cross, Indiranagar",
        "Mr. Ramesh Kumar", "Rajesh Kumar S/o Venkatesh",
    ])
)
@settings(max_examples=50)
def test_guard_is_superset_of_masker(secret):
    sample = f"Clause: {secret} end."
    m = mask(sample)
    assert secret not in m.text
    assert find_personal_data(sample), f"Guard missed {secret!r} that masker masked"


@pytest.mark.privacy
def test_guard_blocks_ollama_provider():
    class Out(BaseModel):
        ok: bool

    client = OllamaClient("llama3", "http://127.0.0.1:11434")
    with pytest.raises(UnmaskedInputError):
        client.generate_json("p", "1", "sys", "Call 98450 12345 now.", Out)


@pytest.mark.privacy
def test_guard_blocks_non_local_translator():
    class CloudTranslator(BaseTranslator):
        name = "cloud_test"
        is_local = False

        def _translate_batch(self, sentences, src, tgt):
            return sentences

    tr = CloudTranslator()
    with pytest.raises(UnmaskedInputError):
        tr.translate("Call 98450 12345 for keys.", "kn")


@pytest.mark.privacy
def test_no_pii_in_log_output(caplog):
    canary_agreement = (
        "RENTAL AGREEMENT\n"
        "Executed BETWEEN Rajesh Kumar S/o Venkatesh Rao, Aadhaar 2345 6789 0123, "
        "PAN ABCDE1234F, Mobile +91 98450 12345, email ramesh.canary@example.com, "
        "UPI ramesh@oksbi, IFSC SBIN0001234, account 123456789012, passport Z1234567, "
        "DL KA01 20180012345, Voter ABC1234567, GSTIN 29ABCDE1234F1Z5, "
        "vehicle KA 01 AB 1234, residing at No. 14, 3rd Cross, Indiranagar, Bengaluru 560034, "
        "hereinafter called the LESSOR, AND Mr. Anil Rao, hereinafter called the LESSEE.\n\n"
        "1. The monthly rent shall be Rs. 25,000/-.\n\n"
        "2. The security deposit shall be Rs. 2,50,000/-.\n"
    )
    canaries = [
        "Rajesh Kumar", "Venkatesh Rao", "2345 6789 0123", "ABCDE1234F",
        "98450 12345", "ramesh.canary@example.com", "ramesh@oksbi", "SBIN0001234",
        "123456789012", "Z1234567", "KA01 20180012345", "ABC1234567",
        "29ABCDE1234F1Z5", "KA 01 AB 1234", "No. 14", "560034", "Anil Rao",
    ]
    with caplog.at_level(logging.DEBUG):
        rep = analyse(canary_agreement, Answers(completion_year=2019), FakeLLM(responder), current_year=2026)
    serialized = rep.model_dump_json()
    log_text = caplog.text
    for c in canaries:
        assert c not in serialized, f"Canary leaked in report: {c}"
        assert c not in log_text, f"Canary leaked in logs: {c}"
    assert rep.masking_counts
