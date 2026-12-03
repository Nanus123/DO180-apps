"""AI price model.

Gradient-boosted trees (scikit-learn HistGradientBoostingRegressor) trained on
the log price of all aggregated listings, one model per offer type (rent / buy).
Two additional quantile models (10 % / 90 %) give an 80 % prediction interval.

Swap apartments are excluded from training (their rents usually stem from old
contracts and are below market), and only one copy of each cross-posted
apartment is used so duplicates cannot leak between train and test split.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import KFold, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import TargetEncoder

from ..enrichment import FEATURES
from ..geo import CANTON_CODES, fold

log = logging.getLogger(__name__)

OFFER_TYPES = ("rent", "buy")
MODEL_VERSION = 4
# Living area per room outside this range points to a data error (wrong room count, a loft, a studio
# listed as several rooms) and is neither trained on nor rated.
AREA_PER_ROOM = (10.0, 60.0)  # bump when the feature set changes; older saved models are retrained
MIN_TRAINING_SAMPLES = 60
FEATURE_KEYS = list(FEATURES)
NUMERIC_COLUMNS = [
    "rooms", "area_m2", "floor", "building_age", "lat", "lon", "transit_distance_m",
    "travel_time_hub_min", "lake_view", "is_temporary", "stop_train", "stop_tram", "stop_bus",
] + [f"feat_{k}" for k in FEATURE_KEYS]
COLUMNS = NUMERIC_COLUMNS + ["canton", "city_key"]

# Columns that are shown together in the "what drives the price" chart.
IMPORTANCE_GROUPS = {
    "rooms": "Zimmer", "area_m2": "Wohnfläche", "floor": "Stockwerk", "building_age": "Baujahr",
    "lat": "Lage (Koordinaten)", "lon": "Lage (Koordinaten)", "canton": "Kanton",
    "city_key": "Gemeinde (Preisniveau)",
    "transit_distance_m": "Distanz zur ÖV-Haltestelle", "travel_time_hub_min": "Reisezeit ins Zentrum",
    "stop_train": "ÖV-Verkehrsmittel", "stop_tram": "ÖV-Verkehrsmittel", "stop_bus": "ÖV-Verkehrsmittel",
    "lake_view": "Seesicht", "is_temporary": "Befristet",
    **{f"feat_{k}": label for k, label in FEATURES.items()},
}


def build_frame(records: list[dict]) -> pd.DataFrame:
    """Convert listing dicts (DB rows or API input) into the model's feature matrix."""
    this_year = date.today().year
    rows = []
    for r in records:
        feats = set(r.get("features") or [])
        types = set(r.get("transit_types") or [])
        has_transit = r.get("transit_distance_m") is not None or bool(types)
        row = {
            "rooms": r.get("rooms"),
            "area_m2": r.get("area_m2"),
            "floor": r.get("floor"),
            "building_age": (this_year - r["year_built"]) if r.get("year_built") else None,
            "lat": r.get("lat"),
            "lon": r.get("lon"),
            "transit_distance_m": r.get("transit_distance_m"),
            "travel_time_hub_min": r.get("travel_time_hub_min"),
            "lake_view": 1 if r.get("lake_view") else 0,
            "is_temporary": 1 if r.get("is_temporary") else 0,
            "stop_train": (1 if "train" in types else 0) if has_transit else None,
            "stop_tram": (1 if "tram" in types else 0) if has_transit else None,
            "stop_bus": (1 if "bus" in types else 0) if has_transit else None,
            "canton": r.get("canton"),
            "city_key": fold(r["city"]) if r.get("city") else "unbekannt",
        }
        for key in FEATURE_KEYS:
            row[f"feat_{key}"] = 1 if key in feats else 0
        rows.append(row)
    df = pd.DataFrame(rows, columns=COLUMNS)
    df[NUMERIC_COLUMNS] = df[NUMERIC_COLUMNS].apply(pd.to_numeric, errors="coerce").astype(float)
    df["canton"] = pd.Categorical(df["canton"], categories=CANTON_CODES)
    df["city_key"] = df["city_key"].astype(str)
    return df


