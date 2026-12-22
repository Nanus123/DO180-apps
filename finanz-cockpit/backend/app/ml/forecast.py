"""Volatility forecasting with honest out-of-sample testing.

Price direction is close to unpredictable; the *size* of price moves is not. Several
models predict the next 21 days' volatility and the one with the lowest error on
data it never saw is used."""
import numpy as np

from ..market.indicators import TRADING_DAYS
from . import device

HORIZON = 21


def _features(returns: np.ndarray):
    """HAR features (daily, weekly, monthly variance) -> log variance of the next HORIZON days."""
    sq = returns**2
    xs, ys, idx = [], [], []
    for t in range(63, len(returns) + 1):
        xs.append([np.log(sq[t - n:t].mean() + 1e-10) for n in (1, 5, 22, 63)])
        future = sq[t:t + HORIZON]
        ys.append(np.log(future.mean() + 1e-10) if len(future) == HORIZON else np.nan)
        idx.append(t)
    return np.array(xs), np.array(ys), idx


def _fit_har(x, y, x_new):
    design = np.column_stack([np.ones(len(x)), x])
    coef, *_ = np.linalg.lstsq(design, y, rcond=None)
    return np.column_stack([np.ones(len(x_new)), x_new]) @ coef


def _fit_mlp(x, y, x_new):
    torch = device.torch
    torch.manual_seed(7)
    dev = "cuda" if device.cuda() else "cpu"
    mean, std = x.mean(0), x.std(0) + 1e-9
    xt = torch.tensor((x - mean) / std, dtype=torch.float32, device=dev)
    yt = torch.tensor(y - y.mean(), dtype=torch.float32, device=dev).unsqueeze(1)
    model = torch.nn.Sequential(torch.nn.Linear(x.shape[1], 16), torch.nn.GELU(),
                                torch.nn.Linear(16, 8), torch.nn.GELU(), torch.nn.Linear(8, 1)).to(dev)
    optimiser = torch.optim.AdamW(model.parameters(), lr=0.01, weight_decay=0.05)
    for _ in range(250):
        optimiser.zero_grad()
        torch.nn.functional.huber_loss(model(xt), yt).backward()
        optimiser.step()
    with torch.no_grad():
        new = torch.tensor((x_new - mean) / std, dtype=torch.float32, device=dev)
        return model(new).squeeze(1).cpu().numpy() + y.mean()


def volatility_forecast(history: list[dict]) -> dict:
    close = np.array([r["close"] for r in history], float)
    returns = np.diff(np.log(close))
    if len(returns) < 250:
        return {"available": False, "reason": "Needs about one year of daily prices."}
    x, y, idx = _features(returns)
    known = ~np.isnan(y)
    x_known, y_known = x[known], y[known]
    split = int(len(y_known) * 0.7)
    train = slice(0, split - HORIZON)          # gap so training targets do not overlap the test period
    test = slice(split, len(y_known))

    ewma = returns[:63].var()
    ewma_path = []
    for r in returns:
        ewma = 0.94 * ewma + 0.06 * r * r
        ewma_path.append(ewma)
    ewma_log = np.log(np.array([ewma_path[t - 1] for t in idx]) + 1e-10)

    def vol(log_var):
        return np.sqrt(np.exp(log_var) * TRADING_DAYS)

    predictions = {"Last month (naive)": (x[:, 2][known][test], x[-1, 2]),
                   "EWMA 0.94": (ewma_log[known][test], ewma_log[-1])}
    fitters = {"HAR regression": _fit_har}
    if device.torch is not None:
        fitters["Neural net"] = _fit_mlp
    for name, fit in fitters.items():
        tested = fit(x_known[train], y_known[train], x_known[test])
        latest = fit(x_known, y_known, x[-1:])[0]          # refit on everything for the live forecast
        predictions[name] = (tested, latest)

    actual = vol(y_known[test])
    scores = {name: float(np.sqrt(np.mean((vol(p) - actual) ** 2))) for name, (p, _) in predictions.items()}
    best = min(scores, key=scores.get)
    naive = scores["Last month (naive)"]
    return {
        "available": True,
        "horizon_days": HORIZON,
        "model": best,
        "forecast_annual_volatility": round(float(vol(predictions[best][1])), 4),
        "expected_monthly_move": round(float(vol(predictions[best][1]) * np.sqrt(HORIZON / TRADING_DAYS)), 4),
        "test_rmse": {k: round(v, 4) for k, v in scores.items()},
        "improvement_over_naive": round(1 - scores[best] / naive, 3) if naive else 0,
        "test_points": int(len(actual)),
        "device": device.info()["backend"],
    }
