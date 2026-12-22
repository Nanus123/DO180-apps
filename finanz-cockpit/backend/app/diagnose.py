"""Show where implausibly large totals come from, without names, ISINs, file names or amounts.

    docker compose exec cockpit python -m app.diagnose

Sizes are given as the number of digits before the decimal point, so the output can be shared."""
from collections import defaultdict
from pathlib import Path

from . import db, services

TOP = 5


def digits(value) -> str:
    if not value:
        return "-"
    return f"{len(str(int(abs(value))))} digits"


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
    return lines


def main() -> None:
    db.init()
    with db.session() as conn:
        for number, row in enumerate(conn.execute("SELECT id FROM profiles ORDER BY id").fetchall(), 1):
            print(f"--- profile {number}")
            print("\n".join(report(conn, row["id"])))


if __name__ == "__main__":
    main()
