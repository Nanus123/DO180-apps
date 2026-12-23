"""Tax levers. Every saving is obtained by re-running the engine with the change applied."""
from copy import deepcopy
from datetime import date

from . import params
from .engine import Household, capital_withdrawal_tax, compute, p3a_cap


def _saving(base_total: float, household: Household) -> int:
    return round(base_total - compute(household, marginal=False)["total"])


def _with_person(h: Household, index: int, **changes) -> Household:
    copy = deepcopy(h)
    for key, value in changes.items():
        setattr(copy.persons[index], key, value)
    return copy


def _item(key, title, saving, detail, action, category="deduction", cash_needed=0, deadline=None):
    return {"key": key, "title": title, "saving": saving, "detail": detail, "action": action,
            "category": category, "cash_needed": round(cash_needed), "deadline": deadline}


def suggestions(h: Household, facts: dict, assets: list[dict]) -> list[dict]:
    p = params.get(h.year)
    base = compute(h)
    total = base["total"]
    out = []
    year_end = f"{h.year}-12-31"
    past = h.year < date.today().year

    for i, person in enumerate(h.persons):
        who = f" ({person.name})" if len(h.persons) > 1 else ""
        cap = p3a_cap(person, p)
        room = cap - person.pillar3a
        if room > 100:
            saving = _saving(total, _with_person(h, i, pillar3a=cap))
            out.append(_item(
                "p3a", f"Fill your pillar 3a{who}", saving,
                f"CHF {room:,.0f} of the {h.year} maximum (CHF {cap:,.0f}) is still unused.",
                "Pay it in so it is credited before 31 December. Hold it in a low-cost 3a securities "
                "solution if you have 10+ years; avoid 3a life-insurance contracts.",
                "pension", room, year_end))
        elif cap and h.year >= 2026:
            gap = float(facts.get("p3a_gap") or 0)
            if gap > 0:
                extra = min(gap, p["p3a_max"])
                # The engine caps ordinary 3a at the yearly maximum, so the back-payment
                # (also fully deductible) is modelled as an uncapped buy-in.
                saving = _saving(total, _with_person(h, i, bvg_buyin=person.bvg_buyin + extra))
                out.append(_item(
                    "p3a_backpay", f"Retroactive 3a purchase{who}", saving,
                    f"Gaps arising from 2025 onwards can be bought back for up to 10 years (CHF {gap:,.0f} recorded).",
                    "Possible once this year's ordinary contribution is paid in full, and only with AHV income "
                    "in both years.", "pension", extra, year_end))

    potential = max([a.get("buyin_potential") or 0 for a in assets if a["kind"] == "pk"], default=0)
    if potential > 0 and h.persons[0].has_pension_fund:
        amounts = sorted({min(potential, x) for x in (10000, 20000, 50000)})
        savings = {a: _saving(total, _with_person(h, 0, bvg_buyin=h.persons[0].bvg_buyin + a)) for a in amounts}
        headline = amounts[min(1, len(amounts) - 1)]
        steps = "; ".join(f"CHF {a:,.0f} saves about CHF {savings[a]:,.0f}" for a in amounts)
        out.append(_item(
            "bvg", f"Pension-fund buy-in of CHF {headline:,.0f}", savings[headline],
            f"Your statement shows CHF {potential:,.0f} buy-in potential. Paid in one year: {steps}. "
            "Splitting over several years usually saves more because each slice comes off at your top rate.",
            "No lump-sum withdrawal from the pension fund for 3 years after a buy-in. Check the fund's "
            "coverage ratio and the death-benefit rules first.", "pension", headline, year_end))

    if not h.persons[0].commute_cost and h.persons[0].net_salary:
        trial = _with_person(h, 0, commute_cost=1000)
        out.append(_item(
            "commute", "Enter your commuting costs", _saving(total, trial),
            "No commuting cost is recorded. A ZVV pass or other public transport is deductible "
            "(the saving shown assumes CHF 1,000 a year).",
            "Add your real yearly cost under Data → Deductions."))

    young = [c for c in h.children if c["age"] < 14]
    if young and not any(c.get("childcare") for c in young):
        trial = deepcopy(h)
        for child in trial.children:
            if child["age"] < 14:
                child["childcare"] = 10000
        out.append(_item(
            "childcare", "Claim third-party childcare", _saving(total, trial),
            "Kita, Tagesfamilie and Hort costs tied to work or training are deductible "
            "(saving shown assumes CHF 10,000 per child).", "Keep the annual statements and enter the amounts."))

    if h.persons[0].net_salary and not h.persons[0].education:
        out.append(_item(
            "education", "Deduct job-related further education",
            _saving(total, _with_person(h, 0, education=3000)),
            "Courses, certificates and retraining you pay yourself are deductible "
            "(saving shown assumes CHF 3,000).", "Keep receipts; employer-paid parts do not count.",
            cash_needed=0))

    if h.medical_costs:
        threshold = 0.05 * base["cantonal"]["net_income"]
        if h.medical_costs < threshold:
            out.append(_item(
                "medical", "Bundle dental and medical costs in one year", 0,
                f"Only costs above 5% of net income (about CHF {threshold:,.0f}) are deductible. "
                f"You have CHF {h.medical_costs:,.0f} recorded.",
                "If a large dental treatment is coming, try to have it billed and paid within one calendar year."))

    for person in h.persons:
        if person.religion != "none":
            trial = deepcopy(h)
            for x in trial.persons:
                x.religion = "none"
            out.append(_item(
                "church", "Church tax you currently pay", _saving(total, trial),
                "Shown for completeness. Membership is a personal decision, not a financial recommendation.",
                "Leaving requires a written declaration to the church.", "info"))
            break

    if h.rental_value and h.year < 2029:
        out.append(_item(
            "renovate", "Schedule property maintenance before 2029", 0,
            "The imputed rental value is abolished from 1 January 2029, and maintenance deductions for "
            "owner-occupied homes go with it.",
            "Pull planned value-preserving work into 2027 and 2028 and compare actual costs with the lump sum.",
            "property"))

    if h.investment_income:
        out.append(_item(
            "withholding", "Reclaim withholding tax on dividends and interest", 0,
            "Swiss withholding tax (35%) is refunded only for income declared in the securities schedule. "
            "For foreign dividends file DA-1 to credit the foreign tax.",
            "List every account and position in the Wertschriftenverzeichnis.", "investment"))

    pension_capital = sum(a["value"] or 0 for a in assets if a["kind"] in ("3a", "vested"))
    if pension_capital > 50000:
        religion = h.persons[0].religion
        once = capital_withdrawal_tax(pension_capital, h.year, h.married, religion)
        split = 3 * capital_withdrawal_tax(pension_capital / 3, h.year, h.married, religion)
        out.append(_item(
            "stagger", "Stagger your 3a / vested-benefit withdrawals", round(once - split),
            f"Withdrawing CHF {pension_capital:,.0f} in one year costs about CHF {once:,.0f} tax; "
            f"spread over three years about CHF {split:,.0f}. This saving applies at retirement, not this year.",
            "Keep several 3a accounts (up to five) so they can be closed in different years.", "retirement"))

    if past:
        for item in out:
            if item["cash_needed"]:
                item["detail"] += f" The {h.year} deadline has passed; this applies to the current year."
    return sorted(out, key=lambda x: (x["category"] == "info", -x["saving"]))


