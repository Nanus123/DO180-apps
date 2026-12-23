"""Upload -> text -> understand -> write records, with full undo."""
import json
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from .. import db, ollama
from . import etax, llm_extract
from .categorize import CATEGORIES, Categorizer
from .extract import extract
from .numbers import parse_date
from .parsers import DOC_TYPES, PARSERS, classify, document_date, document_year, isin_valid

log = logging.getLogger("ingest")
# One document at a time: the model is the bottleneck and laptop VRAM is shared.
executor = ThreadPoolExecutor(max_workers=1)

# Columns that identify "the same thing" so a newer document updates it instead of duplicating.
_IDENTITY = {
    "income": ("year", "kind", "employer"),
    "assets": ("kind", "name"),
    "holdings": ("isin",),
    "insurances": ("kind", "provider"),
    "deductions": ("year", "kind", "note"),
    "watchlist": ("symbol",),
}


def _update(document_id: int, **fields) -> None:
    with db.session() as conn:
        sets = ", ".join(f"{k} = ?" for k in fields)
        conn.execute(f"UPDATE documents SET {sets} WHERE id = ?", [*fields.values(), document_id])


def _securities_only(rows: list) -> list[dict]:
    """A model also lists bank accounts as positions, and may invent what only an exact reader knows."""
    kept = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        isin = str(row.get("isin") or "").replace(" ", "").upper()
        valid = len(isin) == 12 and isin.isalnum() and isin[:2].isalpha() and isin_valid(isin)
        if valid or row.get("symbol"):
            kept.append({**{k: v for k, v in row.items() if k not in ("statement_price", "quotation", "as_of")},
                         "isin": isin if valid else ""})
    return kept


def _merge(rules: dict, model_data: dict) -> dict:
    """Model output wins per table; rule results fill tables the model left empty.
    Bank transactions from a structured export are always taken from the parser."""
    out = {t: model_data.get(t) or rules.get(t) or [] for t in db.RECORD_TABLES}
    if rules.get("transactions"):
        out["transactions"] = rules["transactions"]
    return out


def process(document_id: int, model: str) -> None:
    try:
        _process(document_id, model)
    except Exception as exc:                                  # surfaced to the user, never silent
        log.error("document %s failed: %s", document_id, traceback.format_exc())
        _update(document_id, status="failed", message=f"{type(exc).__name__}: {exc}"[:400])


def _process(document_id: int, model: str) -> None:
    with db.session() as conn:
        doc = dict(conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone())
    _update(document_id, status="processing", message="Reading the file")
    warnings: list[str] = []
    try:
        xml = etax.read(Path(doc["path"]))
        if xml is not None:
            _process_statement(doc, *etax.parse(xml))
            return
    except etax.EtaxError as exc:
        warnings.append(str(exc))
    text, method, images = extract(Path(doc["path"]))
    doc_type, score = classify(text, doc["filename"])
    _update(document_id, text=text[:400000], method=method, doc_type=doc_type)

    rules = PARSERS[doc_type](text) if doc_type in PARSERS else {}
    warnings += rules.pop("warnings", [])

    used_model = False
    model_data: dict = {}
    exact = bool(rules.pop("structured", False) or rules.get("transactions"))
    # Some readers need no second opinion either: a statement whose balances add up, a purchase contract.
    structured_export = exact and method in ("text", "excel") or bool(rules.pop("final", False))
    if model and not structured_export:
        _update(document_id, message=f"Analysing with {model}")
        try:
            model_data = llm_extract.extract(model, text, doc["filename"], images)
            used_model = True
        except ollama.OllamaError as exc:
            warnings.append(f"AI reading skipped: {exc}")

    if model_data.get("holdings"):
        model_data["holdings"] = _securities_only(model_data["holdings"])
    data = _merge(rules, model_data)
    if used_model and model_data.get("doc_type") in set(DOC_TYPES) - {"other"} and score < 5:
        doc_type = model_data["doc_type"]
    # A model also "finds" bookings in tax returns, trade slips and the like. They are not cash flow.
    if doc_type != "bank_statement":
        data["transactions"] = []

    year = document_year(text)
    for row in data["income"] + data["deductions"]:
        row["year"] = row.get("year") or year or date.today().year
    for row in data["assets"]:
        row["as_of"] = parse_date(row.get("as_of")) or document_date(text)

    if used_model:
        missing = llm_extract.unverified_amounts({t: data[t] for t in data if t != "transactions"
                                                  or not rules.get("transactions")}, text)
        # Derived yearly premiums are expected to differ from the printed monthly figure.
        missing = [m for m in missing if not (m.startswith("insurances.premium_year")
                                              and any(r.get("_derived") for r in data["insurances"]))]
        if missing and method != "ocr":
            warnings.append("Amounts not found literally in the document: " + "; ".join(missing[:6]))
        elif missing:
            warnings.append("Some amounts could not be confirmed in the scanned text: " + "; ".join(missing[:6]))

    if method in ("text", "excel") and data["holdings"] and used_model and not exact:
        warnings.append("The column headings were not recognised, so the AI model read this table. "
                        "Check every value before adding it.")

    if used_model and doc_type in ("other", "invoice") and data["assets"]:
        warnings.append("This is not a kind of document that states what you own. "
                        "Check each amount before adding it.")

    count = sum(len(v) for v in data.values())
    if not count:
        warnings.append("Nothing could be extracted automatically. The text is still available to the advisor.")
    elif doc_type == "tax_document":
        warnings.append("A tax return or assessment repeats figures from your other documents. "
                        "Check for duplicates before adding them.")
    _finish(doc, doc_type, text, data, warnings, known=used_model or doc_type in PARSERS)


