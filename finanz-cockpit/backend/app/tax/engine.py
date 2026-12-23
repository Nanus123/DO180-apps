"""Deterministic income and wealth tax calculation (federal + canton ZH + Thalwil)."""
from dataclasses import dataclass, field, replace

from . import params


@dataclass
class Person:
    """One taxpayer's employment figures for a year."""
    name: str = ""
    net_salary: float = 0          # Lohnausweis Ziffer 11 (after AHV/ALV/NBU and ordinary BVG)
    self_employed: float = 0
    side_income: float = 0
    has_pension_fund: bool = True
    pillar3a: float = 0
    bvg_buyin: float = 0
    commute_cost: float = 0
    meals: str = "full"            # full | subsidised | none
    education: float = 0
    religion: str = "none"


@dataclass
class Household:
    year: int = 2026
    married: bool = False
    persons: list[Person] = field(default_factory=lambda: [Person()])
    # each child: {"share": 1.0 or 0.5, "childcare": CHF, "age": years}
    children: list[dict] = field(default_factory=list)
    family_tariff: bool | None = None   # None = derive; cohabiting parents may set False
    investment_income: float = 0
    other_income: float = 0
    rental_value: float = 0             # Eigenmietwert (abolished from 2029)
    property_maintenance: float = 0
    debt_interest: float = 0
    donations: float = 0
    medical_costs: float = 0
    other_deductions: float = 0
    wealth: float = 0                   # net taxable wealth, excluding pillar 2 and 3a
    wealth_abroad: float = 0            # foreign property: not taxed here, but it raises the rate


