import io
import zipfile

import pytest

from app.ingest import archive, etax

import etax_sample
from test_api import wait_for


def test_statement_values():
    records, summary = etax.parse(etax_sample.statement())
    assert [(h["isin"], h["quantity"], h["statement_price"]) for h in records["holdings"]] == [
        ("CH0038863350", 100, 85.1), ("IE00B4L5Y983", 300, 100.0)]
    assert records["assets"][0] == {"kind": "account", "name": "Account …2957", "value": 23000,
                                    "as_of": "2025-12-31", "note": "Beispielbank"}
    assert {r["kind"]: r["gross"] for r in records["income"]} == {"interest": 50, "dividend": 370}
    assert records["deductions"][0]["amount"] == 90
    assert summary["gross_revenue"] == summary["stated_gross_revenue"] == 420
    assert summary["withholding_claim"] == 105
    assert "Erika" not in etax.describe(records, summary)


@pytest.mark.parametrize("filler,per_sheet", [(0, 3), (60, 3), (60, 2)])
def test_statement_is_read_back_from_barcode_sheets(tmp_path, filler, per_sheet):
    xml = etax_sample.statement(filler=filler)
    assert filler == 0 or len(etax_sample.symbols(xml)) > 2
    path = tmp_path / "scan.pdf"
    path.write_bytes(etax_sample.pdf(xml, per_sheet))
    assert etax.read(path) == xml


def test_missing_barcode_is_reported_not_guessed():
    codes = [(1, i * 10.0, 0.0, bytes(part)) for i, part in enumerate([b"x\x9c partial", b"rest"])]
    assert etax.assemble(codes) is None


def test_import_applies_values_and_undo_removes_them(client):
    upload = client.post("/api/documents", files=[("files", ("auszug.pdf", etax_sample.pdf(etax_sample.statement())))])
    doc = wait_for(client, upload.json()[0]["id"])
    assert (doc["doc_type"], doc["status"]) == ("tax_statement", "applied"), doc
    holdings = client.get("/api/portfolio").json()["holdings"]
    assert sorted(h["value_chf"] for h in holdings) == [8510, 30000]
    assert all(h["priced_at_statement"] and not h["fx_missing"] for h in holdings)
    client.post(f"/api/documents/{doc['id']}/undo")
    assert client.get("/api/records/holdings").json() == []
    client.delete(f"/api/documents/{doc['id']}")


def test_position_entered_later_is_not_overwritten_by_a_statement(client):
    mine = client.post("/api/records/holdings", json={"isin": "CH0038863350", "quantity": 140}).json()["id"]
    upload = client.post("/api/documents", files=[("files", ("s.xml", etax_sample.statement(bank="Zweitbank")))])
    doc_id = upload.json()[0]["id"]
    wait_for(client, doc_id)
    rows = {r["isin"]: r["quantity"] for r in client.get("/api/records/holdings").json()}
    assert rows == {"CH0038863350": 140, "IE00B4L5Y983": 300}
    client.delete(f"/api/documents/{doc_id}")
    client.delete(f"/api/records/holdings/{mine}")


def _zip(entries: dict) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in entries.items():
            z.writestr(name, content)
    return buffer.getvalue()


def test_zip_with_nested_zips(client):
    inner = _zip({"Bank/notiz.txt": "Kontoauszug Saldo 10.00", "programm.exe": b"MZ"})
    outer = _zip({"../../etc/Löhne.txt": "Hinweis", "Unterlagen.zip": inner, "__MACOSX/._x": b"0",
                  "kopie.txt": "Hinweis"})
    results = client.post("/api/documents", files=[("files", ("Steuern.zip", outer))]).json()
    names = [r["filename"] for r in results if "id" in r]
    assert names == ["etc - Löhne.txt", "Unterlagen.zip - Bank - notiz.txt"]
    errors = " ".join(r["error"] for r in results if "error" in r)
    assert "programm.exe (file type not supported)" in errors and "Already uploaded" in errors
    for r in results:
        if "id" in r:
            wait_for(client, r["id"])
            client.delete(f"/api/documents/{r['id']}")


def test_zip_limits():
    bomb = _zip({"big.txt": b"0" * 3000})
    assert list(archive.walk(io.BytesIO(bomb), 1000)) == [(("big.txt",), None, "too large")]
    deep = _zip({"a.txt": "a"})
    for _ in range(6):
        deep = _zip({"in.zip": deep})
    assert [problem for _, _, problem in archive.walk(io.BytesIO(deep), 10_000)] == ["ZIP nested too deeply"]
    with pytest.raises(archive.ArchiveError):
        list(archive.walk(io.BytesIO(b"not a zip"), 1000))


def test_older_database_gets_the_new_columns(client):
    from app import db

    with db.session() as conn:
        conn.execute("ALTER TABLE holdings DROP COLUMN statement_price")
    db.init()
    with db.session() as conn:
        assert "statement_price" in {r["name"] for r in conn.execute("PRAGMA table_info(holdings)")}
