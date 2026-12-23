"""Views assembled from stored records; used by both the API and the advisor."""
import json
from collections import defaultdict
from datetime import date

from . import db
from .advice import health, insurance, pension
from .market import indicators, providers
from .tax import builder, engine, optimizer


def household_partner(conn, profile_id: int) -> int | None:
    """The partner's id, only if both profiles name each other and both allow sharing."""
    mine = db.facts(conn, profile_id)
    other_id = mine.get("partner_id")
    if not (mine.get("household_share") and other_id):
        return None
    other = db.facts(conn, int(other_id))
    if other.get("household_share") and int(other.get("partner_id") or 0) == profile_id:
        return int(other_id)
    return None


def holdings_view(conn, profile_id: int) -> list[dict]:
    out = []
    for holding in db.rows(conn, "holdings", profile_id):
        # A market quote cannot be multiplied with a face amount.
        symbol = "" if holding["quotation"] == "percent" else holding["symbol"] or ""
        found = conn.execute("SELECT * FROM quotes WHERE symbol = ?", (symbol,)).fetchone()
        quote = builder.usable_quote(conn, holding, found)
        rejected = bool(found) and quote is None       # then the price history is not to be trusted either
        analysis = (indicators.analyse(providers.history(conn, symbol)) if symbol and not rejected
                    else {"available": False})
        currency = (quote["currency"] if quote else holding["currency"]) or "CHF"
        rate = builder.fx_to_chf(conn, currency)
        price = quote["price"] if quote else None
        quantity, cost = holding["quantity"] or 0, holding["cost_price"]
        value = builder.holding_value(conn, holding, quote)
        # The purchase price is in the position's currency, which need not be the listing's.
        paid_rate = builder.fx_to_chf(conn, holding["currency"] or "CHF")
        known = (holding["currency"] or "CHF").upper() == "CHF" or paid_rate != 1.0 or holding["currency"] == currency
        gain = price * rate / (cost * paid_rate) - 1 if price is not None and cost and known else None
        pl = None if gain is None else quantity * (price * rate - cost * paid_rate)
        out.append({
            **holding, "price": price, "quote_currency": currency, "value_chf": round(value, 2),
            "quote_rejected": rejected,
            "priced_at_cost": price is None and not holding["statement_price"],
            "priced_at_statement": price is None and bool(holding["statement_price"]),
            "fx_missing": (currency.upper() != "CHF" and rate == 1.0
                           and not (price is None and holding["statement_price"])),
            "pl_chf": None if pl is None else round(pl, 2),
            "pl_pct": None if pl is None else round(gain, 4),
            "analysis": analysis,
            "external": json.loads(quote["extra"]) if quote else {},
            "quote_source": quote["source"] if quote else None,
            "fetched_at": quote["fetched_at"] if quote else None,
        })
    return out


def net_worth(conn, profile_id: int) -> dict:
    groups: dict[str, float] = defaultdict(float)
    items = []
    files = {r["id"]: r["filename"] for r in
             conn.execute("SELECT id, filename FROM documents WHERE profile_id = ?", (profile_id,))}
    labels = {"account": "Cash & accounts", "cash": "Cash & accounts", "3a": "Pillar 3a", "pk": "Pension fund",
              "vested": "Pension fund", "property": "Property", "property_abroad": "Property", "vehicle": "Vehicle", "debt": "Debts"}
    for asset in db.rows(conn, "assets", profile_id):
        value = asset["value"] or 0
        if asset["kind"] == "debt":
            value = -abs(value)
        group = labels.get(asset["kind"], "Other")
        groups[group] += value
        items.append({"name": asset["name"] or group, "group": group, "value": round(value),
                      "file": files.get(asset["document_id"])})
    holdings = holdings_view(conn, profile_id)
    securities = sum(h["value_chf"] for h in holdings)
    if securities:
        groups["Securities"] += securities
        items.append({"name": f"{len(holdings)} positions, see Portfolio", "group": "Securities",
                      "value": round(securities), "file": None})
    total = sum(groups.values())
    return {"total": round(total), "liquid": round(groups.get("Cash & accounts", 0) + groups.get("Securities", 0)),
            "groups": {k: round(v) for k, v in groups.items() if v},
            "items": sorted(items, key=lambda i: -abs(i["value"]))}


def _recorded_salary(conn, profile_id: int) -> float:
    """Yearly salary and bonus of the latest year on record."""
    rows = [r for r in db.rows(conn, "income", profile_id) if r["kind"] in ("salary", "bonus", None, "")]
    latest = max((r["year"] or 0 for r in rows), default=0)
    return sum(r["net"] or r["gross"] or 0 for r in rows if (r["year"] or 0) == latest)


