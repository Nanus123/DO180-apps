import pytest

from app.tax import engine, optimizer, params
from app.tax.engine import Household, Person


@pytest.mark.parametrize("table", [params.DBG_SINGLE, params.DBG_MARRIED,
                                   params.DBG_SINGLE_2027, params.DBG_MARRIED_2027])
def test_federal_table_matches_the_cumulative_amounts_printed_in_the_law(table):
    for (threshold, base, per_100), (next_threshold, next_base, _) in zip(table, table[1:]):
        expected = base + (next_threshold - threshold) / 100 * per_100
        # The law rounds a few base amounts by some Rappen; the final flat 11.5% step by up to CHF 12.
        assert expected == pytest.approx(next_base, abs=12 if next_threshold > 700000 else 0.1)


def test_zurich_tariffs():
    assert engine.marginal_table(100000, params.ZH_INCOME_SINGLE) == pytest.approx(6170)
    assert engine.marginal_table(20500, params.ZH_INCOME_MARRIED) == pytest.approx(128)
    assert engine.marginal_table(322000, params.ZH_WEALTH_SINGLE) == pytest.approx(120.5)


def test_federal_values():
    assert engine.federal_table(100000, params.DBG_SINGLE) == pytest.approx(2684.35)
    assert engine.federal_table(100000, params.DBG_MARRIED) == pytest.approx(1561 + 51 * 5)
    assert engine.federal_table(15199, params.DBG_SINGLE) == 0
    assert engine.federal_table(1_000_000, params.DBG_SINGLE) == pytest.approx(115000)


def test_federal_2027_matches_the_estv_circular():
    federal = params.get(2027)["federal"]
    assert engine.federal_table(15299, federal["tariff_single"]) == 0
    assert engine.federal_table(58300, federal["tariff_single"]) == pytest.approx(615.35)
    assert engine.federal_table(95400, federal["tariff_married"]) == pytest.approx(1569)
    assert (federal["per_child_tax_credit"], federal["childcare_max"], federal["education_max"]) == (264, 25900, 13100)


def single(**kw):
    person = Person(net_salary=100000, **kw)
    return Household(year=2026, persons=[person])


def test_single_employee_end_to_end():
    result = engine.compute(single())
    # 100000 - meals 3200 - other 3000 - insurance 2900 (ZH) / 1800 (federal)
    assert result["cantonal"]["taxable"] == 90900
    assert result["federal"]["taxable"] == 92000
    simple = engine.marginal_table(90900, params.ZH_INCOME_SINGLE)
    assert result["breakdown"]["Canton of Zurich"] == pytest.approx(simple * 0.95, abs=0.01)
    assert result["breakdown"]["Municipality Thalwil"] == pytest.approx(simple * 0.78, abs=0.01)
    assert result["breakdown"]["Church tax"] == 0
    assert result["breakdown"]["Personal tax"] == 24
    assert 0.15 < result["marginal_rate"] < 0.35


def test_pillar3a_is_capped_and_saves_tax():
    base = engine.compute(single())["total"]
    full = engine.compute(single(pillar3a=7258))["total"]
    over = engine.compute(single(pillar3a=20000))["total"]
    assert base - full > 1000
    assert over == full


def test_church_tax_and_children():
    with_church = engine.compute(single(religion="reformed"))
    assert with_church["breakdown"]["Church tax"] > 0
    family = Household(year=2026, married=True, persons=[Person(net_salary=100000), Person(net_salary=50000)],
                       children=[{"share": 1, "childcare": 40000, "age": 3}])
    result = engine.compute(family)
    assert result["cantonal"]["deductions"]["Child deduction"] == 9400
    assert result["federal"]["deductions"]["Child deduction"] == 6800
    assert result["cantonal"]["deductions"]["Third-party childcare"] == 25300
    assert result["federal"]["deductions"]["Third-party childcare"] == 25800
    assert result["cantonal"]["deductions"]["Two-earner deduction"] == 6200
    assert result["federal"]["deductions"]["Two-earner deduction"] == 14100


def test_capital_withdrawal_minimum_rate_and_staggering():
    one = engine.capital_withdrawal_tax(100000, 2026)
    assert one > 0
    assert 3 * engine.capital_withdrawal_tax(100000, 2026) < engine.capital_withdrawal_tax(300000, 2026)


def test_suggestions_and_comparison():
    household = Household(year=2026, persons=[Person(net_salary=110000, pillar3a=1000)])
    items = optimizer.suggestions(household, {}, [{"kind": "pk", "buyin_potential": 60000, "value": 1}])
    keys = {i["key"] for i in items}
    assert {"p3a", "bvg"} <= keys
    assert next(i for i in items if i["key"] == "p3a")["saving"] > 500
    couple = Household(year=2026, married=True, persons=[Person(net_salary=120000), Person(net_salary=110000)])
    comparison = optimizer.civil_status_comparison(couple)
    assert comparison["married"] != comparison["unmarried"]