def _target_encoder() -> TargetEncoder:
    # scikit-learn >= 1.9 takes a CV splitter; older versions take random_state for the shuffling.
    if tuple(int(p) for p in sklearn.__version__.split(".")[:2]) >= (1, 9):
        return TargetEncoder(target_type="continuous", cv=KFold(5, shuffle=True, random_state=42))
    return TargetEncoder(target_type="continuous", random_state=42)


def _informative_columns(X: pd.DataFrame) -> list[str]:
    """Columns with at least two distinct known values. All-empty or constant columns (e.g. transit
    data when no transit lookup was done) crash scikit-learn's binning and carry no signal anyway."""
    return [c for c in X.columns if c != "city_key" and X[c].nunique(dropna=True) >= 2]


def _make_regressor(quantile: float | None, X_fit: pd.DataFrame) -> Pipeline:
    """Municipality -> smoothed price level (cross-fitted target encoding), then gradient boosting.

    The pipeline selects its own columns, so it can be applied to the full feature frame."""
    common = dict(max_iter=400, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=15,
                  l2_regularization=0.1, categorical_features="from_dtype", random_state=42)
    if quantile is None:
        booster = HistGradientBoostingRegressor(loss="squared_error", **common)
    else:
        booster = HistGradientBoostingRegressor(loss="quantile", quantile=quantile, **common)
    prep = ColumnTransformer(
        [("city", _target_encoder(), ["city_key"]), ("rest", "passthrough", _informative_columns(X_fit))],
        remainder="drop", verbose_feature_names_out=False,
    ).set_output(transform="pandas")
    return Pipeline([("prep", prep), ("model", booster)])


