"""SQLite storage."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from . import geo

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    url TEXT,
    offer_type TEXT NOT NULL,
    title TEXT,
    description TEXT,
    price REAL NOT NULL,
    rooms REAL,
    area_m2 REAL,
    floor INTEGER,
    year_built INTEGER,
    street TEXT,
    zip TEXT,
    city TEXT,
    canton TEXT,
    lat REAL,
    lon REAL,
    coords_approx INTEGER NOT NULL DEFAULT 0,
    features TEXT NOT NULL DEFAULT '[]',
    lake_view INTEGER NOT NULL DEFAULT 0,
    is_swap INTEGER NOT NULL DEFAULT 0,
    is_temporary INTEGER NOT NULL DEFAULT 0,
    transit_station TEXT,
    transit_distance_m INTEGER,
    transit_types TEXT NOT NULL DEFAULT '[]',
    travel_time_hub_min INTEGER,
    hub_name TEXT,
    image_url TEXT,
    group_id TEXT,
    is_primary INTEGER NOT NULL DEFAULT 1,
    predicted_price REAL,
    predicted_low REAL,
    predicted_high REAL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    published_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_listings_offer ON listings (offer_type, is_primary);
CREATE INDEX IF NOT EXISTS idx_listings_group ON listings (group_id);
CREATE INDEX IF NOT EXISTS idx_listings_source ON listings (source, last_seen);
CREATE INDEX IF NOT EXISTS idx_listings_canton ON listings (canton);

CREATE TABLE IF NOT EXISTS transit_cache (
    key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    stats TEXT
);
"""

LISTING_COLUMNS = [
    "id", "source", "source_id", "url", "offer_type", "title", "description", "price", "rooms",
    "area_m2", "floor", "year_built", "street", "zip", "city", "canton", "lat", "lon",
    "coords_approx", "features", "lake_view", "is_swap", "is_temporary", "transit_station",
    "transit_distance_m", "transit_types", "travel_time_hub_min", "hub_name", "image_url",
    "is_demo", "published_at", "first_seen", "last_seen",
]
_UPDATE_ON_CONFLICT = [c for c in LISTING_COLUMNS if c not in ("id", "first_seen")]


def _dist_km(lat1, lon1, lat2, lon2):
    if None in (lat1, lon1, lat2, lon2):
        return None
    return geo.haversine_km(lat1, lon1, lat2, lon2)


def connect(path: Path | str) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.create_function("dist_km", 4, _dist_km, deterministic=True)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def upsert_listings(conn: sqlite3.Connection, rows: list[dict]) -> int:
    if not rows:
        return 0
    cols = ", ".join(LISTING_COLUMNS)
    placeholders = ", ".join(f":{c}" for c in LISTING_COLUMNS)
    updates = ", ".join(f"{c}=excluded.{c}" for c in _UPDATE_ON_CONFLICT)
    sql = f"INSERT INTO listings ({cols}) VALUES ({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}"
    conn.executemany(sql, rows)
    conn.commit()
    return len(rows)


def count_listings(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0]


def row_to_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    for key in ("features", "transit_types"):
        if key in data and isinstance(data[key], str):
            data[key] = json.loads(data[key])
    return data


def list_locations(conn: sqlite3.Connection) -> list[dict]:
    """Distinct towns in the database with their centre and canton, plus reference towns."""
    rows = conn.execute(
        """SELECT city, MAX(canton) AS canton, AVG(lat) AS lat, AVG(lon) AS lon, COUNT(*) AS n,
                  MIN(zip) AS zip
           FROM listings WHERE city IS NOT NULL AND lat IS NOT NULL
           GROUP BY city ORDER BY n DESC"""
    ).fetchall()
    seen = set()
    result = []
    for r in rows:
        seen.add(geo.fold(r["city"]))
        result.append({"name": r["city"], "canton": r["canton"], "lat": r["lat"], "lon": r["lon"],
                       "zip": r["zip"], "listings": r["n"]})
    for town in geo.TOWNS:
        if geo.fold(town.name) not in seen:
            result.append({"name": town.name, "canton": town.canton, "lat": town.lat, "lon": town.lon,
                           "zip": town.zip, "listings": 0})
    return result


def resolve_location(conn: sqlite3.Connection, query: str) -> dict | None:
    """Find the centre of a town (by name or postcode) from listings or the reference table."""
    q = (query or "").strip()
    if not q:
        return None
    if q.isdigit():
        row = conn.execute(
            "SELECT MAX(city) AS city, MAX(canton) AS canton, AVG(lat) AS lat, AVG(lon) AS lon "
            "FROM listings WHERE zip = ? AND lat IS NOT NULL", (q,)
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT MAX(city) AS city, MAX(canton) AS canton, AVG(lat) AS lat, AVG(lon) AS lon "
            "FROM listings WHERE lower(city) = lower(?) AND lat IS NOT NULL", (q,)
        ).fetchone()
    if row and row["lat"] is not None:
        return {"city": row["city"], "canton": row["canton"], "lat": row["lat"], "lon": row["lon"]}
    town = geo.find_town(q)
    if town:
        return {"city": town.name, "canton": town.canton, "lat": town.lat, "lon": town.lon}
    return None
