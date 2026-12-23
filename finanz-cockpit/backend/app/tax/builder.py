"""Assemble a tax household from the records stored for one or two profiles."""
from datetime import date

from .. import db
from . import params
from .engine import Household, Person, estimate_net_salary

PENSION_KINDS = {"pk", "3a", "vested"}


def default_year(conn, profile_id: int) -> int:
    """The year to show: the current one, or the latest one that has income data."""
    years = {r["year"] for r in db.rows(conn, "income", profile_id) if r["year"]}
    this_year = date.today().year
    if this_year in years or not years:
        return this_year
    return max(years)


def _year_rows(conn, table, profile_id, year):
    return [r for r in db.rows(conn, table, profile_id) if r.get("year") == year]


def person_and_extras(conn, profile_id: int, year: int) -> tuple[Person, dict]:
    facts = db.facts(conn, profile_id)
    name = conn.execute("SELECT name FROM profiles WHERE id = ?", (profile_id,)).fetchone()["name"]
    age = year - int(facts.get("birth_year") or year - 35)
    person = Person(
        name=name,
        has_pension_fund=facts.get("has_pension_fund", True),
        religion=facts.get("religion", "none"),
        commute_cost=float(facts.get("commute_cost") or 0),
        meals=facts.get("meals", "full"),
    )
    extras = {"investment_income": 0, "other_income": 0, "rental_value": 0, "property_maintenance": 0,
              "debt_interest": 0, "donations": 0, "medical_costs": 0, "other_deductions": 0, "wealth": 0,
              "wealth_abroad": 0,
              "gross_salary": 0, "estimated_net": False, "carried_income": False, "childcare_records": 0}

    income = _year_rows(conn, "income", profile_id, year)
    # For the running year, last year's dividends and interest are the best estimate until recorded.
    if year >= date.today().year and not any(r["kind"] in ("dividend", "interest") for r in income):
        previous = [r for r in _year_rows(conn, "income", profile_id, year - 1)
                    if r["kind"] in ("dividend", "interest")]
        extras["carried_income"] = bool(previous)
        income += previous

    for row in income:
        kind, gross, net = row["kind"] or "salary", row["gross"] or 0, row["net"] or 0
        if kind == "salary":
            if not net and gross:
                net = estimate_net_salary(gross, age, year)["net"]
                extras["estimated_net"] = True
            person.net_salary += net
            extras["gross_salary"] += gross or net
        elif kind == "self_employment":
            person.self_employed += net or gross
        elif kind == "side":
            person.side_income += net or gross
        elif kind in ("dividend", "interest"):
            extras["investment_income"] += net or gross
        else:
            extras["other_income"] += net or gross

    for row in _year_rows(conn, "deductions", profile_id, year):
        kind, amount = row["kind"], row["amount"] or 0
        if kind == "pillar3a":
            person.pillar3a += amount
        elif kind == "bvg_buyin":
            person.bvg_buyin += amount
        elif kind == "education":
            person.education += amount
        elif kind == "commute":
            person.commute_cost = amount
        elif kind == "childcare":
            extras["childcare_records"] += amount
        elif kind in extras:
            extras[kind] += amount
        else:
            extras["other_deductions"] += amount

    debts = 0.0
    for row in db.rows(conn, "assets", profile_id):
        kind, value = row["kind"], row["value"] or 0
        if kind in PENSION_KINDS:
            continue
        if kind == "debt":
            debts += abs(value)
        elif kind == "property_abroad":
            extras["wealth_abroad"] += value
        else:
            extras["wealth"] += value
    for holding in db.rows(conn, "holdings", profile_id):
        quote = conn.execute("SELECT price, currency FROM quotes WHERE symbol = ?", (holding["symbol"],)).fetchone()
        extras["wealth"] += holding_value(conn, holding, quote)
    # Debts are split between Switzerland and abroad in proportion to the assets in each.
    gross = extras["wealth"] + extras["wealth_abroad"]
    abroad = debts * extras["wealth_abroad"] / gross if gross else 0
    extras["wealth"] -= debts - abroad
    extras["wealth_abroad"] -= abroad
    return person, extras


