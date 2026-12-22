"""Show where implausibly large totals come from, without names, ISINs, file names or amounts.

    docker compose exec cockpit /venv/bin/python -m app.diagnose

Sizes are given as the number of digits before the decimal point. For CSV and Excel files it shows
the column headings and the layout of a few rows, with every letter replaced by x and every digit by 9."""
import csv
import re
from collections import defaultdict
from pathlib import Path

from . import db, services
from .ingest import parsers

TOP = 5
_KEPT = {"CHF", "USD", "EUR", "GBP"}


def digits(value) -> str:
    if not value:
        return "-"
    return f"{len(str(int(abs(value))))} digits"


def mask(cell: str) -> str:
    return " ".join(word if word in _KEPT else re.sub(r"[^\W\d_]", "x", re.sub(r"\d", "9", word))
                    for word in cell.split(" "))


def table_shape(text: str) -> list[str]:
    """Headings as they are, rows masked: enough to see the number format, nothing about the holder."""
    lines = [line for line in text.splitlines() if line.strip()]
    delimiter = max((";", "\t", ","), key=lambda d: sum(line.count(d) for line in lines[:40]))
    cells = [next(csv.reader([line], delimiter=delimiter), []) for line in lines]
    detected = parsers._depot_header("\n".join(lines))
    if detected:
        header = detected[0]
    else:                               # the widest row without any digit among the first ones
        candidates = [i for i, row in enumerate(cells[:40])
                      if sum(1 for c in row if c.strip()) >= 3 and not re.search(r"\d", lines[i])]
        header = max(candidates, key=lambda i: len(cells[i]), default=None)
    if header is None:
        return [f"  no heading row found; separator {delimiter!r}, {len(lines)} lines"]
    used = parsers._depot_columns([parsers._depot_cell(c) for c in cells[header]])
    rows = cells[header + 1:]
    shown = rows[:5] + rows[5:][-4:]
    return [f"  separator {delimiter!r}, {len(rows)} rows below the headings",
            f"  read by column headings: {'yes' if parsers.parse_depot_csv(text) else 'NO'}",
            f"  headings: {cells[header]}",
            "  used: " + (", ".join(f"{key} = column {i + 1}" for key, i in sorted(used.items())) or "none"),
            *[f"  row: {[mask(c) for c in row]}" for row in shown]]


def report(conn, pid: int) -> list[str]:
    documents = {d["id"]: f"{d['doc_type']}, {Path(d['path']).suffix[1:]} read as {d['method']}" for d in
                 conn.execute("SELECT id, doc_type, method, path FROM documents WHERE profile_id = ?", (pid,))}

    def origin(row) -> str:
        return documents.get(row["document_id"], row["source"])

    holdings = sorted(services.holdings_view(conn, pid), key=lambda h: -abs(h["value_chf"]))
    lines = [f"SECURITIES: {len(holdings)} positions, total {digits(sum(h['value_chf'] for h in holdings))}"]
    for h in holdings[:TOP]:
        if h["price"] is not None:
            listing = Path(h["symbol"]).suffix or "no suffix"
            used = f"market price in {h['quote_currency']} ({listing}), {digits(h['price'])}"
        elif h["statement_price"]:
            used = f"bank value per unit, {digits(h['statement_price'])}"
        else:
            used = f"purchase price, {digits(h['cost_price'])}"
        lines.append(f"  value {digits(h['value_chf'])} | quantity {digits(h['quantity'])} | {used}"
                     f"{' | percent' if h['quotation'] else ''} | from: {origin(h)}")

    assets = sorted(db.rows(conn, "assets", pid), key=lambda a: -abs(a["value"] or 0))
    lines.append(f"ACCOUNTS AND ASSETS: {len(assets)}")
    for a in assets[:TOP]:
        yearly = f" | yearly contribution {digits(a['annual_contribution'])}" if a["annual_contribution"] else ""
        lines.append(f"  {a['kind']}: {digits(a['value'])}{yearly} | from: {origin(a)}")

    for table, column in (("transactions", "amount"), ("income", "gross"), ("deductions", "amount")):
        groups = defaultdict(list)
        for row in db.rows(conn, table, pid):
            groups[origin(row)].append(abs(row[column] or (row.get("net") if table == "income" else 0) or 0))
        lines.append(f"{table.upper()}:" + ("" if groups else " none"))
        lines += [f"  {len(v)} from {source}, largest {digits(max(v))}" for source, v in groups.items()]

    facts = db.facts(conn, pid)
    settings = ("pk_interest", "conversion_rate", "return_3a", "retirement_age", "replacement_target")
    lines.append("SETTINGS: " + ", ".join(f"{k}={facts[k]}" for k in settings if k in facts))
    plan = services.pension_view(conn, pid)
    lines.append(f"RETIREMENT: {digits(plan['total_year'])} a year, {plan['years_to_go']} years to go; "
                 + ", ".join(f"{name}: {digits(v)}" for name, v in plan["pillars"].items()))
    for d in conn.execute("SELECT doc_type, path, text FROM documents WHERE profile_id = ?", (pid,)):
        suffix = Path(d["path"]).suffix.lower()
        if suffix in (".csv", ".xlsx") and d["doc_type"] != "bank_statement":
            lines.append(f"TABLE FILE ({suffix[1:]}, taken as {d['doc_type']}):")
            lines += table_shape(d["text"] or "")
    return lines


def main() -> None:
    db.init()
    with db.session() as conn:
        for number, row in enumerate(conn.execute("SELECT id FROM profiles ORDER BY id").fetchall(), 1):
            print(f"--- profile {number}")
            print("\n".join(report(conn, row["id"])))


if __name__ == "__main__":
    main()
