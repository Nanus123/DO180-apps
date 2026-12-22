
from app.ingest.parsers import bank_statement

NEWEST_FIRST = """Kontoauszug CH93 0076 2011 6238 5295 7
Datum Text Belastung Gutschrift Valuta Saldo
14.12.2026 Debit Card Nr. xxxx 1234, Coop-1000 Musterdorf Auftrags-Nr.L1AB-1 23.40 14.12.2026 1'119.00
13.12.2026 Debit Card Nr. xxxx 1234, MIGROS MM Musterdorf ¹ 26.00
13.12.2026 e-Banking: Muster AG Auftrags-Nr.Z100 3'000.00 13.12.2026 1'142.40
11.12.2026 Auftraggeber: ERIKA MUSTER Auftrags-Nr.Z101 3'619.85 11.12.2026 4'168.40
10.12.2026 Kontoübertrag: Erika Muster Auftrags-Nr.Z102 175.00 10.12.2026 548.55
Saldovortrag 373.55
"""


def amounts(result):
    return sorted(t["amount"] for t in result["transactions"])


def test_amounts_are_not_confused_with_balances_and_signs_follow_them():
    result = bank_statement(NEWEST_FIRST)
    assert amounts(result) == [-3000, -26, -23.4, 175, 3619.85]
    assert result["reconciled"] and not result["warnings"]
    assert result["assets"][0]["name"] == "Account …2957" and result["assets"][0]["value"] == 1119
    assert not any("1'119" in t["description"] for t in result["transactions"])


def test_oldest_first_gives_the_same_bookings():
    lines = NEWEST_FIRST.splitlines()
    oldest = "\n".join(lines[:2] + [lines[-1]] + lines[2:-1][::-1])
    result = bank_statement(oldest)
    assert amounts(result) == [-3000, -26, -23.4, 175, 3619.85] and not result["warnings"]


def test_without_balances_the_text_decides_and_doubt_is_reported():
    result = bank_statement("01.12.2026 Debit Card Nr. 1, LIDL 7.05\n02.12.2026 Gutschrift Muster 50.00\n"
                            "03.12.2026 Kontoübertrag: Muster 10.00\n")
    assert amounts(result) == [-10, -7.05, 50] and "1 bookings" in result["warnings"][0]
    assert not result["reconciled"]