def usable_quote(conn, holding: dict, quote):
    """The market quote, unless it cannot be meant for this position: a face amount, or a price far
    from the value the bank reported (wrong listing, unit or currency)."""
    if not quote or holding.get("quotation") == "percent":
        return None
    bank = holding.get("statement_price")
    if bank and not 0.25 <= (quote["price"] or 0) * fx_to_chf(conn, quote["currency"] or "CHF") / bank <= 4:
        return None
    return quote


def holding_value(conn, holding: dict, quote) -> float:
    """CHF value: market price, else the official value from a tax statement, else purchase price."""
    quantity = holding["quantity"] or 0
    percent = holding.get("quotation") == "percent"     # quantity is a face amount, not a unit count
    quote = usable_quote(conn, holding, quote)
    if quote:
        return quantity * (quote["price"] or 0) * fx_to_chf(conn, quote["currency"] or "CHF")
    if holding.get("statement_price"):
        return quantity * holding["statement_price"]
    if percent:
        quantity /= 100
    return quantity * (holding["cost_price"] or 0) * fx_to_chf(conn, holding["currency"] or "CHF")


def fx_to_chf(conn, currency: str) -> float:
    """Latest cached FX rate; 1.0 if unknown (the UI flags unconverted currencies)."""
    currency = currency or "CHF"
    factor = 1.0
    if currency in ("GBp", "GBX"):          # London prices are quoted in pence
        currency, factor = "GBP", 0.01
    currency = currency.upper()
    if currency == "CHF":
        return factor
    row = conn.execute("SELECT price FROM quotes WHERE symbol = ?", (f"{currency}CHF=X",)).fetchone()
    return factor * (row["price"] if row else 1.0)


def children_for(facts: dict, year: int, childcare_total: float = 0) -> list[dict]:
    children = []
    for child in facts.get("children") or []:
        born = int(child.get("birth_year") or year)
        age = year - born
        if age < 0 or age > 25:
            continue
        if age >= 18 and not child.get("in_education"):
            continue
        children.append({"name": child.get("name", ""), "age": age, "share": float(child.get("share") or 1),
                         "childcare": float(child.get("childcare_cost") or 0)})
    if childcare_total:
        young = [c for c in children if c["age"] < 14]
        for child in young:
            child["childcare"] = childcare_total / len(young)
    return children


def build(conn, profile_ids: list[int], year: int) -> tuple[Household, dict]:
    """profile_ids: one profile, or both spouses for a jointly taxed married couple."""
    people, total = [], None
    for pid in profile_ids:
        person, extras = person_and_extras(conn, pid, year)
        people.append(person)
        if total is None:
            total = extras
        else:
            for key, value in extras.items():
                total[key] = total[key] or value if isinstance(value, bool) else total[key] + value
    facts = db.facts(conn, profile_ids[0])
    married = facts.get("civil_status") == "married"
    children = children_for(facts, year, total["childcare_records"])
    household = Household(
        year=year,
        married=married,
        persons=people,
        children=children,
        family_tariff=facts.get("family_tariff"),
        **{k: total[k] for k in ("investment_income", "other_income", "rental_value", "property_maintenance",
                                 "debt_interest", "donations", "medical_costs", "other_deductions", "wealth",
                                 "wealth_abroad")},
    )
    meta = {
        "estimated_net": total["estimated_net"],
        "carried_income": total["carried_income"],
        "params_year": params.get(year)["year"],
        "gross_salary": total["gross_salary"],
        "single_filer_married": married and len(profile_ids) == 1,
        "years_available": sorted({r["year"] for pid in profile_ids for r in db.rows(conn, "income", pid) if r["year"]}
                                  | set(params.PARAMS)),
    }
    return household, meta
