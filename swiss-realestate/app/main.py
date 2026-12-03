"""FastAPI application: REST API + static frontend."""

from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import db, ingest, search
from .config import BASE_DIR, Settings
from .enrichment import FEATURES, TRANSIT_TYPES
from .geo import CANTONS
from .ml import price_model

log = logging.getLogger(__name__)
STATIC_DIR = BASE_DIR / "static"


class PredictRequest(BaseModel):
    offer_type: Literal["rent", "buy"] = "rent"
    rooms: float = Field(gt=0, le=25)
    area_m2: float = Field(gt=8, le=2000)
    location: str = Field(min_length=1, max_length=100, description="Ort oder PLZ")
    floor: int | None = Field(default=None, ge=-2, le=60)
    year_built: int | None = Field(default=None, ge=1200, le=2100)
    features: list[str] = []
    lake_view: bool = False
    transit_distance_m: int | None = Field(default=None, ge=0, le=20000)
    transit_types: list[str] = []
    travel_time_hub_min: int | None = Field(default=None, ge=0, le=300)
    is_temporary: bool = False


class RefreshRequest(BaseModel):
    sources: list[str] | None = None
    transit: bool | None = None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    refresh_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = db.connect(settings.database_path)
        db.init_db(conn)
        app.state.models = price_model.load_all(settings.model_dir)
        if settings.auto_seed and db.count_listings(conn) == 0:
            log.info("Leere Datenbank – importiere Quellen %s und trainiere das Modell …", settings.sources)
            _, app.state.models = ingest.refresh(conn, settings)
        elif not app.state.models and db.count_listings(conn) > 0:
            app.state.models = price_model.train_all(conn, settings.model_dir)
        conn.close()
        yield

    app = FastAPI(title="Wohnkompass Schweiz", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.models = {}

    def get_conn():
        conn = db.connect(settings.database_path)
        try:
            yield conn
        finally:
            conn.close()

    def filters_from_query(
        offer_type: Literal["rent", "buy"] = "rent",
        rooms_min: float | None = None, rooms_max: float | None = None,
        area_min: float | None = None, area_max: float | None = None,
        price_min: float | None = None, price_max: float | None = None,
        features: str | None = Query(None, description="Kommagetrennt, alle müssen zutreffen"),
        cantons: str | None = None,
        location: str | None = Query(None, max_length=100),
        radius_km: float | None = Query(None, gt=0, le=200),
        lake_view: bool = False,
        hide_swap: bool = True,
        transit_max_m: int | None = Query(None, gt=0),
        transit_types: str | None = None,
        travel_max_min: int | None = Query(None, gt=0),
        sources: str | None = None,
        deal_only: bool = False,
        sort: str = "newest",
    ) -> search.Filters:
        return search.Filters(
            offer_type=offer_type, rooms_min=rooms_min, rooms_max=rooms_max, area_min=area_min,
            area_max=area_max, price_min=price_min, price_max=price_max,
            features=search.parse_list(features), cantons=search.parse_list(cantons),
            location=location.strip() if location and location.strip() else None, radius_km=radius_km,
            lake_view=lake_view, hide_swap=hide_swap, transit_max_m=transit_max_m,
            transit_types=search.parse_list(transit_types), travel_max_min=travel_max_min,
            sources=search.parse_list(sources), deal_only=deal_only,
            sort=sort if sort in search.SORTS else "newest",
        )

    @app.get("/api/listings")
    def list_listings(f: search.Filters = Depends(filters_from_query), page: int = Query(1, ge=1),
                      page_size: int = Query(24, ge=1, le=100), conn=Depends(get_conn)):
        return search.search(conn, f, page, page_size)

    @app.get("/api/map")
    def map_points(f: search.Filters = Depends(filters_from_query), conn=Depends(get_conn)):
        return {"points": search.map_points(conn, f)}

    @app.get("/api/listings/{listing_id:path}")
    def get_listing(listing_id: str, conn=Depends(get_conn)):
        item = search.get_listing(conn, listing_id)
        if not item:
            raise HTTPException(404, "Inserat nicht gefunden")
        return item

    @app.get("/api/meta")
    def meta(offer_type: Literal["rent", "buy"] = "rent", conn=Depends(get_conn)):
        demo = conn.execute("SELECT COUNT(*) FROM listings WHERE is_demo = 1").fetchone()[0]
        last_run = conn.execute("SELECT finished_at FROM ingest_runs ORDER BY id DESC LIMIT 1").fetchone()
        return {
            "features": [{"key": k, "label": v} for k, v in FEATURES.items()],
            "transit_types": [{"key": k, "label": v} for k, v in TRANSIT_TYPES.items()],
            "cantons_all": [{"code": k, "name": v} for k, v in sorted(CANTONS.items())],
            "sorts": list(search.SORTS),
            "demo_mode": demo > 0,
            "last_refresh": last_run[0] if last_run else None,
            "models": {k: m.metrics for k, m in app.state.models.items()},
            "refresh_protected": bool(settings.admin_token),
            **search.facet_counts(conn, offer_type),
        }

    @app.get("/api/locations")
    def locations(conn=Depends(get_conn)):
        return {"locations": db.list_locations(conn)}

    @app.post("/api/predict")
    def predict(req: PredictRequest, conn=Depends(get_conn)):
        model = app.state.models.get(req.offer_type)
        if model is None:
            raise HTTPException(503, "Für diesen Angebotstyp ist noch kein Modell trainiert.")
        place = db.resolve_location(conn, req.location)
        if place is None:
            raise HTTPException(422, f"Ort «{req.location}» ist unbekannt. Bitte Ort oder PLZ aus der Liste wählen.")
        record = {
            "rooms": req.rooms, "area_m2": req.area_m2, "floor": req.floor, "year_built": req.year_built,
            "lat": place["lat"], "lon": place["lon"], "canton": place["canton"], "city": place["city"],
            "features": [f for f in req.features if f in FEATURES], "lake_view": req.lake_view,
            "transit_distance_m": req.transit_distance_m,
            "transit_types": [t for t in req.transit_types if t in TRANSIT_TYPES],
            "travel_time_hub_min": req.travel_time_hub_min, "is_temporary": req.is_temporary,
        }
        warning = model.warning(record)
        mid, low, high = (float(v[0]) for v in model.predict([record]))
        rounding = 10 if req.offer_type == "rent" else 1000
        r = lambda v: round(v / rounding) * rounding  # noqa: E731
        return {
            "price": r(mid), "low": r(low), "high": r(high),
            "price_m2": round(mid / req.area_m2, 1),
            "warning": warning,
            "location": place,
            "model": {"mae_chf": model.metrics.get("mae_chf"), "mape_pct": model.metrics.get("mape_pct"),
                      "n_samples": model.metrics.get("n_samples"), "trained_at": model.trained_at},
            "comparables": search.comparables(conn, req.offer_type, req.rooms, req.area_m2,
                                              place["lat"], place["lon"]),
        }

    @app.get("/api/model")
    def model_info():
        return {"models": {k: m.summary() for k, m in app.state.models.items()}}

    @app.post("/api/admin/refresh")
    def refresh(body: RefreshRequest | None = None, x_admin_token: str | None = Header(None),
                conn=Depends(get_conn)):
        if settings.admin_token and x_admin_token != settings.admin_token:
            raise HTTPException(403, "Ungültiges Admin-Token")
        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(409, "Eine Aktualisierung läuft bereits.")
        try:
            body = body or RefreshRequest()
            stats, models = ingest.refresh(conn, settings, body.sources, body.transit)
            if models:
                app.state.models = models
            return stats
        finally:
            refresh_lock.release()

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "models": list(app.state.models)}

    @app.get("/", include_in_schema=False)
    def index(request: Request):
        return FileResponse(STATIC_DIR / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


app = create_app()
