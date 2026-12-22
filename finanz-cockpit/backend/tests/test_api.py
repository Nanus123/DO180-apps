import time

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        response = c.post("/api/profiles", json={"name": "Test", "password": "secret-123"})
        assert response.status_code == 200
        yield c


def wait_for(client, doc_id):
    for _ in range(100):
        doc = client.get(f"/api/documents/{doc_id}").json()
        if doc["status"] not in ("queued", "processing"):
            return doc
        time.sleep(0.1)
    raise AssertionError("document not processed")


def test_security_headers_and_guards(client):
    assert "default-src 'self'" in client.get("/api/status").headers["content-security-policy"]
    assert client.get("/api/status", headers={"host": "evil.example"}).status_code == 400
    assert client.post("/api/logout", headers={"origin": "http://evil.example"}).status_code == 403
    assert TestClient(app).get("/api/overview").status_code == 401


def test_empty_profile_views(client):
    for path in ("/api/overview", "/api/tax", "/api/cashflow", "/api/portfolio", "/api/portfolio-risk",
                 "/api/pension", "/api/insurance", "/api/family", "/api/models", "/api/chat", "/api/netlog",
                 "/api/meta", "/api/chat/context", "/api/ml-info"):
        assert client.get(path).status_code == 200, path


def test_upload_apply_undo_and_dedupe(client):
    csv = b"Datum;Buchungstext;Betrag\n25.11.2026;Lohn Muster AG;9290.00\n01.12.2026;Migros;-84.35\n"
    doc_id = client.post("/api/documents", files=[("files", ("konto.csv", csv))]).json()[0]["id"]
    doc = wait_for(client, doc_id)
    assert doc["status"] == "applied", doc
    assert len(client.get("/api/records/transactions").json()) == 2
    again = client.post("/api/documents", files=[("files", ("konto.csv", csv))]).json()[0]
    assert "Already" in again["error"]
    # An overlapping export must not duplicate bookings.
    overlap = csv + b"02.12.2026;SBB;-20.00\n"
    second = client.post("/api/documents", files=[("files", ("konto2.csv", overlap))]).json()[0]["id"]
    wait_for(client, second)
    assert len(client.get("/api/records/transactions").json()) == 3
    client.post(f"/api/documents/{second}/undo")
    assert len(client.get("/api/records/transactions").json()) == 2
    client.delete(f"/api/documents/{doc_id}")
    assert client.get("/api/records/transactions").json() == []


def test_newer_statement_updates_and_undo_restores(client):
    def upload(name, date, amount):
        body = f"Vorsorgeausweis per {date}\nAltersguthaben {amount}\n".encode()
        doc_id = client.post("/api/documents", files=[("files", (name, body))]).json()[0]["id"]
        return wait_for(client, doc_id)

    upload("pk2025.txt", "01.01.2025", "100'000.00")
    newer = upload("pk2026.txt", "01.01.2026", "120'000.00")
    assets = client.get("/api/records/assets").json()
    assert [a["value"] for a in assets] == [120000]
    client.post(f"/api/documents/{newer['id']}/undo")
    assert [a["value"] for a in client.get("/api/records/assets").json()] == [100000]


def test_demo_drives_dashboards(client):
    assert client.post("/api/demo").status_code == 200
    overview = client.get("/api/overview").json()
    assert overview["net_worth"]["total"] > 100000 and overview["tax"]["total"] > 5000
    assert overview["actions"]
    portfolio = client.get("/api/portfolio").json()
    assert len(portfolio["holdings"]) == 4 and portfolio["holdings"][0]["analysis"]["available"]
    holding = portfolio["holdings"][0]["id"]
    assert client.get(f"/api/portfolio/{holding}/chart").json()["series"]["close"]
    assert client.get(f"/api/portfolio/{holding}/forecast").json()["available"]
    risk = client.get("/api/portfolio-risk").json()
    assert risk["available"] and abs(sum(risk["risk_parity"]["weights"].values()) - 1) < 1e-3
    mc = client.post("/api/montecarlo", json={"start": 100000, "yearly_saving": 12000, "years": 20,
                                              "target": 300000}).json()
    assert mc["bands"]["p5"][-1] < mc["bands"]["p50"][-1] < mc["bands"]["p95"][-1]
    context = client.get("/api/chat/context", params={"q": "Should I pay into 3a?"}).json()["context"]
    assert "Thalwil" in context and "Demo World" in context
    client.delete("/api/demo")
    assert client.get("/api/portfolio").json()["holdings"] == []


def test_manual_entry_validation_and_isolation(client):
    assert client.post("/api/records/assets", json={"kind": "account", "value": "abc"}).status_code == 400
    created = client.post("/api/records/assets", json={"kind": "account", "name": "Mine", "value": "1'500"}).json()
    partner = TestClient(app)
    partner.post("/api/profiles", json={"name": "Partner", "password": "secret-456"})
    assert partner.get("/api/records/assets").json() == []
    assert partner.put(f"/api/records/assets/{created['id']}", json={"value": 1}).status_code == 404
    partner.delete(f"/api/records/assets/{created['id']}")
    assert any(a["id"] == created["id"] for a in client.get("/api/records/assets").json())


def test_household_needs_mutual_consent(client):
    me = client.get("/api/me").json()
    other = TestClient(app)
    pid = next(p["id"] for p in client.get("/api/profiles").json() if p["name"] == "Partner")
    other.post("/api/login", json={"profile_id": pid, "password": "secret-456"})
    client.put("/api/me/facts", json={"partner_id": pid, "household_share": True, "civil_status": "married"})
    assert client.get("/api/me").json()["household_partner"] is None
    other.put("/api/me/facts", json={"partner_id": me["id"], "household_share": True})
    assert client.get("/api/me").json()["household_partner"] == pid


def test_chat_reports_missing_ollama(client):
    text = client.post("/api/chat", json={"message": "Hallo"}).text
    assert '"error"' in text and "Ollama" in text