@dataclass
class PriceModel:
    offer_type: str
    mid: Pipeline
    low: Pipeline
    high: Pipeline
    metrics: dict = field(default_factory=dict)
    importances: list = field(default_factory=list)
    trained_at: str = ""
    # Conformal correction (log scale) that widens the raw quantile interval to ~80 % coverage.
    interval_margin: float = 0.0
    version: int = MODEL_VERSION
    # Training range of the living area (2nd to 98th percentile); outside it the model extrapolates.
    area_range: tuple = (0.0, 1e9)

    def warning(self, rec: dict) -> str | None:
        """Why a prediction for this listing is not reliable, or None."""
        return plausibility_warning(rec, self.area_range)

    def predict_log(self, X: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        stacked = np.vstack([self.low.predict(X) - self.interval_margin, self.mid.predict(X),
                             self.high.predict(X) + self.interval_margin])
        stacked.sort(axis=0)  # guarantee low <= mid <= high
        return stacked[1], stacked[0], stacked[2]

    def predict(self, records: list[dict]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        mid, low, high = self.predict_log(build_frame(records))
        return np.exp(mid), np.exp(low), np.exp(high)

    def summary(self) -> dict:
        return {"offer_type": self.offer_type, "trained_at": self.trained_at,
                "metrics": self.metrics, "importances": self.importances}


def plausibility_warning(rec: dict, area_range: tuple = (0.0, 1e9)) -> str | None:
    area, rooms = rec.get("area_m2"), rec.get("rooms")
    if not area or not rooms:
        return "Fläche oder Zimmerzahl fehlt"
    per_room = area / rooms
    if not AREA_PER_ROOM[0] <= per_room <= AREA_PER_ROOM[1]:
        return f"Ungewöhnliches Verhältnis von Fläche ({area:g} m²) zu Zimmerzahl ({rooms:g})"
    if not area_range[0] <= area <= area_range[1]:
        return f"Fläche ({area:g} m²) liegt ausserhalb des Bereichs der Trainingsdaten"
    return None


def _training_rows(conn: sqlite3.Connection, offer_type: str) -> list[dict]:
    rows = conn.execute(
        """SELECT * FROM listings
           WHERE offer_type = ? AND is_primary = 1 AND is_swap = 0
             AND price > 0 AND area_m2 IS NOT NULL AND rooms IS NOT NULL""",
        (offer_type,),
    ).fetchall()
    records = []
    for row in rows:
        rec = dict(row)
        rec["features"] = json.loads(rec["features"])
        rec["transit_types"] = json.loads(rec["transit_types"])
        records.append(rec)
    records = [r for r in records if plausibility_warning(r) is None]
    if len(records) < 20:
        return records
    ppm = np.array([r["price"] / r["area_m2"] for r in records])
    lo, hi = np.percentile(ppm, [1, 99])
    return [r for r, v in zip(records, ppm) if lo <= v <= hi]


def _importances(model, X_test: pd.DataFrame, y_test: np.ndarray) -> list[dict]:
    result = permutation_importance(model, X_test, y_test, n_repeats=4, random_state=0,
                                    scoring="neg_mean_absolute_error")
    grouped: dict[str, float] = {}
    for column, value in zip(X_test.columns, result.importances_mean):
        label = IMPORTANCE_GROUPS.get(column, column)
        grouped[label] = grouped.get(label, 0.0) + max(0.0, float(value))
    total = sum(grouped.values()) or 1.0
    ranked = sorted(grouped.items(), key=lambda kv: kv[1], reverse=True)
    return [{"label": k, "share": round(v / total, 4)} for k, v in ranked if v > 0][:12]


def _out_of_fold(X: pd.DataFrame, y: np.ndarray, folds: int = 5) -> np.ndarray:
    """Log-price predictions where every listing is scored by a model that never saw it."""
    oof = np.empty(len(y))
    for train_idx, test_idx in KFold(folds, shuffle=True, random_state=0).split(X):
        model = _make_regressor(None, X.iloc[train_idx]).fit(X.iloc[train_idx], y[train_idx])
        oof[test_idx] = model.predict(X.iloc[test_idx])
    return oof


def train(conn: sqlite3.Connection, offer_type: str) -> tuple[PriceModel, dict] | None:
    """Train the models for one offer type.

    Returns the model and out-of-fold information used to score the training listings
    themselves: in-sample predictions would be pulled towards the asking price and hide
    bargains. `{"mid": {group_id: oof_log_price}, "scale": s}` where `s` rescales the
    quantile-model interval so that it covers 80 % of the out-of-fold residuals.
    """
    records = _training_rows(conn, offer_type)
    if len(records) < MIN_TRAINING_SAMPLES:
        log.warning("Zu wenige Daten für das %s-Modell (%d Inserate).", offer_type, len(records))
        return None
    X = build_frame(records)
    y = np.log(np.array([r["price"] for r in records], dtype=float))
    # 60 % training, 20 % calibration of the interval, 20 % untouched test set for the metrics.
    X_tr, X_rest, y_tr, y_rest = train_test_split(X, y, test_size=0.4, random_state=42)
    X_cal, X_te, y_cal, y_te = train_test_split(X_rest, y_rest, test_size=0.5, random_state=43)

    def fit_models(X_fit, y_fit) -> dict:
        models = {"mid": _make_regressor(None, X_fit), "low": _make_regressor(0.1, X_fit),
                  "high": _make_regressor(0.9, X_fit)}
        for m in models.values():
            m.fit(X_fit, y_fit)
        return models

    models = fit_models(X_tr, y_tr)
    # Conformalized quantile regression: how far outside the raw interval do calibration points fall?
    scores = np.maximum(models["low"].predict(X_cal) - y_cal, y_cal - models["high"].predict(X_cal))
    level = min(1.0, 0.8 * (1 + 1 / len(y_cal)))
    margin = float(np.quantile(scores, level))

    probe = PriceModel(offer_type, models["mid"], models["low"], models["high"], interval_margin=margin)
    mid_log, lo_log, hi_log = probe.predict_log(X_te)
    pred, lo, hi, actual = np.exp(mid_log), np.exp(lo_log), np.exp(hi_log), np.exp(y_te)
    metrics = {
        "n_samples": len(records),
        "n_test": int(len(y_te)),
        "mae_chf": round(float(mean_absolute_error(actual, pred)), 0),
        "mape_pct": round(float(np.mean(np.abs(pred - actual) / actual) * 100), 1),
        "r2": round(float(r2_score(actual, pred)), 3),
        "interval_coverage_pct": round(float(np.mean((actual >= lo) & (actual <= hi)) * 100), 1),
    }
    importances = _importances(models["mid"], X_te, y_te)

    # Final models use all available data; the calibrated margin is kept.
    models = fit_models(X, y)
    area_range = tuple(float(v) for v in np.percentile([r["area_m2"] for r in records], [2, 98]))
    model = PriceModel(offer_type, models["mid"], models["low"], models["high"], metrics, importances,
                       datetime.now(timezone.utc).isoformat(timespec="seconds"), margin,
                       area_range=area_range)

    # Out-of-fold centre + normalised conformal scaling of the interval width.
    oof = _out_of_fold(X, y)
    mid_f, low_f, high_f = model.predict_log(X)
    eps = 1e-6
    scores = np.maximum((oof - y) / np.maximum(mid_f - low_f, eps), (y - oof) / np.maximum(high_f - mid_f, eps))
    scale = float(np.quantile(scores, 0.8))
    oof_info = {"mid": {(r.get("group_id") or r["id"]): float(v) for r, v in zip(records, oof)}, "scale": scale}
    log.info("Modell %s trainiert: %s", offer_type, metrics)
    return model, oof_info


def score_listings(conn: sqlite3.Connection, model: PriceModel, oof: dict | None = None) -> int:
    """Store predictions for all listings. Listings used in training get their out-of-fold
    estimate and a rescaled interval; all others (swaps, outliers) are genuinely unseen."""
    rows = conn.execute("SELECT * FROM listings WHERE offer_type = ?", (model.offer_type,)).fetchall()
    if not rows:
        return 0
    records = []
    for row in rows:
        rec = dict(row)
        rec["features"] = json.loads(rec["features"])
        rec["transit_types"] = json.loads(rec["transit_types"])
        records.append(rec)
    mid_log, low_log, high_log = model.predict_log(build_frame(records))
    if oof:
        scale = oof["scale"]
        for i, rec in enumerate(records):
            centre = oof["mid"].get(rec.get("group_id") or rec["id"])
            if centre is not None:
                low_log[i] = centre - scale * (mid_log[i] - low_log[i])
                high_log[i] = centre + scale * (high_log[i] - mid_log[i])
                mid_log[i] = centre
    mid, low, high = np.exp(mid_log), np.exp(low_log), np.exp(high_log)
    rounding = 10 if model.offer_type == "rent" else 1000
    updates = []
    for rec, m, lo, hi in zip(records, mid, low, high):
        if model.warning(rec):  # unreliable: store no prediction rather than a misleading one
            updates.append((None, None, None, rec["id"]))
        else:
            updates.append((round(float(m) / rounding) * rounding, round(float(lo) / rounding) * rounding,
                            round(float(hi) / rounding) * rounding, rec["id"]))
    conn.executemany("UPDATE listings SET predicted_price = ?, predicted_low = ?, predicted_high = ? "
                     "WHERE id = ?", updates)
    conn.commit()
    return len(updates)


def save(model: PriceModel, model_dir: Path) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    path = model_dir / f"price_model_{model.offer_type}.joblib"
    joblib.dump(model, path)
    return path


def load_all(model_dir: Path) -> dict[str, PriceModel]:
    models = {}
    for offer_type in OFFER_TYPES:
        path = model_dir / f"price_model_{offer_type}.joblib"
        if path.exists():
            try:
                model = joblib.load(path)
            except Exception as exc:  # incompatible pickle after an upgrade, etc.
                log.warning("Modell %s konnte nicht geladen werden: %s", path, exc)
                continue
            if getattr(model, "version", 0) == MODEL_VERSION:
                models[offer_type] = model
            else:
                log.info("Modell %s ist veraltet und wird neu trainiert.", path)
    return models


def train_all(conn: sqlite3.Connection, model_dir: Path) -> dict[str, PriceModel]:
    models = {}
    for offer_type in OFFER_TYPES:
        try:
            result = train(conn, offer_type)
        except Exception:  # a failed training must not take the whole app down
            log.exception("Training des %s-Modells fehlgeschlagen", offer_type)
            continue
        if result is None:
            continue
        model, oof = result
        save(model, model_dir)
        score_listings(conn, model, oof)
        models[offer_type] = model
    return models
