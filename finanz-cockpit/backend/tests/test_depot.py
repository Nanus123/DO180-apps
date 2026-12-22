from app.ingest.parsers import classify, parse_depot_csv, securities_statement

from test_api import wait_for

EXPORT = """Depotübersicht per 18.12.2026;;;;;;;
Kundennummer;4711;;;;;;
;;;;;;;
Anlagekategorie;Anzahl/Nominal;Bezeichnung;ISIN;Whg.;Ø Einstandskurs;Kurs;Wert (CHF)
Aktien;100;NESTLE N;CH0038863350;CHF;95.20;85.10;8'510.00
ETF Aktienfonds;200;World ETF;IE00B4L5Y983;USD;80.00;112.50;20'000.00
ETF Aktienfonds;100;World ETF;IE00B4L5Y983;USD;110.00;112.50;10'000.00
Obligation;10'000;Bond 1.5%;CH1234567894;CHF;99.00%;101.50%;10'150.00
Konto;;Privatkonto;;CHF;;;5'000.00
Total;;;;;;;53'660.00
"""


def test_positions_from_a_depot_export():
    rows = {r["isin"]: r for r in parse_depot_csv(EXPORT)}
    assert list(rows) == ["CH0038863350", "IE00B4L5Y983", "CH1234567894"]
    etf = rows["IE00B4L5Y983"]
    assert (etf["quantity"], etf["currency"], etf["cost_price"], etf["statement_price"]) == (300, "USD", 90, 100)
    assert etf["asset_class"] == "fund" and etf["as_of"] == "2026-12-18" and etf["name"] == "World ETF"
    assert rows["CH1234567894"]["quotation"] == "percent"
    assert classify(EXPORT)[0] == "securities_statement"


def test_comma_and_english_headings_with_ticker_only():
    rows = parse_depot_csv('Symbol,Name,Quantity,Currency,Cost Price\nAAPL,"Apple, Inc.",5,USD,150.5\n')
    assert [(r["symbol"], r["name"], r["quantity"], r["cost_price"]) for r in rows] == [("AAPL", "Apple, Inc.", 5, 150.5)]


def test_trade_history_is_not_turned_into_positions():
    trades = "Datum;Transaktion;ISIN;Anzahl;Währung\n01.03.2026;Kauf;CH0038863350;100;CHF\n"
    result = securities_statement(trades)
    assert result["holdings"] == [] and "list of trades" in result["warnings"][0]


def test_upload_fills_the_portfolio_and_a_new_export_updates_it(client):
    def upload(content, name):
        doc = client.post("/api/documents", files=[("files", (name, content.encode("cp1252")))]).json()[0]
        return wait_for(client, doc["id"])

    doc = upload(EXPORT, "depot.csv")
    assert (doc["doc_type"], doc["status"]) == ("securities_statement", "applied"), doc
    upload(EXPORT.replace(";100;NESTLE", ";120;NESTLE"), "depot2.csv")
    rows = {r["isin"]: r for r in client.get("/api/records/holdings").json()}
    assert len(rows) == 3 and rows["CH0038863350"]["quantity"] == 120
    for document in client.get("/api/documents").json():
        client.delete(f"/api/documents/{document['id']}")
