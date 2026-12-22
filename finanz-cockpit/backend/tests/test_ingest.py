import numpy as np

from app.ingest import numbers, parsers
from app.ingest.categorize import Categorizer
from app.market import indicators


def test_swiss_amounts_and_dates():
    assert numbers.parse_amount("1'234.50") == 1234.5
    assert numbers.parse_amount("1’234.50") == 1234.5
    assert numbers.parse_amount("1.234,50") == 1234.5
    assert numbers.parse_amount("12.00-") == -12
    assert numbers.parse_amount("CHF 5 280.–") == 5280
    assert numbers.parse_date("31.12.2026") == "2026-12-31"
    assert numbers.parse_date("2026-02-30") is None


def test_bank_csv_with_debit_and_credit_columns():
    text = ("Kontoauszug;;;\nDatum;Buchungstext;Belastung CHF;Gutschrift CHF;Saldo\n"
            "25.11.2026;Lohn Muster AG;;9'290.00;12'000.00\n01.12.2026;Migros Thalwil;84.35;;11'915.65\n")
    assert parsers.classify(text)[0] == "bank_statement"
    rows = parsers.parse_bank_csv(text)
    assert [r["amount"] for r in rows] == [9290.0, -84.35]


def test_camt053():
    xml = """<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>
    <Stmt><Acct><Id><IBAN>CH9300762011623852957</IBAN></Id></Acct>
    <Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="CHF">5000.00</Amt><Dt><Dt>2026-11-30</Dt></Dt></Bal>
    <Ntry><Amt Ccy="CHF">120.50</Amt><CdtDbtInd>DBIT</CdtDbtInd><BookgDt><Dt>2026-11-03</Dt></BookgDt>
    <AddtlNtryInf>SBB Ticket</AddtlNtryInf></Ntry></Stmt></BkToCstmrStmt></Document>"""
    out = parsers.bank_statement(xml)
    assert out["transactions"][0]["amount"] == -120.5
    assert out["assets"][0]["value"] == 5000


def test_salary_certificate():
    text = ("Lohnausweis 2025\nMuster Technik AG\n1. Lohn 120'000.00\n8. Bruttolohn total 128'000.00\n"
            "9. Beiträge AHV/IV/EO/ALV/NBUV 8'500.00\n10.1 Ordentliche Beiträge berufliche Vorsorge 7'600.00\n"
            "11. Nettolohn 111'900.00\n")
    assert parsers.classify(text)[0] == "salary_certificate"
    row = parsers.salary_certificate(text)["income"][0]
    assert (row["year"], row["gross"], row["net"], row["bvg_contrib"]) == (2025, 128000, 111900, 7600)
    assert row["employer"] == "Muster Technik AG"


def test_pension_and_securities():
    pk = parsers.pension_certificate("Vorsorgeausweis per 01.01.2026\nAltersguthaben 145'300.00\n"
                                     "Einkaufspotenzial 62'000.00\n")
    assert pk["assets"][0]["value"] == 145300 and pk["assets"][0]["buyin_potential"] == 62000
    assert parsers.isin_valid("CH0038863350") and not parsers.isin_valid("CH0038863351")
    depot = parsers.securities_statement("Depotauszug\n120 Nestle SA CH0038863350 CHF 9'876.00\n")
    assert depot["holdings"][0]["quantity"] == 120


def test_categorizer_learns():
    categorizer = Categorizer({"seeclub zahlung": "Travel & leisure", "musterhof zahlung": "Groceries"})
    assert categorizer.categorize("SBB CFF FFS", -20) == "Transport"
    assert categorizer.categorize("Seeclub Zahlung 123", -90) == "Travel & leisure"


def test_indicators():
    close = np.linspace(100, 200, 300)
    history = [{"date": f"d{i}", "open": c, "high": c, "low": c, "close": c, "volume": 1, "source": "t"}
               for i, c in enumerate(close)]
    result = indicators.analyse(history, series=True)
    assert result["rsi14"] == 100 and result["sma200"] < result["sma50"] < result["close"]
    assert result["max_drawdown"] == 0 and len(result["series"]["rsi"]) == 300
    flat = indicators.analyse([{**history[0], "date": str(i)} for i in range(30)])
    assert flat["rsi14"] == 50
