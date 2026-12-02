"""Generic feed adapter for licensed data feeds (Homegate, ImmoScout24, Comparis, Newhome, …).

The large Swiss portals do not offer an open API and their terms of use forbid
automated scraping. Data access goes through partner / data-licensing
agreements, which typically deliver a JSON or CSV export. This adapter reads
such a feed from an HTTPS URL or a local file and maps its fields onto the
canonical RawListing schema.

Configuration per platform (NAME = HOMEGATE, IMMOSCOUT24, COMPARIS, NEWHOME, …):

    FEED_<NAME>_URL           https://… or a local path (required)
    FEED_<NAME>_TOKEN         sent as "Authorization: Bearer <token>" (optional)
    FEED_<NAME>_FORMAT        json (default) | csv
    FEED_<NAME>_RECORDS_PATH  dotted path to the record list in a JSON document, e.g. "data.items"
    FEED_<NAME>_MAPPING       JSON object (or path to a JSON file) mapping canonical field
                              names to dotted source paths, e.g. {"price": "prices.rent.gross"}

Fields not listed in the mapping are read under their canonical name; see
examples/feed-example.json for the canonical format.
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections.abc import Iterator
from pathlib import Path

import httpx

from .base import RawListing, SourceAdapter

CANONICAL_FIELDS = [
    "source_id", "offer_type", "title", "description", "price", "rooms", "area_m2", "floor",
    "year_built", "street", "zip", "city", "canton", "lat", "lon", "attributes", "url",
    "image_url", "is_temporary", "is_swap", "published_at",
]


def _get_path(record, path: str):
    current = record
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return None
    return current


def _to_bool(value) -> bool | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "ja", "oui", "si"}


class FeedSource(SourceAdapter):
    def __init__(self, name: str, url: str, token: str | None = None, fmt: str = "json",
                 records_path: str | None = None, mapping: dict | None = None):
        self.name = name
        self.url = url
        self.token = token
        self.fmt = fmt.lower()
        self.records_path = records_path
        self.mapping = mapping or {}

    @classmethod
    def from_env(cls, name: str) -> "FeedSource | None":
        prefix = f"FEED_{name.upper()}_"
        url = os.getenv(prefix + "URL")
        if not url:
            return None
        mapping_raw = os.getenv(prefix + "MAPPING", "").strip()
        mapping = {}
        if mapping_raw:
            mapping = json.loads(Path(mapping_raw).read_text() if not mapping_raw.startswith("{") else mapping_raw)
        return cls(name=name, url=url, token=os.getenv(prefix + "TOKEN"),
                   fmt=os.getenv(prefix + "FORMAT", "json"),
                   records_path=os.getenv(prefix + "RECORDS_PATH"), mapping=mapping)

    def _load(self) -> str:
        if self.url.startswith(("http://", "https://")):
            headers = {"User-Agent": "Wohnkompass/1.0"}
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            resp = httpx.get(self.url, headers=headers, timeout=60, follow_redirects=True)
            resp.raise_for_status()
            return resp.text
        return Path(self.url).read_text(encoding="utf-8")

    def _records(self) -> list:
        content = self._load()
        if self.fmt == "csv":
            return list(csv.DictReader(io.StringIO(content)))
        data = json.loads(content)
        if self.records_path:
            data = _get_path(data, self.records_path)
        if isinstance(data, dict):
            data = data.get("results") or data.get("listings") or data.get("items") or []
        return list(data or [])

    def fetch(self) -> Iterator[RawListing | None]:
        for record in self._records():
            yield self.parse(record)

    def parse(self, record: dict) -> RawListing | None:
        values = {f: _get_path(record, self.mapping.get(f, f)) for f in CANONICAL_FIELDS}
        if not values["source_id"]:
            return None
        attributes = values["attributes"] or []
        if isinstance(attributes, str):
            attributes = [a.strip() for a in attributes.replace(";", ",").split(",") if a.strip()]
        return RawListing(
            source=self.name,
            source_id=str(values["source_id"]),
            offer_type=str(values["offer_type"] or "rent"),
            title=str(values["title"] or ""),
            description=str(values["description"] or ""),
            price=values["price"],
            rooms=values["rooms"],
            area_m2=values["area_m2"],
            floor=values["floor"],
            year_built=values["year_built"],
            street=values["street"],
            zip=str(values["zip"]) if values["zip"] else None,
            city=values["city"],
            canton=values["canton"],
            lat=values["lat"],
            lon=values["lon"],
            attributes=[str(a) for a in attributes],
            url=values["url"],
            image_url=values["image_url"],
            is_temporary=bool(_to_bool(values["is_temporary"])),
            is_swap=_to_bool(values["is_swap"]),
            published_at=values["published_at"],
        )