def _process_statement(doc: dict, records: dict, summary: dict) -> None:
    """E-tax statements are structured data from the bank: no model, no guessing."""
    data = {t: records.get(t) or [] for t in db.RECORD_TABLES}
    text = etax.describe(records, summary)
    _update(doc["id"], text=text[:400000], method="e-tax statement", doc_type="tax_statement")
    warnings = _statement_checks(doc, data, summary)
    if not any(data.values()):
        warnings.append("The statement lists no accounts, securities or income.")
    _finish(doc, "tax_statement", text, data, warnings, known=True)
    notes = []
    if summary["withholding_claim"]:
        notes.append(f"Withholding tax to reclaim: CHF {summary['withholding_claim']:,.2f}.")
    if summary["other_fees"]:
        notes.append(f"CHF {summary['other_fees']:,.2f} of fees not counted as deductible; check them.")
    with db.session() as conn:
        for note in notes:
            conn.execute("UPDATE documents SET message = TRIM(message || '. ' || ?, '. ') WHERE id = ?",
                         (note.rstrip("."), doc["id"]))


def _statement_checks(doc: dict, data: dict, summary: dict) -> list[str]:
    """Reasons to let the user look before the figures reach the dashboards."""
    year, warnings = summary["year"], []
    if abs(summary["gross_revenue"] - summary["stated_gross_revenue"]) > 1:
        warnings.append(f"Income read (CHF {summary['gross_revenue']:,.2f}) differs from the statement's own total "
                        f"(CHF {summary['stated_gross_revenue']:,.2f}).")
    if year < date.today().year - 1:
        warnings.append(f"This statement is for {year}: positions and balances may be out of date.")
    if summary["missing_value"]:
        warnings.append(f"{summary['missing_value']} positions have no tax value in the statement; "
                        "they count as zero until you add a price.")
    if summary["missing_isin"]:
        warnings.append(f"{summary['missing_isin']} positions have no ISIN; check that they are not listed already.")
    with db.session() as conn:
        def others(table):
            return [r for r in db.rows(conn, table, doc["profile_id"])
                    if r["document_id"] != doc["id"] and r["source"] != "demo"]

        unnamed = [h for h in others("holdings") if not h["isin"]]
        if unnamed and data["holdings"]:
            warnings.append(f"{len(unnamed)} holdings without ISIN are recorded and may be the same securities.")
        names = {a["name"] for a in data["assets"]}
        accounts = [a for a in others("assets") if a["kind"] == "account" and a["name"] not in names]
        if accounts and any(a["kind"] == "account" for a in data["assets"]):
            warnings.append("Other account balances are recorded (" + ", ".join(a["name"] or "unnamed" for a in
                            accounts[:4]) + "). Check that none of them is an account in this statement.")
        sources = {r["employer"] for r in data["income"]}
        if data["income"] and any(r["year"] == year and r["kind"] in ("dividend", "interest")
                                  and r["employer"] not in sources for r in others("income")):
            warnings.append(f"Investment income for {year} is already recorded; it may be counted twice.")
    return warnings


def _finish(doc: dict, doc_type: str, text: str, data: dict, warnings: list[str], known: bool) -> None:
    document_id = doc["id"]
    count = sum(len(v) for v in data.values())
    _index(document_id, doc["profile_id"], text)
    _update(document_id, doc_type=doc_type, extracted=json.dumps(data), warnings=json.dumps(warnings))

    if count and not warnings and known:
        summary = apply(document_id, data)
        _update(document_id, status="applied", message=summary)
    else:
        _update(document_id, status="review" if count else "stored",
                message="Please check the extracted values" if count else "Stored as reference")


