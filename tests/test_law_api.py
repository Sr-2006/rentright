"""Law citation endpoint tests (L4 / WP-10)."""
import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from api.main import create_app
from i18n.translate import FakeTranslator
from pipeline.llm.fake import FakeLLM
from tests.fixtures.sample_llm import responder

ROOT = Path(__file__).resolve().parent.parent
LAW_DATA = json.loads((ROOT / "data" / "legal_reference_set.json").read_text(encoding="utf-8"))
ALL_IDS = [e["id"] for e in LAW_DATA["entries"]]


@pytest.mark.api
def test_every_entry_has_nonempty_dialog_payload():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    assert len(ALL_IDS) == 44
    for eid in ALL_IDS:
        res = client.get(f"/api/law/{eid}")
        assert res.status_code == 200, f"{eid}: {res.text}"
        body = res.json()
        assert body["title"]
        assert body["act"]
        assert body["section"]
        assert body["authority_type"]
        assert body["rule"]
        assert body["source_url"]
        assert body["verification_status"]
        assert body["text_source"] in ("official_file", "verified_summary")


@pytest.mark.api
def test_review_required_tag_present():
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    r_pending = client.get("/api/law/TPA-107").json()
    assert r_pending["review_required"] is True
    r_verified = client.get("/api/law/KRA-2-3e").json()
    assert r_verified["review_required"] is False


@pytest.mark.security
@pytest.mark.parametrize("bad_id", ["../README", "..%2fREADME", "KRA-4/../../x", "README", ".."])
def test_path_traversal_ids_rejected(bad_id):
    app = create_app(FakeLLM(responder), FakeTranslator())
    client = TestClient(app)
    res = client.get(f"/api/law/{bad_id}")
    assert res.status_code in (400, 404)
    assert "Official section text" not in res.text
