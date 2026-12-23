from app.ingest.parsers import classify, purchase_contract
from app.tax import engine

CONTRACT = """Öffentliche Beurkundung
Kaufvertrag
Grundbuch Musterdorf, Stockwerkeigentum
Der Kaufpreis beträgt Fr. 900'000.-- (Franken neunhunderttausend).
Er ist wie folgt zu tilgen: Anzahlung an den Kaufpreis CHF 90'000.00
Register-Schuldbrief CHF 1'500'000.00
"""


def test_a_purchase_contract_yields_only_the_price_and_waits_for_review():
    assert classify(CONTRACT, "scan.pdf")[0] == "purchase_contract"
    result = purchase_contract(CONTRACT)
    assert [(a["kind"], a["value"]) for a in result["assets"]] == [("property", 900000)]
    assert result["warnings"] and result["final"]


def household(**kwargs):
    return engine.Household(year=2026, persons=[engine.Person()], **kwargs)


def test_property_abroad_is_not_taxed_but_raises_the_rate():
    home = engine.compute(household(wealth=500000), marginal=False)
    both = engine.compute(household(wealth=500000, wealth_abroad=500000), marginal=False)
    everything = engine.compute(household(wealth=1000000), marginal=False)
    assert both["wealth"] == 500000
    assert home["wealth_tax"] < both["wealth_tax"] < everything["wealth_tax"]
    assert abs(both["wealth_tax"] - everything["wealth_tax"] / 2) < 0.01


def test_wealth_split_and_net_worth_items(client):
    from app import db, services
    from app.tax import builder

    for kind, value in (("property", 600000), ("property_abroad", 200000), ("debt", 400000), ("account", 200000)):
        client.post("/api/records/assets", json={"kind": kind, "name": kind, "value": value})
    pid = client.get("/api/records/assets").json()[0]["profile_id"]
    with db.session() as conn:
        worth = services.net_worth(conn, pid)
        extras = builder.person_and_extras(conn, pid, 2026)[1]
    assert worth["total"] == 600000 and worth["items"][0]["name"] == "property"
    assert worth["groups"]["Property"] == 800000
    assert (extras["wealth"], extras["wealth_abroad"]) == (480000, 120000)


def test_no_savings_rate_when_the_income_is_clearly_missing(client):
    for amount, category in ((-5000, "Groceries"), (100, "Other income")):
        client.post("/api/records/transactions", json={"date": "2026-05-01", "amount": amount,
                                                       "description": "x", "category": category})
    flows = client.get("/api/cashflow").json()
    assert flows["savings_rate"] is None and flows["income_incomplete"]


def test_salary_certificate_stands_in_when_the_salary_is_paid_elsewhere(client):
    client.post("/api/records/income", json={"year": 2025, "kind": "salary", "net": 120000})
    flows = client.get("/api/cashflow").json()          # spending 5000, income 100 in the statements
    assert flows["income_from_salary"] and flows["average_income"] == 10000
    assert flows["savings_rate"] == 0.5 and not flows["income_incomplete"]


def test_a_policy_needs_a_type_and_a_combined_one_covers_both(client):
    assert client.post("/api/records/insurances", json={"kind": "", "provider": "x"}).status_code == 400
    client.post("/api/records/insurances", json={"kind": "household_liability", "provider": "x", "premium_year": 300})
    covered = {c["kind"]: c["covered"] for c in client.get("/api/insurance").json()["checklist"]}
    assert covered["liability"] and covered["household"]
