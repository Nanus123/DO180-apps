"""Listing search: filters -> SQL, result formatting."""

from __future__ import annotations

import sqlite3
import statistics
from dataclasses import dataclass, field

from . import db
from .enrichment import FEATURES, TRANSIT_TYPES
from .geo import CANTONS
from .sources.base import platform_label

SORTS = {
    "newest": "COALESCE(l.published_at, l.first_seen) DESC",
    "price_asc": "l.price ASC",
    "price_desc": "l.price DESC",
    "price_m2_asc": "CASE WHEN l.area_m2 > 0 THEN l.price / l.area_m2 END IS NULL, l.price / l.area_m2 ASC",
    "area_desc": "l.area_m2 IS NULL, l.area_m2 DESC",
    "deal": "l.predicted_price IS NULL, l.price / l.predicted_price ASC",
}


@dataclass
class Filters:
    offer_type: str = "rent"
    rooms_min: float | None = None
    rooms_max: float | None = None
    area_min: float | None = None
    area_max: float | None = None
    price_min: float | None = None
    price_max: float | None = None
    features: list[str] = field(default_factory=list)
    cantons: list[str] = field(default_factory=list)
    location: str | None = None
    radius_km: float | None = None
    lake_view: bool = False
    hide_swap: bool = True
    transit_max_m: int | None = None
    transit_types: list[str] = field(default_factory=list)
    travel_max_min: int | None = None
    sources: list[str] = field(default_factory=list)
    deal_only: bool = False
    sort: str = "newest"


def build_where(conn: sqlite3.Connection, f: Filters) -> tuple[str, list]:
    clauses = ["l.is_primary = 1", "l.offer_type = ?"]
    params: list = [f.offer_type]

    def rng(column: str, lo, hi):
        if lo is not None:
            clauses.append(f"{column} >= ?")
            params.append(lo)
        if hi is not None:
            clauses.append(f"{column} <= ?")
            params.append(hi)

    rng("l.rooms", f.rooms_min, f.rooms_max)
    rng("l.area_m2", f.area_min, f.area_max)
    rng("l.price", f.price_min, f.price_max)

    for feature in f.features:
        if feature in FEATURES:
            clauses.append("EXISTS (SELECT 1 FROM json_each(l.features) WHERE value = ?)")
            params.append(feature)

    cantons = [c.upper() for c in f.cantons if c.upper() in CANTONS]
    if cantons:
        clauses.append(f"l.canton IN ({','.join('?' * len(cantons))})")
        params.extend(cantons)

    if f.location:
        center = db.resolve_location(conn, f.location) if f.radius_km else None
        if center:
            clauses.append("dist_km(l.lat, l.lon, ?, ?) <= ?")
            params.extend([center["lat"], center["lon"], f.radius_km])
        else:
            term = f.location.strip()
            clauses.append("(l.city LIKE ? OR l.zip LIKE ?)")
            params.extend([f"%{term}%", f"{term}%"])

    if f.lake_view:
        clauses.append("l.lake_view = 1")
    if f.hide_swap:
        clauses.append("l.is_swap = 0")
    if f.transit_max_m is not None:
        clauses.append("l.transit_distance_m <= ?")
        params.append(f.transit_max_m)
    types = [t for t in f.transit_types if t in TRANSIT_TYPES]
    if types:
        clauses.append(f"EXISTS (SELECT 1 FROM json_each(l.transit_types) WHERE value IN ({','.join('?' * len(types))}))")
        params.extend(types)
    if f.travel_max_min is not None:
        clauses.append("l.travel_time_hub_min <= ?")
        params.append(f.travel_max_min)
    if f.sources:
        # A cross-posted apartment matches if any of its copies is on a selected platform.
        clauses.append(f"EXISTS (SELECT 1 FROM listings g WHERE g.group_id = l.group_id "
                       f"AND g.source IN ({','.join('?' * len(f.sources))}))")
        params.extend(f.sources)
    if f.deal_only:
        clauses.append("l.predicted_low IS NOT NULL AND l.price < l.predicted_low")
    return " AND ".join(clauses), params


def _deviation(row: dict) -> float | None:
    if row.get("predicted_price"):
        return round((row["price"] - row["predicted_price"]) / row["predicted_price"] * 100, 1)
    return None


