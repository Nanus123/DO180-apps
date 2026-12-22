import pytest

from app import db
from app.advice import pension
from app.ingest import llm_extract
from app.ingest.parsers import classify, parse_depot_csv
from app.services import holdings_view

from test_api import wait_for


def test_percentages_typed_as_whole_numbers():
    facts = {"birth_year": 1990, "pk_interest": "1.75", "conversion_rate": "5.4", "replacement_target": "70"}
    plan = pension.projection(facts, 120_000, [{"kind": "pk", "value": 100_000}], 7000, 2026)
    assert plan["assumptions"]["pension_fund_interest"] == 0.0175 and plan["assumptions"]["conversion_rate"] == pytest.approx(0.054)
    assert plan["total_year"] < 200_000 and plan["target_year"] == 84_000
    silly = pension.projection({"birth_year": 1990, "retirement_age": 2055}, 120_000, [], 7000, 2026)
    assert silly["retirement_age"] == 65 and silly["total_year"] < 200_000


def test_settings_are_checked_on_saving(client):
    saved = client.put("/api/me/facts", json={"pk_interest": "1.75", "birth_year": "1990"}).json()
    assert saved["pk_interest"] == 0.0175
    for body in ({"retirement_age": "2055"}, {"birth_year": "36"}, {"conversion_rate": "54"}):
        assert client.put("/api/me/facts", json=body).status_code == 400, body


@pytest.mark.parametrize("price,currency,rejected", [(90.0, "CHF", False), (101500.0, "CHF", True),
                                                     (85000.0, "ARS", True)])
def test_a_market_price_that_does_not_fit_is_ignored(client, price, currency, rejected):
    row = client.post("/api/records/holdings", json={"isin": "CH0038863350", "quantity": 100, "symbol": "XX.SW",
                                                     "statement_price": 85.1}).json()
    with db.session() as conn:
        conn.execute("INSERT OR REPLACE INTO quotes (symbol, price, currency, source, extra, fetched_at) "
                     "VALUES ('XX.SW', ?, ?, 't', '{}', ?)", (price, currency, db.now()))
        pid = conn.execute("SELECT profile_id FROM holdings WHERE id = ?", (row["id"],)).fetchone()[0]
        view = next(h for h in holdings_view(conn, pid) if h["id"] == row["id"])
    client.delete(f"/api/records/holdings/{row['id']}")
    assert view["quote_rejected"] is rejected
    assert view["value_chf"] == (8510 if rejected else 9000)


def test_bond_without_percent_sign_and_export_without_chf_column():
    rows = parse_depot_csv("ISIN;Anzahl;Währung;Kurs;Wert in CHF\nCH1234567894;10000;CHF;101.50;10150.00\n")
    assert rows[0]["quotation"] == "percent" and rows[0]["statement_price"] == 1.015
    rows = parse_depot_csv("ISIN;Anzahl;Währung;Kurs\nCH0038863350;100;CHF;85.10\n")
    assert rows[0]["statement_price"] == 85.1


def test_trade_list_is_not_a_bank_statement():
    trades = "Datum;Transaktion;ISIN;Anzahl;Betrag\n01.12.2026;Kauf;CH0038863350;100;8510.00\n"
    assert classify(trades)[0] != "bank_statement"


def test_bookings_the_model_sees_in_other_documents_are_dropped(client, monkeypatch):
    client.put("/api/me/facts", json={"ollama_model": "stub"})
    monkeypatch.setattr("app.routers.data._model", lambda pid: "stub")
    monkeypatch.setattr(llm_extract, "extract", lambda *a: {
        "doc_type": "tax_document", "transactions": [{"date": "2026-12-01", "amount": 1800000.0}]})
    doc = client.post("/api/documents", files=[("files", ("s.txt", b"Steuerrechnung Steueramt 1800000.00"))]).json()[0]
    result = wait_for(client, doc["id"])
    assert not result["extracted"]["transactions"]
    assert client.get("/api/records/transactions").json() == []
    client.delete(f"/api/documents/{doc['id']}")


def test_diagnosis_names_no_securities_or_amounts(client):
    from app import diagnose

    row = client.post("/api/records/holdings", json={"isin": "CH0038863350", "name": "NESTLE N", "quantity": 7654321,
                                                     "cost_price": 98.7}).json()
    with db.session() as conn:
        pid = conn.execute("SELECT profile_id FROM holdings WHERE id = ?", (row["id"],)).fetchone()[0]
        text = "\n".join(diagnose.report(conn, pid))
    client.delete(f"/api/records/holdings/{row['id']}")
    assert "value 9 digits | quantity 7 digits | purchase price, 2 digits | from: manual" in text
    assert not any(secret in text for secret in ("CH0038863350", "NESTLE", "7654321", "98.7"))


def test_model_cannot_list_accounts_or_invent_a_bank_value(client, monkeypatch):
    monkeypatch.setattr("app.routers.data._model", lambda pid: "stub")
    monkeypatch.setattr(llm_extract, "extract", lambda *a: {"doc_type": "securities_statement", "holdings": [
        {"name": "Privatkonto", "quantity": 50, "statement_price": 335},
        {"isin": "CH0038863350", "name": "NESTLE N", "quantity": 100, "statement_price": 8510}]})
    content = b"Stueckzahl XY;Titel XY;Kennung\n100;NESTLE N;CH0038863350\n50;Privatkonto;\n"
    doc = client.post("/api/documents", files=[("files", ("depot.csv", content))]).json()[0]
    result = wait_for(client, doc["id"])
    assert result["status"] == "review" and "headings were not recognised" in " ".join(result["warnings"])
    (holding,) = result["extracted"]["holdings"]
    assert holding["isin"] == "CH0038863350" and "statement_price" not in holding
    client.delete(f"/api/documents/{doc['id']}")


def test_table_layout_is_shown_without_its_contents():
    from app.diagnose import table_shape

    text = "Erika Muster;4711\nIBAN;CH93 0076\nAnzahl;Bezeichnung;ISIN;Whg;Wert CHF\n100;NESTLE N;CH0038863350;CHF;8'510.00\n"
    shown = "\n".join(table_shape(text))
    assert "['Anzahl', 'Bezeichnung', 'ISIN', 'Whg', 'Wert CHF']" in shown and "9'999.99" in shown
    assert "read by column headings: yes" in shown
    assert not any(secret in shown for secret in ("NESTLE", "Erika", "8'510", "CH0038863350", "4711"))


@pytest.mark.parametrize("filename,text,expected", [
    ("scan.pdf", "Steuererklärung 2025\nNettolohn gemäss Lohnausweis\nSteuerbares Einkommen\n"
                 "Steuerbares Vermögen", "tax_document"),
    ("Steuern - Steuererklärung 2025.pdf", "Lohnausweis Nettolohn Wertschriften ISIN", "tax_document"),
    ("Steuererklärung 2025 - Lohnausweis.pdf", "Lohnausweis Bruttolohn total Nettolohn", "salary_certificate"),
    ("lohn.pdf", "Lohnausweis Nettolohn. Bitte der Steuererklärung beilegen.", "salary_certificate"),
    ("3a.pdf", "Säule 3a Bescheinigung für die Steuererklärung 2025", "pillar3a"),
])
def test_a_tax_return_is_not_a_salary_certificate(filename, text, expected):
    assert classify(text, filename)[0] == expected
