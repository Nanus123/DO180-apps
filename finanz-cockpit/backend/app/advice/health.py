"""Mandatory health insurance (KVG): which franchise costs least?"""
ADULT_FRANCHISES = [300, 500, 1000, 1500, 2000, 2500]
CHILD_FRANCHISES = [0, 100, 200, 300, 400, 500, 600]
MAX_REBATE_SHARE = 0.7          # KVV Art. 95: rebate at most 70% of the extra risk


def yearly_cost(premium_year: float, franchise: int, costs: float, retention_cap: int = 700) -> float:
    """Premium plus out-of-pocket: franchise, then 10% retention up to the cap."""
    below = min(costs, franchise)
    retention = min(0.1 * max(0, costs - franchise), retention_cap)
    return premium_year + below + retention


def franchise_table(current_premium_month: float, current_franchise: int, expected_costs: float,
                    child: bool = False, premiums_month: dict | None = None) -> dict:
    """premiums_month: {franchise: CHF} from your insurer/priminfo makes this exact.
    Otherwise premiums are estimated with the legal maximum rebate."""
    options = CHILD_FRANCHISES if child else ADULT_FRANCHISES
    lowest, cap = options[0], 350 if child else 700
    premiums_month = {int(k): float(v) for k, v in (premiums_month or {}).items() if v}
    base = current_premium_month * 12 + MAX_REBATE_SHARE * max(0, current_franchise - lowest)

    def premium(franchise):
        if franchise in premiums_month:
            return premiums_month[franchise] * 12
        if franchise == current_franchise:
            return current_premium_month * 12
        return base - MAX_REBATE_SHARE * (franchise - lowest)

    costs_grid = list(range(0, 8001, 250))
    rows = [{"franchise": f, "premium_year": round(premium(f)),
             "total_at_expected": round(yearly_cost(premium(f), f, expected_costs, cap)),
             "worst_case": round(premium(f) + f + cap),
             "curve": [round(yearly_cost(premium(f), f, c, cap)) for c in costs_grid]} for f in options]
    best = min(rows, key=lambda r: r["total_at_expected"])
    current = next((r for r in rows if r["franchise"] == current_franchise), rows[0])
    low, high = rows[0], rows[-1]
    break_even = next((c for c in range(0, 20001, 50)
                       if yearly_cost(high["premium_year"], high["franchise"], c, cap)
                       >= yearly_cost(low["premium_year"], low["franchise"], c, cap)), None)
    return {
        "rows": rows, "costs": costs_grid, "best": best["franchise"],
        "current": current_franchise, "expected_costs": expected_costs,
        "saving_vs_current": current["total_at_expected"] - best["total_at_expected"],
        "break_even_costs": break_even,
        "estimated": not premiums_month,
        "note": "Raise the franchise by 30 November or earlier as your insurer requires, only if you hold the "
                "full franchise plus retention in savings.",
    }
