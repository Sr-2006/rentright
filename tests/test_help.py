"""Tests for WP-19 help contacts data and /api/help endpoint."""
import json
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.mark.unit
def test_contacts_have_source_and_date():
    p = ROOT / "data" / "help_contacts.json"
    assert p.exists(), "data/help_contacts.json must exist"
    data = json.loads(p.read_text(encoding="utf-8"))
    contacts = data.get("contacts", [])
    assert len(contacts) >= 2
    for c in contacts:
        assert c.get("review_required") is True
        assert str(c.get("source_url", "")).startswith("https://")
        assert c.get("last_checked")
    joined = json.dumps(data)
    assert "15100" in joined
    assert "Nyaya Degula" in joined
    assert "Legal Services Authorities Act" in joined
    assert data.get("what_to_bring")

    from api.main import create_app
    from pipeline.llm import get_client

    client = TestClient(create_app(llm=get_client("fake")))
    res = client.get("/api/help")
    assert res.status_code == 200
    body = res.json()
    assert len(body.get("contacts", [])) >= 2