def cashflow(conn, profile_id: int, months: int = 12) -> dict:
    monthly: dict[str, dict] = {}
    by_category: dict[str, float] = defaultdict(float)
    transactions = db.rows(conn, "transactions", profile_id, "date")
    keys = sorted({t["date"][:7] for t in transactions if t["date"]})[-months:]
    for t in transactions:
        key = (t["date"] or "")[:7]
        if key not in keys or t["category"] == "Transfer":
            continue
        bucket = monthly.setdefault(key, {"month": key, "income": 0.0, "expenses": 0.0, "saved": 0.0})
        amount = t["amount"] or 0
        if t["category"] in ("Pillar 3a", "Investments"):
            bucket["saved"] -= amount
            continue
        bucket["income" if amount > 0 else "expenses"] += abs(amount)
        if amount < 0:
            by_category[t["category"] or "Other"] += -amount
    series = [{k: (round(v) if k != "month" else v) for k, v in monthly[m].items()} for m in sorted(monthly)]
    income = sum(m["income"] for m in series)
    expenses = sum(m["expenses"] for m in series)
    count = len(series) or 1
    monthly_income, spending = income / count, expenses / count
    # Salary paid into another account is missing here; the salary certificate then says what it is.
    salary = _recorded_salary(conn, profile_id) / 12
    from_salary = bool(series) and monthly_income < 0.8 * salary
    if from_salary:
        monthly_income = salary
    # Spending more than twice the income points to missing income or large one-off payments.
    incomplete = bool(series) and spending > 2 * monthly_income
    return {
        "months": series,
        "categories": {k: round(v) for k, v in sorted(by_category.items(), key=lambda x: -x[1])},
        "average_income": round(monthly_income), "average_expenses": round(spending),
        "savings_rate": round((monthly_income - spending) / monthly_income, 3)
        if series and monthly_income and not incomplete else None,
        "income_incomplete": incomplete, "income_from_salary": from_salary,
    }


def tax_view(conn, profile_id: int, year: int | None = None, joint: bool = False) -> dict:
    year = year or builder.default_year(conn, profile_id)
    ids = [profile_id]
    partner = household_partner(conn, profile_id)
    married = db.facts(conn, profile_id).get("civil_status") == "married"
    if partner and (joint or married):
        ids.append(partner)
    household, meta = builder.build(conn, ids, year)
    facts = db.facts(conn, profile_id)
    assets = db.rows(conn, "assets", profile_id)
    result = engine.compute(household)
    has_data = any(p.net_salary or p.self_employed for p in household.persons)
    return {
        "year": year, "meta": meta, "result": result, "has_income": has_data,
        "suggestions": optimizer.suggestions(household, facts, assets) if has_data else [],
        "comparison": optimizer.civil_status_comparison(household) if has_data else None,
        "joint": len(ids) == 2,
        "partner_linked": partner is not None,
    }


def pension_view(conn, profile_id: int) -> dict:
    facts = db.facts(conn, profile_id)
    year = builder.default_year(conn, profile_id)
    person, extras = builder.person_and_extras(conn, profile_id, year)
    gross = extras["gross_salary"] + person.self_employed
    projection = pension.projection(facts, gross, db.rows(conn, "assets", profile_id), person.pillar3a, year)
    projection["has_income"] = gross > 0
    return projection


def insurance_view(conn, profile_id: int) -> dict:
    facts = db.facts(conn, profile_id)
    insurances = db.rows(conn, "insurances", profile_id)
    year = date.today().year
    children = builder.children_for(facts, year)
    basic = next((i for i in insurances if i["kind"] == "health_basic" and (i["insured"] or "") in ("", "self")), None)
    month = float(facts.get("health_premium_month") or 0) or ((basic or {}).get("premium_year") or 0) / 12
    franchise = int(float(facts.get("health_franchise") or (basic or {}).get("franchise") or 300))
    table = None
    if month:
        table = health.franchise_table(month, franchise, float(facts.get("expected_health_costs") or 500),
                                       premiums_month=facts.get("franchise_premiums"))
    return {"checklist": insurance.checklist(facts, insurances, db.rows(conn, "assets", profile_id), children),
            "franchise": table, "policies": insurances,
            "yearly_premiums": round(sum(i["premium_year"] or 0 for i in insurances))}


def action_items(conn, profile_id: int) -> list[dict]:
    out = []
    facts = db.facts(conn, profile_id)
    if not facts.get("birth_year") or not facts.get("civil_status"):
        out.append({"tone": "warning", "title": "Complete your personal details", "page": "settings",
                    "detail": "Birth year and civil status change the tax and pension results."})
    review = conn.execute("SELECT count(*) n FROM documents WHERE profile_id = ? AND status = 'review'",
                          (profile_id,)).fetchone()["n"]
    if review:
        out.append({"tone": "warning", "title": f"{review} document(s) need a quick check", "page": "documents",
                    "detail": "Extracted values are waiting for your confirmation."})
    taxes = tax_view(conn, profile_id)
    for s in [s for s in taxes["suggestions"] if s["saving"] > 0 and s["category"] != "info"][:3]:
        out.append({"tone": "good", "title": f"{s['title']}: about CHF {s['saving']:,.0f}", "page": "taxes",
                    "detail": s["detail"]})
    flows = cashflow(conn, profile_id)
    worth = net_worth(conn, profile_id)
    if flows["average_expenses"] and worth["liquid"] < 3 * flows["average_expenses"]:
        out.append({"tone": "critical", "title": "Emergency reserve is below three months", "page": "cashflow",
                    "detail": f"Liquid assets CHF {worth['liquid']:,.0f} vs. monthly expenses "
                              f"CHF {flows['average_expenses']:,.0f}."})
    view = insurance_view(conn, profile_id)
    missing = [c["title"] for c in view["checklist"] if not c["covered"] and c["priority"] in ("mandatory", "essential")]
    if missing:
        out.append({"tone": "warning", "title": "Possible insurance gaps", "page": "insurance",
                    "detail": "No policy recorded for: " + ", ".join(missing[:4]) + "."})
    if view["franchise"] and view["franchise"]["saving_vs_current"] > 50:
        out.append({"tone": "good", "page": "insurance",
                    "title": f"Franchise CHF {view['franchise']['best']}: about CHF "
                             f"{view['franchise']['saving_vs_current']:,.0f} a year cheaper",
                    "detail": "Based on your expected medical costs."})
    return out