def _floor(value: float, step: int) -> float:
    return max(0, int(value // step) * step)


def marginal_table(amount: float, table) -> float:
    tax, lower = 0.0, 0.0
    for width, rate in table:
        upper = amount if width is None else min(amount, lower + width)
        if upper <= lower:
            break
        tax += (upper - lower) * rate
        lower = upper
    return tax


def federal_table(amount: float, table) -> float:
    amount = _floor(amount, 100)
    for i in range(len(table) - 1, -1, -1):
        threshold, base, per_100 = table[i]
        if amount >= threshold:
            # From the top threshold on the law applies a flat 11.5% to everything.
            return base + (amount - threshold) / 100 * per_100
    return 0.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _work_deductions(person: Person, p: dict, level: str, p3a_cap: float) -> dict:
    w = p["work"]
    out = {}
    salary = max(0.0, person.net_salary)
    if salary > 0:
        out["Commuting"] = min(person.commute_cost, p[level]["commute_max"])
        out["Meals away from home"] = {"full": w["meals_full"], "subsidised": w["meals_reduced"]}.get(person.meals, 0)
        out["Other work expenses (3%)"] = min(salary, _clamp(salary * w["other_rate"], w["other_min"], w["other_max"]))
    if person.side_income > 0:
        out["Side-income expenses"] = min(person.side_income,
                                          _clamp(person.side_income * w["side_rate"], w["side_min"], w["side_max"]))
    out["Pillar 3a"] = min(person.pillar3a, p3a_cap)
    out["Pension fund buy-in"] = person.bvg_buyin
    out["Further education"] = min(person.education, p[level]["education_max"])
    return out


def p3a_cap(person: Person, p: dict) -> float:
    earned = person.net_salary + person.self_employed
    if earned <= 0:
        return 0
    if person.has_pension_fund:
        return p["p3a_max"]
    return min(p["p3a_max_no_pk"], 0.2 * earned)


def _taxable(h: Household, p: dict, level: str) -> dict:
    """Return income, itemised deductions and taxable income for 'federal' or 'zh'."""
    cfg = p[level]
    income = sum(x.net_salary + x.self_employed + x.side_income for x in h.persons)
    income += h.investment_income + h.other_income + h.rental_value

    ded: dict[str, float] = {}

    def add(label, amount):
        if amount > 0:
            ded[label] = ded.get(label, 0) + amount

    for person in h.persons:
        for label, amount in _work_deductions(person, p, level, p3a_cap(person, p)).items():
            add(label, amount)

    n_children = sum(c.get("share", 1.0) for c in h.children)
    insurance = cfg["insurance_married"] if h.married else cfg["insurance_single"]
    if not any(x.has_pension_fund for x in h.persons) and not any(x.pillar3a for x in h.persons):
        insurance *= 1.5
    # Health premiums nearly always exceed the ceiling, so the ceiling is deducted.
    add("Insurance premiums and savings interest", insurance + n_children * cfg["insurance_child"])

    for child in h.children:
        add("Third-party childcare",
            min(child.get("childcare", 0), cfg["childcare_max"]) if child.get("age", 0) < 14 else 0)

    add("Debt interest", min(h.debt_interest, h.investment_income + h.rental_value + 50000))
    if h.rental_value:
        add("Property maintenance", max(h.property_maintenance, 0.2 * h.rental_value))

    if h.married and len(h.persons) == 2:
        # Only earned income counts for the two-earner deduction.
        nets = []
        for person in h.persons:
            work = _work_deductions(person, p, level, p3a_cap(person, p))
            nets.append(person.net_salary + person.self_employed + person.side_income - sum(work.values()))
        low = max(0.0, min(nets))
        if low > 0:
            if level == "federal":
                add("Two-earner deduction", min(low, _clamp(low * cfg["dual_rate"], cfg["dual_min"], cfg["dual_max"])))
            else:
                add("Two-earner deduction", min(low, cfg["dual_flat"]))

    add("Other deductions", h.other_deductions)

    net_before = income - sum(ded.values())
    if h.donations >= 100:
        add("Charitable donations", min(h.donations, max(0, 0.2 * net_before)))
    add("Medical costs above 5%", max(0, h.medical_costs - 0.05 * max(0, net_before)))

    net_income = income - sum(ded.values())

    social: dict[str, float] = {}
    if n_children:
        social["Child deduction"] = n_children * cfg["child"]
    if level == "federal" and h.married:
        social["Married couple deduction"] = cfg["married"]

    taxable = _floor(net_income - sum(social.values()), 100)
    return {"income": income, "deductions": {**ded, **social}, "net_income": net_income, "taxable": taxable}


def uses_family_tariff(h: Household) -> bool:
    if h.family_tariff is not None:
        return h.family_tariff or h.married
    return h.married or bool(h.children)


def _church_rate(h: Household, p: dict) -> float:
    rates = [p["church"].get(x.religion, 0.0) for x in h.persons] or [0.0]
    return sum(rates) / len(rates)


def compute(h: Household, marginal: bool = True) -> dict:
    p = params.get(h.year)
    family = uses_family_tariff(h)
    fed = _taxable(h, p, "federal")
    zh = _taxable(h, p, "zh")

    fed_tax = federal_table(fed["taxable"], p["federal"]["tariff_married" if family else "tariff_single"])
    if family:
        fed_tax -= p["federal"]["per_child_tax_credit"] * sum(c.get("share", 1.0) for c in h.children)
    fed_tax = max(0.0, fed_tax)
    if fed_tax < 25:
        fed_tax = 0.0

    simple_income = marginal_table(zh["taxable"], params.ZH_INCOME_MARRIED if family else params.ZH_INCOME_SINGLE)
    wealth = _floor(h.wealth, 1000)
    worldwide = _floor(h.wealth + h.wealth_abroad, 1000) if h.wealth_abroad else wealth
    simple_wealth = marginal_table(worldwide, params.ZH_WEALTH_MARRIED if family else params.ZH_WEALTH_SINGLE)
    simple_wealth *= min(1, wealth / worldwide) if worldwide else 0
    simple = simple_income + simple_wealth

    breakdown = {
        "Direct federal tax": fed_tax,
        "Canton of Zurich": simple * p["state_multiplier"],
        "Municipality Thalwil": simple * p["municipal_multiplier"],
        "Church tax": simple * _church_rate(h, p),
        "Personal tax": p["personal_tax"] * len(h.persons),
    }
    total = sum(breakdown.values())
    result = {
        "year": h.year,
        "status": p["status"],
        "tariff": "married/family" if family else "basic",
        "federal": fed,
        "cantonal": zh,
        "wealth": wealth,
        "wealth_tax": simple_wealth * (p["state_multiplier"] + p["municipal_multiplier"] + _church_rate(h, p)),
        "breakdown": {k: round(v, 2) for k, v in breakdown.items()},
        "total": round(total, 2),
        "effective_rate": round(total / fed["income"], 4) if fed["income"] else 0,
    }
    if marginal:
        bumped = replace(h, other_income=h.other_income + 1000)
        result["marginal_rate"] = round(max(0, compute(bumped, marginal=False)["total"] - total) / 1000, 4)
    return result


def capital_withdrawal_tax(amount: float, year: int = 2026, married: bool = False,
                           religion: str = "none") -> float:
    """Tax on a lump-sum pillar 2 / 3a payout (DBG Art. 38, StG ZH §37)."""
    if amount <= 0:
        return 0.0
    p = params.get(year)
    federal = federal_table(amount, p["federal"]["tariff_married" if married else "tariff_single"]) / 5
    annual = amount / 20
    table = params.ZH_INCOME_MARRIED if married else params.ZH_INCOME_SINGLE
    rate = max(0.02, marginal_table(annual, table) / annual)
    simple = amount * rate
    multiplier = p["state_multiplier"] + p["municipal_multiplier"] + p["church"].get(religion, 0.0)
    return round(federal + simple * multiplier, 2)


def estimate_net_salary(gross: float, age: int, year: int = 2026) -> dict:
    """Rough net salary when only the gross figure is known."""
    p = params.get(year)
    s, b = p["social"], p["bvg"]
    ahv = gross * s["ahv"]
    alv = min(gross, s["alv_cap"]) * s["alv"]
    nbu = min(gross, s["alv_cap"]) * s["nbu"]
    bvg = 0.0
    if gross >= b["entry"] and age >= 25:
        insured = max(3780, min(gross, b["max_salary"]) - b["coordination"])
        total_rate = 0.07 if age < 35 else 0.10 if age < 45 else 0.15 if age < 55 else 0.18
        bvg = insured * total_rate / 2
    return {"net": round(gross - ahv - alv - nbu - bvg), "bvg_contrib": round(bvg), "estimated": True}
