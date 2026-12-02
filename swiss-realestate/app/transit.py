"""Public-transport enrichment via the open Swiss transport API (transport.opendata.ch).

For each listing with coordinates we look up nearby stops (distance, means of
transport) and the travel time from the nearest stop to the closest regional
centre. Results are cached in SQLite; coordinates are rounded to ~100 m.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from datetime import datetime, timezone

import httpx

from . import geo

log = logging.getLogger(__name__)

API = "https://transport.opendata.ch/v1"
_ICON_TO_TYPE = {"train": "train", "tram": "tram", "bus": "bus", "ship": "ship",
                 "cableway": "cableway", "funicular": "cableway", "metro": "tram"}


def _parse_duration(value: str | None) -> int | None:
    """'00d00:23:00' -> 23 (minutes)."""
    if not value:
        return None
    m = re.match(r"(\d+)d(\d+):(\d+):(\d+)", value)
    if not m:
        return None
    days, hours, minutes, _ = (int(x) for x in m.groups())
    return days * 1440 + hours * 60 + minutes


class TransitClient:
    def __init__(self, conn: sqlite3.Connection, delay_s: float = 0.3, timeout: float = 15.0):
        self.conn = conn
        self.delay_s = delay_s
        self.http = httpx.Client(timeout=timeout, headers={"User-Agent": "Wohnkompass/1.0"})

    def close(self) -> None:
        self.http.close()

    def _cached_get(self, key: str, path: str, params: dict) -> dict | None:
        row = self.conn.execute("SELECT payload FROM transit_cache WHERE key = ?", (key,)).fetchone()
        if row:
            return json.loads(row["payload"])
        try:
            resp = self.http.get(f"{API}/{path}", params=params)
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("transport API request failed (%s): %s", path, exc)
            return None
        finally:
            time.sleep(self.delay_s)
        self.conn.execute(
            "INSERT OR REPLACE INTO transit_cache (key, payload, fetched_at) VALUES (?, ?, ?)",
            (key, json.dumps(payload), datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return payload

    def nearby_stops(self, lat: float, lon: float) -> list[dict]:
        lat_r, lon_r = round(lat, 3), round(lon, 3)
        # Note: this API uses x = latitude, y = longitude.
        payload = self._cached_get(f"loc:{lat_r}:{lon_r}", "locations",
                                   {"x": lat_r, "y": lon_r, "type": "station"})
        stops = []
        for st in (payload or {}).get("stations", []) or []:
            if st.get("distance") is None or not st.get("name"):
                continue
            stops.append({"id": st.get("id"), "name": st["name"], "distance_m": int(st["distance"]),
                          "type": _ICON_TO_TYPE.get(st.get("icon") or "", "bus")})
        return sorted(stops, key=lambda s: s["distance_m"])

    def travel_time(self, from_station: str, to_station: str) -> int | None:
        if geo.fold(from_station) == geo.fold(to_station):
            return 0
        payload = self._cached_get(f"con:{from_station}:{to_station}", "connections",
                                   {"from": from_station, "to": to_station, "limit": 3})
        durations = [_parse_duration(c.get("duration")) for c in (payload or {}).get("connections", []) or []]
        durations = [d for d in durations if d is not None]
        return min(durations) if durations else None

    def enrich(self, row: dict) -> bool:
        """Fill the transit columns of a listing row in place. Returns True on success."""
        if row.get("lat") is None or row.get("lon") is None or row.get("coords_approx"):
            return False
        stops = self.nearby_stops(row["lat"], row["lon"])
        if not stops:
            return False
        nearest = stops[0]
        radius = max(500, nearest["distance_m"] + 200)
        types = sorted({s["type"] for s in stops if s["distance_m"] <= radius})
        hub = geo.nearest_hub(row["lat"], row["lon"])
        row["transit_station"] = nearest["name"]
        row["transit_distance_m"] = nearest["distance_m"]
        row["transit_types"] = json.dumps(types)
        row["hub_name"] = geo.HUB_STATIONS[hub.name]
        row["travel_time_hub_min"] = self.travel_time(nearest["name"], geo.HUB_STATIONS[hub.name])
        return True