def civil_status_comparison(h: Household) -> dict | None:
    """Married joint filing vs. two unmarried partners, using the same figures."""
    if len(h.persons) != 2:
        return None
    married = deepcopy(h)
    married.married = True
    married.family_tariff = None
    married_total = compute(married, marginal=False)["total"]

    earn = [x.net_salary + x.self_employed + x.side_income for x in h.persons]
    main = 0 if earn[0] >= earn[1] else 1
    singles = 0.0
    for i, person in enumerate(h.persons):
        solo = deepcopy(h)
        solo.married = False
        solo.persons = [deepcopy(person)]
        solo.children = [{**c, "share": c.get("share", 1.0) / 2, "childcare": c.get("childcare", 0) / 2}
                         for c in h.children]
        solo.family_tariff = bool(h.children) and i == main
        for key in ("investment_income", "other_income", "rental_value", "property_maintenance",
                    "debt_interest", "donations", "medical_costs", "other_deductions", "wealth", "wealth_abroad"):
            setattr(solo, key, getattr(h, key) / 2)
        singles += compute(solo, marginal=False)["total"]
    return {"married": round(married_total), "unmarried": round(singles),
            "difference": round(married_total - singles),
            "note": "Investment income, wealth and shared deductions are split 50/50 for the unmarried case. "
                    "From 2032 at the latest, individual taxation replaces joint filing."}
