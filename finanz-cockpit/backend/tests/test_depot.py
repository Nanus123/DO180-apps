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


# Invented figures, laid out like a Swiss e-banking export with repeated headings and no ISIN.
VALOR_EXPORT = ";".join([
    "Anlagekategorie", "Anz./Nom.", "Anz./Nom.", "Währung", "Bezeichnung", "Valor/IBAN/MBS", "Marktkurs",
    "Marktkurs", "Einstandskurs", "Einstandskurs", "Marktwert (G)", "Einstandswert (G)", "Marktwert (B)",
    "Einstandswert (B)", "Devisenkurs", "Deviseneinstandskurs", "Fälligkeit"]) + """
Aktien und Ähnliches;100;Stk.;USD;Sample Fund;11111111;9.500;USD;8.00;USD;950.00;800.00;760.00;700.00;0.80000;0.85000;
Aktien und Ähnliches;20;Stk.;CHF;NESTLE N;3886335;85.10;CHF;90.00;CHF;1702;1800;1702;1800;;;
Obligationen;10000;CHF;CHF;Sample Bond;22222222;101.50%;CHF;99.00%;CHF;10150;9900;10150;9900;;;
Liquidität;5000.00;CHF;CHF;Privatkonto;CH93 0076 2011 6238 5295 7;;;;;5000.00;;5000.00;;;;
"""


def test_export_identified_by_valor_with_repeated_headings():
    result = securities_statement(VALOR_EXPORT)
    assert result["structured"] and not result["warnings"]
    rows = {r["valor"]: r for r in result["holdings"]}
    assert list(rows) == ["11111111", "3886335", "22222222"]
    fund = rows["11111111"]
    assert (fund["quantity"], fund["currency"], fund["statement_price"], fund["cost_price"]) == (100, "USD", 7.6, 8)
    assert rows["3886335"]["statement_price"] == 85.1
    assert rows["22222222"]["quotation"] == "percent" and rows["22222222"]["statement_price"] == 1.015
    assert [(a["name"], a["value"]) for a in result["assets"]] == [("Account …2957", 5000)]
    assert classify(VALOR_EXPORT)[0] == "securities_statement"


def test_utf16_export_is_readable(tmp_path):
    from app.ingest.extract import extract

    path = tmp_path / "d.csv"
    path.write_bytes(VALOR_EXPORT.encode("utf-16"))
    assert len(parse_depot_csv(extract(path)[0])) == 3


def test_valor_rows_match_the_same_security_known_by_isin_and_get_a_ticker(client, monkeypatch):
    from app.market import providers
    from app.routers import analysis

    client.post("/api/records/holdings", json={"isin": "CH0038863350", "quantity": 5}).json()["id"]
    doc = client.post("/api/documents", files=[("files", ("v.csv", VALOR_EXPORT.encode()))]).json()[0]
    assert wait_for(client, doc["id"])["status"] == "applied"
    rows = client.get("/api/records/holdings").json()
    nestle = [r for r in rows if r["valor"] == "3886335"]
    assert len(rows) == 3 and len(nestle) == 1 and nestle[0]["isin"] == "CH0038863350", rows

    monkeypatch.setattr(providers, "six_by_valor", lambda valor: None if valor != "11111111" else
                        {"ISIN": "IE00B4L5Y983", "ValorSymbol": "SMPL", "TradingBaseCurrency": "CHF"})
    monkeypatch.setattr(providers, "yahoo_lookup", lambda isin: [])
    pid = nestle[0]["profile_id"]
    errors = analysis._resolve_missing_symbols(pid)
    fund = next(r for r in client.get("/api/records/holdings").json() if r["valor"] == "11111111")
    assert (fund["isin"], fund["symbol"]) == ("IE00B4L5Y983", "SMPL.SW")
    assert not errors                      # the bond quoted in percent is not looked up
    client.delete(f"/api/documents/{doc['id']}")
