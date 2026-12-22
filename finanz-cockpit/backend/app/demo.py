"""Sample data so the dashboards can be explored before uploading anything real.

Everything created here has source='demo' and is removed in one click. Demo prices are
synthetic random walks under DEMO-* symbols, never mixed with real market data."""
from datetime import date, timedelta

import numpy as np

from . import db
from .market import providers

_HOLDINGS = [
    ("DEMO-WORLD", "Demo World Equity ETF", 420, 98.0, "equity", 0.07, 0.15, 112.0),
    ("DEMO-CH", "Demo Swiss Market ETF", 150, 121.0, "equity", 0.05, 0.13, 134.0),
    ("DEMO-TECH", "Demo Technology Share", 60, 180.0, "equity", 0.12, 0.34, 215.0),
    ("DEMO-BOND", "Demo CHF Bond ETF", 200, 92.0, "bond", 0.012, 0.04, 93.5),
]


def _prices(seed: int, drift: float, vol: float, last: float):
    rng = np.random.default_rng(seed)
    days, day = [], date.today()
    while len(days) < 500:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    days.reverse()
    market = np.random.default_rng(99).standard_normal(500)      # shared factor -> realistic correlation
    shocks = 0.6 * market + 0.8 * rng.standard_normal(500)
    path = np.exp(np.cumsum(drift / 252 + vol / np.sqrt(252) * shocks))
    close = path * last / path[-1]
    spread = vol / np.sqrt(252) * close * 0.6
    return [(d.isoformat(), float(c - s / 3), float(c + s), float(c - s), float(c), float(rng.integers(5e3, 9e4)))
            for d, c, s in zip(days, close, spread)]


def load(profile_id: int) -> None:
    today = date.today()
    year = today.year
    with db.session() as conn:
        remove_in(conn, profile_id)
        add = lambda table, row: db.insert(conn, table, profile_id, row, source="demo")
        add("income", {"year": year, "kind": "salary", "employer": "Demo AG", "gross": 128000, "net": 111500,
                       "bvg_contrib": 7600})
        add("deductions", {"year": year, "kind": "pillar3a", "amount": 4000, "note": "Demo 3a"})
        add("assets", {"kind": "account", "name": "Demo savings", "value": 38000, "as_of": today.isoformat()})
        add("assets", {"kind": "3a", "name": "Demo 3a", "value": 46500, "as_of": today.isoformat()})
        add("assets", {"kind": "pk", "name": "Demo pension fund", "value": 118000, "buyin_potential": 54000,
                       "annual_contribution": 15200, "as_of": today.isoformat()})
        add("insurances", {"kind": "health_basic", "provider": "Demo Kasse", "premium_year": 5280,
                           "franchise": 300})
        add("insurances", {"kind": "liability", "provider": "Demo Insurance", "premium_year": 140})
        for i, (symbol, name, quantity, cost, asset_class, drift, vol, last) in enumerate(_HOLDINGS):
            add("holdings", {"symbol": symbol, "name": name, "quantity": quantity, "cost_price": cost,
                             "currency": "CHF", "asset_class": asset_class})
            rows = _prices(i + 1, drift, vol, last)
            providers.store_history(conn, symbol, rows, "synthetic demo")
            providers.store_quote(conn, symbol, rows[-1][4], "CHF", "synthetic demo")
        month = today.replace(day=1)
        rng = np.random.default_rng(5)
        for _ in range(12):
            month = (month - timedelta(days=1)).replace(day=1)
            for day, text, amount, category in [
                (25, "Lohn Demo AG", 9290, "Salary"), (1, "Miete Wohnung", -2650, "Housing"),
                (2, "Krankenkasse Demo", -440, "Health insurance"), (5, "Migros Thalwil", -420, "Groceries"),
                (14, "Coop Thalwil", -380, "Groceries"), (8, "SBB CFF FFS", -185, "Transport"),
                (11, "Restaurant Seeblick", -230, "Restaurants"), (18, "Swisscom", -109, "Telecom & media"),
                (20, "Digitec Galaxus", -240, "Shopping"), (27, "Einzahlung 3a", -350, "Pillar 3a"),
                (28, "Steueramt Thalwil", -1350, "Taxes"), (21, "Hotel / Ausflug", -390, "Travel & leisure"),
            ]:
                jitter = 1 if category in ("Salary", "Housing", "Health insurance") else float(rng.uniform(0.7, 1.3))
                add("transactions", {"date": month.replace(day=day).isoformat(), "description": text,
                                     "amount": round(amount * jitter, 2), "category": category})


def remove_in(conn, profile_id: int) -> None:
    for table in db.RECORD_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE profile_id = ? AND source = 'demo'", (profile_id,))
