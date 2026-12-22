"""Wealth projection with fat-tailed (Student-t) annual returns, on GPU when available.

Return and risk come from stated long-run assumptions, not from recent price history."""
import numpy as np

from . import device

# Real (after-inflation) annual expectations in CHF for a balanced investor. Editable in the UI.
PROFILES = {
    "cautious": {"return": 0.015, "volatility": 0.06, "label": "Cautious (about 25% equities)"},
    "balanced": {"return": 0.028, "volatility": 0.10, "label": "Balanced (about 50% equities)"},
    "growth": {"return": 0.040, "volatility": 0.14, "label": "Growth (about 80% equities)"},
}


def simulate(start: float, yearly_saving: float, years: int, mean: float, volatility: float,
             target: float = 0, paths: int = 100_000, seed: int = 42, dof: float = 5.0) -> dict:
    years = max(1, min(int(years), 60))
    paths = max(1000, min(int(paths), 1_000_000))
    sigma = np.sqrt(np.log(1 + (volatility / (1 + mean)) ** 2))
    mu = np.log(1 + mean) - sigma**2 / 2
    scale = sigma * np.sqrt((dof - 2) / dof)        # unit-variance Student-t

    if device.torch is not None:
        torch = device.torch
        dev = "cuda" if device.cuda() else "cpu"
        torch.manual_seed(seed)
        dist = torch.distributions.StudentT(torch.tensor(dof, device=dev))
        wealth = torch.full((paths,), float(start), device=dev)
        history = [wealth.clone()]
        for _ in range(years):
            growth = torch.exp(mu + scale * dist.sample((paths,)).clamp(-8, 8))
            wealth = torch.clamp(wealth * growth + yearly_saving, min=0)
            history.append(wealth.clone())
        q = torch.tensor([0.05, 0.25, 0.5, 0.75, 0.95], device=dev)
        bands = torch.stack([torch.quantile(h, q) for h in history]).cpu().numpy()
        success = float((wealth >= target).float().mean().item()) if target else None
    else:
        rng = np.random.default_rng(seed)
        wealth = np.full(paths, float(start))
        history = [wealth.copy()]
        for _ in range(years):
            growth = np.exp(mu + scale * np.clip(rng.standard_t(dof, paths), -8, 8))
            wealth = np.clip(wealth * growth + yearly_saving, 0, None)
            history.append(wealth.copy())
        bands = np.array([np.quantile(h, [0.05, 0.25, 0.5, 0.75, 0.95]) for h in history])
        success = float((wealth >= target).mean()) if target else None

    return {
        "years": list(range(years + 1)),
        "bands": {name: [round(float(v)) for v in bands[:, i]]
                  for i, name in enumerate(("p5", "p25", "p50", "p75", "p95"))},
        "success_probability": None if success is None else round(success, 3),
        "paid_in": [round(start + yearly_saving * y) for y in range(years + 1)],
        "paths": paths,
        "device": device.info()["backend"],
    }