def rating(price: float, low: float | None, high: float | None) -> str | None:
    """'good' below the 80 % price interval, 'high' above it, otherwise 'fair'."""
    if low is None or high is None:
        return None
    return "good" if price < low else "high" if price > high else "fair"


def format_listing(row: dict, also_on: list[dict] | None = None, full: bool = False) -> dict:
    description = row.get("description") or ""
    item = {
        "id": row["id"],
        "source": row["source"],
        "source_label": platform_label(row["source"]),
        "url": row.get("url"),
        "offer_type": row["offer_type"],
        "title": row.get("title"),
        "price": row["price"],
        "price_m2": round(row["price"] / row["area_m2"], 1) if row.get("area_m2") else None,
        "rooms": row.get("rooms"),
        "area_m2": row.get("area_m2"),
        "floor": row.get("floor"),
        "year_built": row.get("year_built"),
        "street": row.get("street"),
        "zip": row.get("zip"),
        "city": row.get("city"),
        "canton": row.get("canton"),
        "lat": row.get("lat"),
        "lon": row.get("lon"),
        "features": row.get("features") or [],
        "lake_view": bool(row.get("lake_view")),
        "is_swap": bool(row.get("is_swap")),
        "is_temporary": bool(row.get("is_temporary")),
        "transit": {
            "station": row.get("transit_station"),
            "distance_m": row.get("transit_distance_m"),
            "types": row.get("transit_types") or [],
            "travel_time_hub_min": row.get("travel_time_hub_min"),
            "hub": row.get("hub_name"),
        },
        "prediction": {
            "price": row.get("predicted_price"),
            "low": row.get("predicted_low"),
            "high": row.get("predicted_high"),
            "deviation_pct": _deviation(row),
            "rating": rating(row["price"], row.get("predicted_low"), row.get("predicted_high")),
        } if row.get("predicted_price") else None,
        "image_url": row.get("image_url"),
        "published_at": row.get("published_at") or row.get("first_seen"),
        "is_demo": bool(row.get("is_demo")),
        "also_on": also_on or [],
    }
    if full:
        item["description"] = description
    else:
        item["snippet"] = description[:220] + ("…" if len(description) > 220 else "")
    return item


def _also_on(conn: sqlite3.Connection, group_ids: list[str]) -> dict[str, list[dict]]:
    if not group_ids:
        return {}
    rows = conn.execute(
        f"SELECT group_id, source, url, price FROM listings WHERE is_primary = 0 "
        f"AND group_id IN ({','.join('?' * len(group_ids))}) ORDER BY price",
        group_ids,
    ).fetchall()
    result: dict[str, list[dict]] = {}
    for r in rows:
        result.setdefault(r["group_id"], []).append(
            {"source": r["source"], "source_label": platform_label(r["source"]), "url": r["url"],
             "price": r["price"]})
    return result


