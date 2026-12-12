"""Tests for WP-09 document-type guard & missing-page detector."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


RENTAL_FIXTURES = [
    "RESIDENTIAL RENTAL AGREEMENT between Landlord and Tenant. 1. Monthly rent is Rs. 20,000/-. 2. Security deposit Rs. 1,00,000/-. 3. Term 11 months for the premises.",
    "HOUSE LEASE AGREEMENT. The Lessor lets the residential premises to the Lessee for a term of 12 months at a monthly rent of Rs. 25,000/- and deposit Rs. 1,50,000/-.",
    "RENTAL AGREEMENT\n1. Tenant agrees to pay Rs. 18,000/- rent per month for Flat 204 premises.\n2. Landlord holds refundable security deposit of Rs. 90,000/-.",
    "AGREEMENT FOR TENANCY OF RESIDENTIAL FLAT\nLessor grants tenancy to Lessee for 11 months commencing 01 June 2026. Rent Rs. 30,000, deposit Rs. 2,00,000.",
    "LEASE DEED (RESIDENTIAL)\nBETWEEN Lessor AND Lessee for the schedule premises at Bengaluru. Monthly rent Rs. 15,000/- and security deposit Rs. 60,000/-.",
    "TENANCY AGREEMENT. Tenant shall pay monthly rent Rs. 22,000 by the 5th. Refundable security deposit Rs. 1,10,000. Notice period 30 days.",
    "RENEWAL RENTAL AGREEMENT\nThe Lessee continues occupation of the residential house premises on monthly rent of Rs. 24,000/- and security deposit Rs. 1,20,000/-.",
    "FLAT RENTAL CONTRACT\nLandlord rents Apartment 3B to Tenant. Term: 11 months. Rent: Rs. 28,000/month. Deposit: Rs. 1,40,000.",
    "PG / CO-LIVING RENTAL AGREEMENT\nTenant agrees to pay monthly rent of Rs. 12,000/- and refundable deposit of Rs. 24,000/- for Room 12 premises.",
    "SYNTHETIC RENTAL AGREEMENT 001\nBETWEEN Lessor AND Lessee. 1. Tenancy term 11 months. 2. Monthly rent Rs. 25,000/-. 3. Security deposit Rs. 2,50,000/-.",
]

LICENCE_FIXTURES = [
    "LEAVE AND LICENCE AGREEMENT\nBETWEEN Licensor AND Licensee. The Licensee shall pay monthly licence fee of Rs. 22,000/- and security deposit Rs. 1,00,000/- for residential flat.",
    "AGREEMENT OF LEAVE AND LICENSE\nLicensor grants temporary residential occupation on leave and license basis to Licensee for 11 months. License fee Rs. 18,000/-, deposit Rs. 80,000/-.",
    "LEAVE & LICENCE CONTRACT\nThe Licensor permits the Licensee to occupy the premises as a mere licensee without creating any tenancy rights. Monthly licence fee Rs. 25,000/-.",
]

COMMERCIAL_FIXTURES = [
    "COMMERCIAL LEASE AGREEMENT\nLessor leases the commercial premises and retail shop #4 for business use as a pharmacy. Monthly rent Rs. 65,000/-, security deposit Rs. 4,00,000/-.",
    "OFFICE SPACE LEASE DEED\nLease of commercial office space (3,200 sq ft) for Lessee's IT business operations and warehouse storage. Rent Rs. 1,20,000/- per month.",
]

NON_RENTAL_FIXTURES = [
    "ABSOLUTE SALE DEED\nConveyance of freehold plot #44 in Bengaluru by Vendor to Purchaser for total sale consideration of Rs. 85,00,000/- paid by demand draft.",
    "BESCOM ELECTRICITY BILL\nConsumer Account ID 9000090001. Billing period May 2026. Units consumed: 240 kWh. Total payable: Rs. 2,140/-.",
    "EMPLOYMENT OFFER LETTER\nDear candidate, we are pleased to offer you the position of Software Engineer at annual CTC Rs. 12,00,000/- joining 01 July 2026.",
    "PERSONAL LOAN AGREEMENT\nBorrower agrees to repay principal loan amount of Rs. 3,00,000/- in 24 equated monthly instalments at 11% p.a. to the Lender.",
    "GENERAL POWER OF ATTORNEY\nI hereby appoint Sri Suresh Kumar as my lawful attorney to sign banking documents and appear before revenue offices on my behalf.",
    "TAX INVOICE #INV-2026-88\nGSTIN 29ABCDE1234F1Z5. Goods delivered. Subtotal Rs. 45,000/-, CGST 9%, SGST 9%, Grand Total Rs. 53,100/-.",
]


@pytest.mark.unit
def test_fixtures():
    from pipeline.doctype import classify_document

    for txt in RENTAL_FIXTURES:
        res = classify_document(txt)
        assert res.doc_type == "rental_agreement", (res, txt[:60])
    for txt in LICENCE_FIXTURES:
        res = classify_document(txt)
        assert res.doc_type == "leave_and_licence", (res, txt[:60])
        assert res.banner and "leave-and-licence" in res.banner.lower()
    for txt in COMMERCIAL_FIXTURES:
        res = classify_document(txt)
        assert res.doc_type == "commercial_lease", (res, txt[:60])
    for txt in NON_RENTAL_FIXTURES:
        res = classify_document(txt)
        assert res.doc_type == "not_rental", (res, txt[:60])
        assert res.likely_kind


@pytest.mark.unit
def test_missing_page_detection_gap_in_numbering():
    from pipeline.doctype import detect_missing_pages

    txt = (
        "RENTAL AGREEMENT between Landlord and Tenant.\n\n"
        "1. Monthly rent is Rs. 25,000/-.\n\n"
        "2. Security deposit is Rs. 1,50,000/- for the schedule premises.\n\n"
        "4. Lock-in period is 6 months and notice is"
    )
    findings = detect_missing_pages(txt)
    joined = " ".join(findings).lower()
    assert "3" in joined and ("skip" in joined or "missing" in joined)
    assert "mid-sentence" in joined or "incomplete" in joined
    assert "schedule" in joined


@pytest.mark.unit
def test_not_rental_makes_no_model_call():
    from pipeline.doctype import NotRentalDocumentError
    from pipeline.llm import get_client
    from pipeline.run import Answers, analyse

    llm = get_client("fake")
    llm.calls = 0
    with pytest.raises(NotRentalDocumentError):
        analyse(NON_RENTAL_FIXTURES[0], Answers(area="bengaluru"), llm)
    assert llm.calls == 0
