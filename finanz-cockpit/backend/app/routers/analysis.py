"""Dashboards: overview, taxes, cash flow, portfolio, planning."""
from copy import deepcopy
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .. import auth, config, db, research, services
from ..advice import health, pension
from ..market import indicators, providers
from ..ml import device, forecast, montecarlo, portfolio
from ..tax import builder, engine, params

router = APIRouter(prefix="/api")


@router.get("/overview")
def overview(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        tax = services.tax_view(conn, pid)
        documents = conn.execute("SELECT count(*) n FROM documents WHERE profile_id = ?", (pid,)).fetchone()["n"]
        return {
            "net_worth": services.net_worth(conn, pid),
            "cashflow": services.cashflow(conn, pid),
            "tax": {"year": tax["year"], "has_income": tax["has_income"], "total": tax["result"]["total"],
                    "effective_rate": tax["result"]["effective_rate"],
                    "marginal_rate": tax["result"]["marginal_rate"], "gross": tax["meta"]["gross_salary"]},
            "pension": services.pension_view(conn, pid),
            "actions": services.action_items(conn, pid),
            "deadlines": pension.deadlines()[:4],
            "documents": documents,
        }


@router.get("/tax")
def tax(year: int | None = None, joint: bool = False, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return services.tax_view(conn, pid, year, joint)


class Scenario(BaseModel):
    year: int
    joint: bool = False
    extra_income: float = 0
    pillar3a: float | None = None
    bvg_buyin: float = 0
    childcare: float | None = None
    donations: float | None = None
    married: bool | None = None


@router.post("/tax/simulate")
def simulate(body: Scenario, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        ids = [pid]
        partner = services.household_partner(conn, pid)
        if partner and (body.joint or db.facts(conn, pid).get("civil_status") == "married"):
            ids.append(partner)
        household, _ = builder.build(conn, ids, body.year)
    base = engine.compute(household)
    changed = deepcopy(household)
    person = changed.persons[0]
    person.net_salary = max(0, person.net_salary + body.extra_income)
    if body.pillar3a is not None:
        person.pillar3a = body.pillar3a
    person.bvg_buyin += body.bvg_buyin
    if body.donations is not None:
        changed.donations = body.donations
    if body.married is not None:
        changed.married = body.married
    if body.childcare is not None:
        young = [c for c in changed.children if c["age"] < 14]
        for child in young:
            child["childcare"] = body.childcare / len(young)
    result = engine.compute(changed)
    return {"base": base["total"], "scenario": result["total"], "difference": round(result["total"] - base["total"]),
            "breakdown": result["breakdown"], "p3a_cap": engine.p3a_cap(person, params.get(body.year))}


class Withdrawal(BaseModel):
    amount: float = Field(ge=0, le=100_000_000)
    parts: int = Field(default=3, ge=1, le=10)
    year: int = Field(default_factory=lambda: date.today().year)


@router.post("/tax/withdrawal")
def withdrawal(body: Withdrawal, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        facts = db.facts(conn, pid)
    married = facts.get("civil_status") == "married"
    religion = facts.get("religion", "none")
    plan = [{"parts": n, "tax": round(n * engine.capital_withdrawal_tax(body.amount / n, body.year, married,
                                                                        religion))} for n in range(1, body.parts + 1)]
    return {"plan": plan}


@router.get("/cashflow")
def cashflow(months: int = 12, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return services.cashflow(conn, pid, max(1, min(months, 120)))


# --- portfolio ---------------------------------------------------------------------

def _holding(conn, holding_id: int, pid: int) -> dict:
    row = conn.execute("SELECT * FROM holdings WHERE id = ? AND profile_id = ?", (holding_id, pid)).fetchone()
    if not row:
        raise HTTPException(404, "Holding not found.")
    return dict(row)


@router.get("/portfolio")
def portfolio_view(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        holdings = services.holdings_view(conn, pid)
    total = sum(h["value_chf"] for h in holdings)
    cost_known = [h for h in holdings if h["pl_chf"] is not None]
    return {"holdings": holdings, "total_chf": round(total), "offline": config.OFFLINE_MODE,
            "pl_chf": round(sum(h["pl_chf"] for h in cost_known)) if cost_known else None}


def _resolve_missing_symbols(pid: int) -> list[str]:
    """Holdings imported from files only have an ISIN or Valor number; find their ticker once."""
    errors = []
    with db.session() as conn:
        missing = [h for h in db.rows(conn, "holdings", pid) if not h["symbol"] and (h["isin"] or h["valor"])
                   and h["quotation"] != "percent"]
    for holding in missing:
        isin, symbol = holding["isin"], ""
        try:
            if not isin:
                listed = providers.six_by_valor(holding["valor"])
                if not listed:
                    errors.append(f"Valor {holding['valor']}: not listed on SIX; add a ticker or ISIN yourself")
                    continue
                isin = listed["ISIN"]
                if listed.get("TradingBaseCurrency") == "CHF" and listed.get("ValorSymbol"):
                    symbol = f"{listed['ValorSymbol']}.SW"
            matches = providers.yahoo_lookup(isin)
            symbol = matches[0]["symbol"] if matches else symbol
        except Exception as exc:
            errors.append(f"{isin or holding['valor']}: {exc}")
            continue
        with db.session() as conn:
            conn.execute("UPDATE holdings SET isin = ?, symbol = ? WHERE id = ?", (isin, symbol, holding["id"]))
    return errors


@router.post("/portfolio/refresh")
def refresh(force: bool = False, pid: int = Depends(auth.current_profile)):
    errors = [] if config.OFFLINE_MODE else _resolve_missing_symbols(pid)
    with db.session() as conn:
        items = [{"symbol": h["symbol"], "tv_symbol": h["tv_symbol"], "isin": h["isin"], "currency": h["currency"]}
                 for h in db.rows(conn, "holdings", pid) if h["symbol"] and h["source"] != "demo"]
    result = providers.refresh(items, max_age_hours=0 if force else 6)
    result["errors"] = errors + result["errors"]
    return result


@router.get("/portfolio/lookup")
def lookup(q: str, pid: int = Depends(auth.current_profile)):
    try:
        return providers.yahoo_lookup(q[:40])
    except Exception as exc:
        raise HTTPException(502, f"Lookup failed: {exc}") from exc


@router.get("/portfolio/{holding_id}/chart")
def chart(holding_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        holding = _holding(conn, holding_id, pid)
        history = providers.history(conn, holding["symbol"] or "")
    return indicators.analyse(history, series=True)


@router.post("/portfolio/{holding_id}/prices")
def upload_prices(holding_id: int, file: UploadFile, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        holding = _holding(conn, holding_id, pid)
    symbol = holding["symbol"] or holding["isin"]
    if not symbol or not providers.valid_symbol(symbol):
        raise HTTPException(400, "Give the holding a ticker or ISIN first.")
    text = file.file.read(5_000_000).decode("utf-8-sig", errors="replace")
    count = providers.import_csv(symbol, text, holding["currency"] or "CHF") if text.strip() else 0
    if not count:
        raise HTTPException(400, "No rows read. Expected columns: date, close.")
    with db.session() as conn:
        conn.execute("UPDATE holdings SET symbol = ? WHERE id = ?", (symbol, holding_id))
    return {"rows": count}


@router.get("/portfolio/{holding_id}/forecast")
def volatility(holding_id: int, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        holding = _holding(conn, holding_id, pid)
        history = providers.history(conn, holding["symbol"] or "")
    return forecast.volatility_forecast(history)


@router.get("/portfolio-risk")
def risk(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        holdings = services.holdings_view(conn, pid)
        histories = {h["symbol"]: providers.history(conn, h["symbol"]) for h in holdings if h["symbol"]}
    values: dict[str, float] = {}
    for h in holdings:
        values[h["symbol"]] = values.get(h["symbol"], 0) + h["value_chf"]
    return portfolio.analyse(histories, values)


class Projection(BaseModel):
    start: float = Field(ge=0, le=1e10)
    yearly_saving: float = Field(ge=-1e8, le=1e8)
    years: int = Field(ge=1, le=60)
    profile: str = "balanced"
    mean: float | None = Field(default=None, ge=-0.1, le=0.2)
    volatility: float | None = Field(default=None, ge=0.001, le=0.6)
    target: float = Field(default=0, ge=0, le=1e10)


@router.post("/montecarlo")
def monte_carlo(body: Projection, pid: int = Depends(auth.current_profile)):
    preset = montecarlo.PROFILES.get(body.profile, montecarlo.PROFILES["balanced"])
    return montecarlo.simulate(body.start, body.yearly_saving, body.years,
                               body.mean if body.mean is not None else preset["return"],
                               body.volatility or preset["volatility"], body.target,
                               paths=200_000 if device.cuda() else 50_000)


@router.get("/ml-info")
def ml_info(pid: int = Depends(auth.current_profile)):
    return {**device.info(), "profiles": montecarlo.PROFILES}


@router.get("/research")
def research_security(q: str, pid: int = Depends(auth.current_profile)):
    """Look up a security the user typed: technicals plus news from their SearXNG."""
    try:
        term = research.check_term(q, private=set())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return research.research(term, with_series=True)


# --- planning ----------------------------------------------------------------------

@router.get("/pension")
def pension_view(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return services.pension_view(conn, pid)


@router.get("/insurance")
def insurance_view(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        return services.insurance_view(conn, pid)


class Franchise(BaseModel):
    premium_month: float = Field(gt=0, le=5000)
    franchise: int = 300
    expected_costs: float = Field(default=500, ge=0, le=1e6)
    child: bool = False


@router.post("/insurance/franchise")
def franchise(body: Franchise, pid: int = Depends(auth.current_profile)):
    return health.franchise_table(body.premium_month, body.franchise, body.expected_costs, body.child)


@router.get("/family")
def family(goal: float = 30000, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        facts = db.facts(conn, pid)
    year = date.today().year
    return pension.children_plan(builder.children_for(facts, year), year, max(0, min(goal, 1e7)))