def search(conn: sqlite3.Connection, f: Filters, page: int = 1, page_size: int = 24) -> dict:
    where, params = build_where(conn, f)
    order = SORTS.get(f.sort, SORTS["newest"])
    stats_rows = conn.execute(
        f"SELECT l.price, l.area_m2, l.predicted_low FROM listings l WHERE {where}", params
    ).fetchall()
    total = len(stats_rows)
    offset = (max(page, 1) - 1) * page_size
    rows = [db.row_to_dict(r) for r in conn.execute(
        f"SELECT l.* FROM listings l WHERE {where} ORDER BY {order}, l.id LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()]
    also = _also_on(conn, [r["group_id"] for r in rows if r.get("group_id")])

    prices = [r["price"] for r in stats_rows]
    ppm = [r["price"] / r["area_m2"] for r in stats_rows if r["area_m2"]]
    scored = [r for r in stats_rows if r["predicted_low"] is not None]
    stats = {
        "median_price": statistics.median(prices) if prices else None,
        "median_price_m2": round(statistics.median(ppm), 1) if ppm else None,
        "below_market_pct": round(100 * sum(1 for r in scored if r["price"] < r["predicted_low"]) / len(scored), 1)
        if scored else None,
    }
    return {
        "total": total, "page": page, "page_size": page_size, "stats": stats,
        "items": [format_listing(r, also.get(r.get("group_id"))) for r in rows],
    }


def map_points(conn: sqlite3.Connection, f: Filters, limit: int = 3000) -> list[dict]:
    where, params = build_where(conn, f)
    rows = conn.execute(
        f"SELECT l.id, l.lat, l.lon, l.price, l.rooms, l.area_m2, l.city, l.predicted_price, l.predicted_low, "
        f"l.predicted_high, l.coords_approx "
        f"FROM listings l WHERE {where} AND l.lat IS NOT NULL LIMIT ?",
        [*params, limit],
    ).fetchall()
    return [{
        "id": r["id"], "lat": r["lat"], "lon": r["lon"], "price": r["price"], "rooms": r["rooms"],
        "area_m2": r["area_m2"], "city": r["city"], "approx": bool(r["coords_approx"]),
        "deviation_pct": round((r["price"] - r["predicted_price"]) / r["predicted_price"] * 100, 1)
        if r["predicted_price"] else None,
        "rating": rating(r["price"], r["predicted_low"], r["predicted_high"]),
    } for r in rows]


def get_listing(conn: sqlite3.Connection, listing_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM listings WHERE id = ?", (listing_id,)).fetchone()
    if not row:
        return None
    data = db.row_to_dict(row)
    members = conn.execute(
        "SELECT source, url, price FROM listings WHERE group_id = ? AND id != ? ORDER BY price",
        (data.get("group_id"), listing_id),
    ).fetchall()
    also = [{"source": m["source"], "source_label": platform_label(m["source"]), "url": m["url"],
             "price": m["price"]} for m in members]
    return format_listing(data, also, full=True)


def comparables(conn: sqlite3.Connection, offer_type: str, rooms: float, area: float,
                lat: float, lon: float, limit: int = 6) -> list[dict]:
    rows = conn.execute(
        """SELECT l.*, dist_km(l.lat, l.lon, ?, ?) AS d FROM listings l
           WHERE l.offer_type = ? AND l.is_primary = 1 AND l.is_swap = 0
             AND l.rooms BETWEEN ? AND ? AND l.area_m2 BETWEEN ? AND ? AND l.lat IS NOT NULL
           ORDER BY d LIMIT ?""",
        (lat, lon, offer_type, rooms - 0.5, rooms + 0.5, area * 0.8, area * 1.2, limit),
    ).fetchall()
    result = []
    for r in rows:
        item = format_listing(db.row_to_dict(r))
        item["distance_km"] = round(r["d"], 1) if r["d"] is not None else None
        result.append(item)
    return result


def facet_counts(conn: sqlite3.Connection, offer_type: str) -> dict:
    sources = conn.execute(
        "SELECT source, COUNT(*) AS n FROM listings WHERE offer_type = ? GROUP BY source ORDER BY n DESC",
        (offer_type,),
    ).fetchall()
    cantons = conn.execute(
        "SELECT canton, COUNT(*) AS n FROM listings WHERE offer_type = ? AND is_primary = 1 "
        "AND canton IS NOT NULL GROUP BY canton ORDER BY canton", (offer_type,),
    ).fetchall()
    bounds = conn.execute(
        "SELECT MIN(price), MAX(price), MIN(area_m2), MAX(area_m2), SUM(is_swap), "
        "SUM(CASE WHEN transit_distance_m IS NOT NULL THEN 1 ELSE 0 END), COUNT(*) "
        "FROM listings WHERE offer_type = ? AND is_primary = 1", (offer_type,),
    ).fetchone()
    return {
        "sources": [{"name": r["source"], "label": platform_label(r["source"]), "count": r["n"]} for r in sources],
        "cantons": [{"code": r["canton"], "name": CANTONS[r["canton"]], "count": r["n"]} for r in cantons
                    if r["canton"] in CANTONS],
        "price_range": [bounds[0], bounds[1]],
        "area_range": [bounds[2], bounds[3]],
        "swap_count": bounds[4] or 0,
        "transit_coverage": round((bounds[5] or 0) / bounds[6], 3) if bounds[6] else 0,
        "total": bounds[6],
    }


def parse_list(value: str | None) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in value.split(",") if v.strip()]

