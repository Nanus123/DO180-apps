"""Portfolio risk: shrunk covariance, risk contributions, low-risk weightings.

Expected returns are deliberately not estimated: a few years of prices cannot do it."""
import numpy as np

from ..market.indicators import TRADING_DAYS


def aligned_returns(histories: dict[str, list[dict]], max_days: int = 504):
    """Daily log returns on dates common to all symbols."""
    series = {s: {r["date"]: r["close"] for r in h} for s, h in histories.items() if len(h) > 60}
    if not series:
        return [], np.empty((0, 0)), []
    dates = sorted(set.intersection(*(set(v) for v in series.values())))[-max_days - 1:]
    if len(dates) < 61:
        return [], np.empty((0, 0)), []
    symbols = list(series)
    prices = np.array([[series[s][d] for s in symbols] for d in dates], float)
    return symbols, np.diff(np.log(prices), axis=0), dates


def shrunk_covariance(returns: np.ndarray) -> np.ndarray:
    """Ledoit-Wolf shrinkage towards a scaled identity matrix."""
    n, p = returns.shape
    x = returns - returns.mean(axis=0)
    sample = x.T @ x / n
    mu = np.trace(sample) / p
    target = mu * np.eye(p)
    d2 = ((sample - target) ** 2).sum()
    b2 = sum(((np.outer(row, row) - sample) ** 2).sum() for row in x) / n**2
    weight = 0.0 if d2 == 0 else min(b2, d2) / d2
    return weight * target + (1 - weight) * sample


def risk_parity(cov: np.ndarray, iterations: int = 500) -> np.ndarray:
    """Long-only weights where each position contributes equal risk (cyclical coordinate descent)."""
    p = len(cov)
    x = 1 / np.sqrt(np.diag(cov))
    budget = 1 / p
    for _ in range(iterations):
        for i in range(p):
            b = cov[i] @ x - cov[i, i] * x[i]
            x[i] = (-b + np.sqrt(b * b + 4 * cov[i, i] * budget)) / (2 * cov[i, i])
    return x / x.sum()


def min_variance(cov: np.ndarray, iterations: int = 4000, cap: float = 1.0) -> np.ndarray:
    """Long-only minimum variance with an optional per-position cap (projected gradient)."""
    p = len(cov)
    cap = max(cap, 1 / p)
    w = np.full(p, 1 / p)
    step = 1 / (2 * np.linalg.eigvalsh(cov)[-1])

    def project(v):
        lo, hi = v.min() - 1, v.max()
        for _ in range(60):
            mid = (lo + hi) / 2
            if np.clip(v - mid, 0, cap).sum() > 1:
                lo = mid
            else:
                hi = mid
        return np.clip(v - hi, 0, cap)

    for _ in range(iterations):
        w = project(w - step * 2 * cov @ w)
    return w / w.sum()


def analyse(histories: dict[str, list[dict]], values: dict[str, float]) -> dict:
    symbols, returns, dates = aligned_returns(histories)
    total = sum(values.get(s, 0) for s in symbols)
    if len(symbols) < 1 or total <= 0:
        return {"available": False, "reason": "Needs at least 60 days of price history for the holdings."}
    weights = np.array([values.get(s, 0) / total for s in symbols])
    cov = shrunk_covariance(returns) * TRADING_DAYS
    variance = float(weights @ cov @ weights)
    contribution = weights * (cov @ weights) / variance if variance else weights
    std = np.sqrt(np.diag(cov))
    daily = returns @ weights
    var95 = float(-np.quantile(daily, 0.05))
    out = {
        "available": True,
        "symbols": symbols,
        "from": dates[0], "to": dates[-1],
        "volatility": round(float(np.sqrt(variance)), 4),
        "var95_daily_chf": round(var95 * total),
        "diversification_ratio": round(float(weights @ std / np.sqrt(variance)), 2) if variance else 1,
        "positions": [{"symbol": s, "weight": round(float(weights[i]), 4),
                       "risk_share": round(float(contribution[i]), 4), "volatility": round(float(std[i]), 4)}
                      for i, s in enumerate(symbols)],
        "correlation": np.round(cov / np.outer(std, std), 2).tolist(),
    }
    if len(symbols) > 1:
        for key, w in (("risk_parity", risk_parity(cov)), ("min_variance", min_variance(cov, cap=0.4))):
            out[key] = {"volatility": round(float(np.sqrt(w @ cov @ w)), 4),
                        "weights": {s: round(float(w[i]), 4) for i, s in enumerate(symbols)}}
    return out
