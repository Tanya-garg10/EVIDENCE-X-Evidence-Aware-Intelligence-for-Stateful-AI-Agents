import hashlib

import pytest
from fastapi.testclient import TestClient

from app import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "test.sqlite3")
    main.initialize()
    with TestClient(main.app) as test_client:
        yield test_client


def source(client, name, content):
    response = client.post("/api/sources", json={"name": name, "content": content})
    assert response.status_code == 201
    return response.json()


def claim(client, subject, statement, source_record, quote):
    response = client.post("/api/claims", json={
        "subject": subject, "statement": statement,
        "evidence": [{"source_id": source_record["id"], "quote": quote, "location": "Overview"}],
    })
    assert response.status_code == 201
    return response.json()


def test_source_registration_hash_and_listing(client):
    content = "The product supports 10 integrations."
    result = source(client, "Product guide", content)
    assert result["content_hash"] == hashlib.sha256(content.encode()).hexdigest()
    assert result["revision"] == 1
    assert client.get("/api/sources").json()[0]["name"] == "Product guide"


def test_claim_registration_links_provenance_and_history(client):
    s = source(client, "Guide", "The product supports 10 integrations.")
    c = claim(client, "Integrations", "The product supports 10 integrations.", s, "The product supports 10 integrations.")
    assert c["status"] == "NEEDS_REVIEW"
    assert c["evidence"][0]["source_hash"] == s["content_hash"]
    assert c["evidence"][0]["source_name"] == "Guide"
    assert c["history"][0]["status"] == "NEEDS_REVIEW"


def test_exact_quote_verification_and_evidence_endpoint(client):
    s = source(client, "Guide", "The product supports 10 integrations.")
    c = claim(client, "Integrations", "The product supports 10 integrations.", s, "The product supports 10 integrations.")
    verified = client.post(f"/api/claims/{c['id']}/verify")
    assert verified.status_code == 200
    assert verified.json()["status"] == "VERIFIED"
    assert client.get(f"/api/claims/{c['id']}/evidence").json()[0]["location"] == "Overview"


def test_claim_cannot_verify_when_full_statement_is_not_in_passage(client):
    s = source(client, "Guide", "The product supports 10 integrations. It is available worldwide.")
    c = claim(client, "Integrations", "The product supports 15 integrations.", s, "The product supports 10 integrations.")
    result = client.post(f"/api/claims/{c['id']}/verify").json()
    assert result["status"] == "NEEDS_REVIEW"
    assert "complete claim statement" in result["history"][-1]["detail"]


def test_claim_registration_rejects_unknown_source_and_missing_evidence(client):
    bad_source = client.post("/api/claims", json={
        "subject": "X", "statement": "Some claim", "evidence": [{"source_id": "missing", "quote": "text"}],
    })
    assert bad_source.status_code == 422
    missing_evidence = client.post("/api/claims", json={"subject": "X", "statement": "Some claim", "evidence": []})
    assert missing_evidence.status_code == 422


def test_source_change_marks_linked_claim_stale_and_revalidation_needs_review(client):
    s = source(client, "Guide", "The product supports 10 integrations.")
    c = claim(client, "Integrations", "The product supports 10 integrations.", s, "The product supports 10 integrations.")
    assert client.post(f"/api/claims/{c['id']}/verify").json()["status"] == "VERIFIED"
    updated = client.put(f"/api/sources/{s['id']}", json={"content": "The product supports 15 integrations."})
    assert updated.json()["revision"] == 2
    stale = client.get(f"/api/claims/{c['id']}").json()
    assert stale["status"] == "STALE"
    assert stale["history"][-1]["status"] == "STALE"
    revalidated = client.post(f"/api/sources/{s['id']}/revalidate", json={
        "quotes": {c["id"]: "The product supports 15 integrations."},
    })
    assert revalidated.status_code == 200
    assert revalidated.json()["revalidated"][0]["status"] == "NEEDS_REVIEW"
    assert revalidated.json()["revalidated"][0]["evidence"][0]["current_hash"] == updated.json()["content_hash"]


def test_changed_hash_without_source_edit_returns_same_revision(client):
    s = source(client, "Guide", "Stable source.")
    same = client.put(f"/api/sources/{s['id']}", json={"content": "Stable source."}).json()
    assert same["revision"] == 1
    assert same["content_hash"] == s["content_hash"]


def test_confirmed_contradiction_needs_same_subject_and_verified_claims(client):
    s1 = source(client, "Guide A", "The product supports 10 integrations.")
    s2 = source(client, "Guide B", "The product supports 15 integrations.")
    c1 = claim(client, "Integration count", "The product supports 10 integrations.", s1, "The product supports 10 integrations.")
    c2 = claim(client, "Integration count", "The product supports 15 integrations.", s2, "The product supports 15 integrations.")
    client.post(f"/api/claims/{c1['id']}/verify")
    assert client.get("/api/contradictions").json()[0]["certainty"] == "potential"
    client.post(f"/api/claims/{c2['id']}/verify")
    rows = client.get("/api/contradictions").json()
    assert rows[0]["certainty"] == "confirmed"
    assert client.get(f"/api/claims/{c1['id']}").json()["status"] == "CONTRADICTED"
    assert client.get(f"/api/claims/{c2['id']}").json()["status"] == "CONTRADICTED"


def test_source_drift_downgrades_conflict_and_restores_other_verified_claim(client):
    first = source(client, "Current guide", "The product supports 10 integrations.")
    second = source(client, "Partner guide", "The product supports 12 integrations.")
    c1 = claim(client, "Integration count", "The product supports 10 integrations.", first, "The product supports 10 integrations.")
    c2 = claim(client, "Integration count", "The product supports 12 integrations.", second, "The product supports 12 integrations.")
    client.post(f"/api/claims/{c1['id']}/verify")
    client.post(f"/api/claims/{c2['id']}/verify")
    assert client.get(f"/api/claims/{c2['id']}").json()["status"] == "CONTRADICTED"
    client.put(f"/api/sources/{first['id']}", json={"content": "The product supports 15 integrations."})
    assert client.get(f"/api/claims/{c1['id']}").json()["status"] == "STALE"
    assert client.get(f"/api/claims/{c2['id']}").json()["status"] == "VERIFIED"
    assert client.get("/api/contradictions").json()[0]["certainty"] == "potential"


def test_missing_records_return_meaningful_404(client):
    assert client.get("/api/claims/unknown").status_code == 404
    assert client.post("/api/claims/unknown/verify").status_code == 404
    assert client.put("/api/sources/unknown", json={"content": "updated"}).status_code == 404
    assert client.post("/api/sources/unknown/revalidate", json={}).status_code == 404


def test_health_and_status_filter(client):
    assert client.get("/api/health").json() == {"status": "ok", "service": "evidence-x"}
    s = source(client, "Guide", "The product supports 10 integrations.")
    claim(client, "Integrations", "The product supports 10 integrations.", s, "The product supports 10 integrations.")
    assert client.get("/api/claims?status=NEEDS_REVIEW").json()[0]["subject"] == "Integrations"
    assert client.get("/api/claims?status=invalid").status_code == 422
