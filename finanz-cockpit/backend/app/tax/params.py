"""Tax parameters for Gemeinde Thalwil, Kanton Zürich.

Sources (checked December 2026):
  * Federal tariff and deductions: DBG (SR 642.11) Art. 33, 35, 36, 38, text in force 2026.
  * Canton: Steuergesetz ZH (LS 631.1) §31, §34, §35, §37, §47, version in force from 1.1.2026.
  * Multipliers: Staatssteuerfuss 95% (2026-2027), Thalwil 78%, reformed church 11%,
    catholic church 10%.
Items marked "verify" come from secondary sources; check them against the Wegleitung.
Update this file each January (or add a new year below).
"""
from copy import deepcopy

MUNICIPALITY = "Thalwil"

# Marginal-rate tables: list of (bracket width, rate). The last width is None.
ZH_INCOME_SINGLE = [(7000, 0), (5000, .02), (4800, .03), (8000, .04), (9700, .05), (11200, .06), (13100, .07),
                    (17600, .08), (34000, .09), (33700, .10), (53300, .11), (69300, .12), (None, .13)]
ZH_INCOME_MARRIED = [(14100, 0), (6400, .02), (8100, .03), (9800, .04), (11200, .05), (14500, .06), (32200, .07),
                     (32400, .08), (48500, .09), (57900, .10), (62900, .11), (72600, .12), (None, .13)]
ZH_WEALTH_SINGLE = [(81000, 0), (241000, .0005), (404000, .001), (645000, .0015), (968000, .002),
                    (965000, .0025), (None, .003)]
ZH_WEALTH_MARRIED = [(161000, 0), (242000, .0005), (402000, .001), (646000, .0015), (967000, .002),
                     (967000, .0025), (None, .003)]

# Federal: (income threshold, tax at threshold, CHF per 100 above it)
DBG_SINGLE = [(15200, 0, .77), (33200, 138.60, .88), (43500, 229.20, 2.64), (58000, 612.00, 2.97),
              (76200, 1152.50, 5.94), (82100, 1502.95, 6.60), (108900, 3271.75, 8.80), (141500, 6140.55, 11.00),
              (185100, 10936.55, 13.20), (794000, 91310.00, 11.50)]
DBG_MARRIED = [(29700, 0, 1), (53400, 237, 2), (61300, 395, 3), (79100, 929, 4), (94900, 1561, 5),
               (108700, 2251, 6), (120600, 2965, 7), (130500, 3658, 8), (138400, 4290, 9), (144300, 4821, 10),
               (148300, 5221, 11), (150400, 5452, 12), (152400, 5692, 13), (941400, 108261, 11.5)]

_2026 = {
    "year": 2026,
    "status": "Statutory values for tax period 2026",
    "state_multiplier": 0.95,
    "municipal_multiplier": 0.78,
    "church": {"none": 0.0, "reformed": 0.11, "catholic": 0.10},
    "personal_tax": 24,
    "p3a_max": 7258,
    "p3a_max_no_pk": 36288,
    "bvg": {"entry": 22680, "coordination": 26460, "max_salary": 90720, "min_interest": 0.0125},
    "ahv": {"min_month": 1260, "max_month": 2520},
    "social": {"ahv": 0.053, "alv": 0.011, "alv_cap": 148200, "nbu": 0.007},
    "federal": {
        "tariff_single": DBG_SINGLE, "tariff_married": DBG_MARRIED, "per_child_tax_credit": 263,
        "child": 6800, "married": 2800,
        "insurance_married": 3700, "insurance_single": 1800, "insurance_child": 700,
        "childcare_max": 25800, "education_max": 13000,
        "commute_max": 3300,  # verify
        "dual_rate": 0.5, "dual_min": 8600, "dual_max": 14100,
    },
    "zh": {
        "child": 9400,
        "insurance_married": 5800, "insurance_single": 2900, "insurance_child": 1300,
        "childcare_max": 25300, "education_max": 12600,
        "commute_max": 5200,  # verify
        "dual_flat": 6200,
    },
    # Berufskosten lump sums, same for both levels. verify
    "work": {"meals_full": 3200, "meals_reduced": 1600, "other_rate": 0.03, "other_min": 2000, "other_max": 4000,
             "side_rate": 0.2, "side_min": 800, "side_max": 2400},
    "family_allowance": {"child_u12": 215, "child_o12": 268, "education": 268},
}


def _make_2027() -> dict:
    """2027: confirmed pension limits and multipliers; federal tariff indexed provisionally.

    The EFD raised federal tariffs and deductions by 0.47% for 2027. Until the official
    table is entered here, thresholds are scaled by that factor and labelled provisional.
    """
    p = deepcopy(_2026)
    p.update(year=2027, status="Provisional: federal tariff scaled by 0.47% from 2026; verify against ESTV table",
             p3a_max=7373, p3a_max_no_pk=36864)
    p["bvg"] = {"entry": 23040, "coordination": 26880, "max_salary": 92160, "min_interest": 0.02}
    p["ahv"] = {"min_month": 1280, "max_month": 2560}
    for key in ("tariff_single", "tariff_married"):
        p["federal"][key] = [(round(t * 1.0047, -2), round(base * 1.0047, 2), rate)
                             for t, base, rate in p["federal"][key]]
    return p


PARAMS = {2026: _2026, 2027: _make_2027()}


def get(year: int) -> dict:
    return PARAMS.get(year) or PARAMS[max(PARAMS) if year > max(PARAMS) else min(PARAMS)]