def apply(document_id: int, data: dict) -> str:
    """Write extracted records. Replaced rows are kept on the document so undo can restore them."""
    with db.session() as conn:
        doc = conn.execute("SELECT profile_id FROM documents WHERE id = ?", (document_id,)).fetchone()
        pid = doc["profile_id"]
        _remove_records(conn, document_id)
        memory = {r["description"]: r["category"] for r in
                  conn.execute("SELECT * FROM category_memory WHERE profile_id = ?", (pid,))}
        categorizer = Categorizer(memory)
        existing_tx = {}
        for t in db.rows(conn, "transactions", pid):
            key = (t["date"], round(t["amount"] or 0, 2), t["description"])
            existing_tx[key] = existing_tx.get(key, 0) + 1
        replaced, counts = [], {}
        for table in db.RECORD_TABLES:
            for raw in data.get(table) or []:
                try:
                    row = db.clean_record(table, raw)
                except (ValueError, TypeError):
                    continue
                if not any(v not in (None, "") for v in row.values()):
                    continue
                if table == "transactions":
                    row["date"] = parse_date(row.get("date"))
                    if not row["date"] or row.get("amount") is None:
                        continue
                    key = (row["date"], round(row["amount"], 2), row.get("description"))
                    if existing_tx.get(key, 0) > 0:          # already imported from an overlapping export
                        existing_tx[key] -= 1
                        continue
                    if row.get("category") not in CATEGORIES:
                        row["category"] = categorizer.categorize(row.get("description") or "", row["amount"])
                else:
                    identity = _IDENTITY[table]
                    if table == "holdings":
                        # The same security is named by ISIN in one file and by Valor in another.
                        isin = row.get("isin") or ""
                        if not row.get("valor") and isin.startswith("CH") and isin[2:11].isdigit():
                            row["valor"] = str(int(isin[2:11]))
                        keys = [c for c in ("isin", "valor") if row.get(c)] or \
                               [c for c in ("symbol",) if row.get(c)]
                        where = " OR ".join(f"{c} = ?" for c in keys)
                        if "valor" in keys:          # a Swiss ISIN contains the Valor number
                            where += " OR (isin LIKE 'CH%' AND CAST(substr(isin, 3, 9) AS INTEGER) = ?)"
                    else:
                        keys = list(identity) if row.get(identity[0]) not in (None, "") else []
                        where = " AND ".join(f"ifnull({c},'') = ifnull(?,'')" for c in keys)
                    if keys:
                        old = conn.execute(
                            f"SELECT * FROM {table} WHERE profile_id = ? AND ({where}) "
                            "AND ifnull(document_id, -1) != ?",
                            [pid, *[row.get(c) for c in keys],
                             *([row["valor"]] if table == "holdings" and "valor" in keys else []),
                             document_id]).fetchall()
                        for previous in old:
                            previous = dict(previous)
                            if (table == "assets" and previous.get("as_of") and row.get("as_of")
                                    and previous["as_of"] > row["as_of"]):
                                row = None                    # we already hold a newer balance
                                break
                            # A statement describes a past date: a position entered later is more current.
                            if (table == "holdings" and row.get("as_of")
                                    and (previous.get("as_of") or previous["created_at"][:10]) > row["as_of"]):
                                row = None
                                break
                            for keep in ("symbol", "tv_symbol", "cost_price", "buy_date", "asset_class",
                                         "statement_price", "quotation", "isin", "valor"):
                                if table == "holdings" and not row.get(keep):
                                    row[keep] = previous.get(keep)
                            replaced.append({"table": table, "row": previous})
                            conn.execute(f"DELETE FROM {table} WHERE id = ?", (previous["id"],))
                        if row is None:
                            continue
                db.insert(conn, table, pid, row, source="document", document_id=document_id)
                counts[table] = counts.get(table, 0) + 1
        conn.execute("UPDATE documents SET replaced = ? WHERE id = ?", (json.dumps(replaced), document_id))
    return "Added " + (", ".join(f"{n} {t}" for t, n in counts.items()) or "nothing new")


def _remove_records(conn, document_id: int) -> None:
    for table in db.RECORD_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE document_id = ?", (document_id,))
    row = conn.execute("SELECT replaced FROM documents WHERE id = ?", (document_id,)).fetchone()
    for item in json.loads(row["replaced"] or "[]"):
        previous = item["row"]
        cols = ", ".join(previous)
        marks = ", ".join("?" for _ in previous)
        conn.execute(f"INSERT OR IGNORE INTO {item['table']} ({cols}) VALUES ({marks})", list(previous.values()))
    conn.execute("UPDATE documents SET replaced = '[]' WHERE id = ?", (document_id,))


def undo(document_id: int) -> None:
    with db.session() as conn:
        _remove_records(conn, document_id)


def _chunks(text: str, size: int = 1400, overlap: int = 200):
    text = text.strip()
    for start in range(0, len(text), size - overlap):
        yield text[start:start + size]


def _index(document_id: int, profile_id: int, text: str) -> None:
    """Store passages (with embeddings if a local embedding model exists) for the advisor."""
    chunks = list(_chunks(text))[:60]
    with db.session() as conn:
        conn.execute("DELETE FROM doc_chunks WHERE document_id = ?", (document_id,))
    if not chunks:
        return
    import numpy as np

    vectors = ollama.embed(chunks)
    with db.session() as conn:
        for i, chunk in enumerate(chunks):
            blob = np.asarray(vectors[i], dtype="float32").tobytes() if vectors else None
            conn.execute("INSERT INTO doc_chunks (document_id, profile_id, text, embedding) VALUES (?,?,?,?)",
                         (document_id, profile_id, chunk, blob))
