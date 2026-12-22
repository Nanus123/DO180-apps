"""Retirement projection across the three pillars, and planning for children."""
from datetime import date

from ..tax import params


def ahv_monthly(average_income: float, year: int, contribution_years: int = 44) -> float:
    """Old-age pension on the full scale (AHVG Art. 34), reduced pro rata for missing years."""
    p = params.get(year)["ahv"]
    low, high = p["min_month"], p["max_month"]
    if average_income <= 36 * low:
        value = 0.74 * low + 13 / 600 * average_income
    else:
        value = 1.04 * low + 8 / 600 * average_income
    return max(low, min(high, value)) * min(1.0, contribution_years / 44)


# name -> (label, lowest, highest, value above which it must have been typed as a percentage)
ASSUMPTIONS = {
    "pk_interest": ("PK interest", 0.0, 0.10, 0.2),
    "conversion_rate": ("PK conversion rate", 0.03, 0.08, 0.2),
    "return_3a": ("3a return", -0.02, 0.10, 0.2),
    "replacement_target": ("Retirement income target", 0.2, 1.5, 2),
    "retirement_age": ("Planned retirement age", 50, 75, None),
}


def assumption(name: str, value) -> float:
    """Accept 1.75 as well as 0.0175; reject what cannot be meant either way."""
    label, low, high, percent_above = ASSUMPTIONS[name]
    value = float(value)
    if percent_above is not None and value > percent_above:
        value /= 100
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low:g} and {high:g}.")
    return value


def _setting(facts: dict, name: str, default: float) -> float:
    """A value saved by an earlier version may be nonsense: use the default then."""
    try:
        return assumption(name, facts.get(name) or default)
    except (ValueError, TypeError):
        return default


def projection(facts: dict, gross_salary: float, assets: list[dict], pillar3a_year: float, year: int) -> dict:
    p = params.get(year)
    born = int(facts.get("birth_year") or 0)
    age = year - (born if 1900 < born <= year else year - 35)
    retire = int(_setting(facts, "retirement_age", 65))
    years = max(0, retire - age)
    pk = sum(a["value"] or 0 for a in assets if a["kind"] == "pk")
    vested = sum(a["value"] or 0 for a in assets if a["kind"] == "vested")
    pillar3a = sum(a["value"] or 0 for a in assets if a["kind"] == "3a")
    contribution = max([a.get("annual_contribution") or 0 for a in assets if a["kind"] == "pk"], default=0)
    estimated = False
    if not contribution and facts.get("has_pension_fund", True) and gross_salary >= p["bvg"]["entry"]:
        insured = max(3780, min(gross_salary, p["bvg"]["max_salary"]) - p["bvg"]["coordination"])
        rate = 0.07 if age < 35 else 0.10 if age < 45 else 0.15 if age < 55 else 0.18
        contribution, estimated = insured * rate, True

    def grow(start, yearly, r):
        for _ in range(years):
            start = start * (1 + r) + yearly
        return start

    pk_rate = _setting(facts, "pk_interest", 0.0175)
    return_3a = _setting(facts, "return_3a", 0.035)
    conversion = _setting(facts, "conversion_rate", 0.054)
    pk_end = grow(pk + vested, contribution, pk_rate)
    p3a_end = grow(pillar3a, pillar3a_year, return_3a)
    ahv = ahv_monthly(gross_salary, year, int(facts.get("ahv_years") or 44))
    pillars = {
        "AHV (1st pillar)": ahv * 13,                     # 13 monthly payments from December 2026
        "Pension fund (2nd pillar)": pk_end * conversion,
        "Pillar 3a, drawn over 22 years": p3a_end / 22,
    }
    target = gross_salary * _setting(facts, "replacement_target", 0.7)
    total = sum(pillars.values())
    return {
        "age": age, "retirement_age": retire, "years_to_go": years,
        "pillars": {k: round(v) for k, v in pillars.items()},
        "total_year": round(total), "target_year": round(target), "gap_year": round(max(0, target - total)),
        "capital_at_retirement": {"pension_fund": round(pk_end), "pillar3a": round(p3a_end)},
        "extra_saving_needed_year": _saving_needed(max(0, target - total) * 22, years, return_3a),
        "assumptions": {"pension_fund_interest": pk_rate, "conversion_rate": conversion, "return_3a": return_3a,
                        "contribution_estimated": estimated,
                        "note": "AHV assumes your current salary as lifetime average. Married couples' combined "
                                "AHV is capped at 150% of the maximum. Amounts are in today's francs."},
    }


def _saving_needed(capital: float, years: int, rate: float) -> int:
    if capital <= 0 or years <= 0:
        return 0
    factor = years if rate == 0 else ((1 + rate) ** years - 1) / rate
    return round(capital / factor)


def children_plan(children: list[dict], year: int, goal: float = 30000, rate: float = 0.03) -> dict:
    allowance = params.get(year)["family_allowance"]
    plans = []
    for child in children:
        age = child["age"]
        per_month = allowance["child_u12"] if age < 12 else allowance["child_o12"] if age < 16 else allowance["education"]
        years = max(0, 18 - age)
        monthly = _saving_needed(goal, years, rate) / 12
        plans.append({"name": child.get("name") or "Child", "age": age, "allowance_month": per_month,
                      "years_to_18": years, "monthly_saving_for_goal": round(monthly), "goal": goal,
                      "if_allowance_invested": round(per_month * 12 * (((1 + rate) ** years - 1) / rate)) if years else 0})
    return {"children": plans, "tips": [
        "Family allowances (Kinder-/Ausbildungszulagen) are claimed through the employer.",
        "Register a baby with a health insurer before birth to get supplementary cover without a health check.",
        "For horizons of 10+ years a low-cost equity index fund usually beats a youth savings account.",
        "Apply for Zurich premium reductions (Prämienverbilligung) through the SVA if your income qualifies.",
        "Unmarried parents: sign a parental agreement, joint custody declaration and wills.",
        "Gifts and inheritances to your own children are tax-free in Canton Zurich.",
    ]}


def deadlines(today: date | None = None) -> list[dict]:
    today = today or date.today()
    items = [(3, 31, "Tax return due (extension can be requested online)"),
             (3, 31, "Apply for health premium reduction (SVA Zürich)"),
             (10, 31, "Compare health premiums; new premiums are published in late September"),
             (11, 30, "Last day to change health insurer or franchise model"),
             (12, 15, "Pay pillar 3a early enough for it to be booked this year"),
             (12, 31, "Pension buy-ins and donations must be paid to count this year")]
    out = []
    for month, day, title in items:
        when = date(today.year, month, day)
        if when < today:
            when = date(today.year + 1, month, day)
        out.append({"date": when.isoformat(), "title": title, "days": (when - today).days})
    return sorted(out, key=lambda x: x["days"])
