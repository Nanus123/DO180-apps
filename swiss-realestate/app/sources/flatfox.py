"""Flatfox adapter, using Flatfox's public listing API.

Flatfox publishes its active listings at /api/v1/public-listing/ (paginated,
JSON). Field names below follow that API; parsing is defensive because the
payload is not formally versioned. Respect Flatfox's terms of use and keep the
request rate low (REQUEST_DELAY_S).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator

import httpx

from .base import RawListing, SourceAdapter

log = logging.getLogger(__name__)

BASE_URL = "https://flatfox.ch"
_RESIDENTIAL = {"APARTMENT", "HOUSE", "SHARED", ""}


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class FlatfoxSource(SourceAdapter):
    name = "flatfox"

    def __init__(self, max_pages: int = 20, page_size: int = 100, delay_s: float = 1.0,
                 client: httpx.Client | None = None, extra_params: dict | None = None):
        self.extra_params = extra_params or {}
        self.max_pages = max_pages
        self.page_size = page_size
        self.delay_s = delay_s
        self.client = client

    def fetch(self) -> Iterator[RawListing | None]:
        client = self.client or httpx.Client(timeout=30, headers={"User-Agent": "Wohnkompass/1.0"})
        try:
            url = f"{BASE_URL}/api/v1/public-listing/"
            params = {"limit": self.page_size, **self.extra_params}
            for page in range(self.max_pages):
                resp = client.get(url, params=params)
                resp.raise_for_status()
                data = resp.json()
                results = data.get("results", [])
                log.info("Flatfox Seite %d: %d Inserate", page + 1, len(results))
                for item in results:
                    yield self.parse(item)
                # Follow the API's own "next" link: the server may cap the page size.
                url, params = data.get("next"), None
                if not url:
                    break
                if url.startswith("/"):
                    url = BASE_URL + url
                time.sleep(self.delay_s)
        finally:
            if self.client is None:
                client.close()

    @staticmethod
    def parse(item: dict) -> RawListing | None:
        category = str(item.get("object_category") or "").upper()
        if category not in _RESIDENTIAL:
            return None  # parking spaces, commercial, …
        if item.get("status") not in (None, "act"):
            return None  # not an active listing
        offer = str(item.get("offer_type") or "RENT").upper()
        offer_type = "buy" if offer in {"SALE", "BUY"} else "rent"
        if offer_type == "rent":
            net, charges = _num(item.get("rent_net")), _num(item.get("rent_charges"))
            price = (_num(item.get("rent_gross"))
                     or (net + charges if net and charges else None)
                     or _num(item.get("price_display")) or net)
        else:
            price = _num(item.get("price_display")) or _num(item.get("rent_gross"))

        attributes = []
        if item.get("is_furnished"):
            attributes.append("furnished")
        for attr in item.get("attributes") or []:
            attributes.append(attr.get("name") if isinstance(attr, dict) else str(attr))

        url = item.get("url") or item.get("short_url")
        if url and url.startswith("/"):
            url = BASE_URL + url

        # `cover_image` is only an image id in the public API; no image URL is derived from it.
        image = None

        description = "\n".join(
            str(item.get(k)) for k in ("description_title", "description") if item.get(k)
        )
        return RawListing(
            source="flatfox",
            source_id=str(item.get("pk") or item.get("slug")),
            offer_type=offer_type,
            title=item.get("public_title") or item.get("short_title") or item.get("pitch_title") or "",
            description=description,
            price=price,
            rooms=_num(item.get("number_of_rooms")),
            area_m2=_num(item.get("surface_living")) or _num(item.get("space_display")),
            floor=item.get("floor"),
            year_built=item.get("year_built"),
            street=item.get("street"),
            zip=str(item.get("zipcode")) if item.get("zipcode") else None,
            city=item.get("city"),
            lat=_num(item.get("latitude")),
            lon=_num(item.get("longitude")),
            attributes=[a for a in attributes if a],
            url=url,
            image_url=image if isinstance(image, str) else None,
            is_temporary=bool(item.get("is_temporary")),
            # Flatfox flags swaps itself; otherwise fall back to text detection.
            is_swap=True if item.get("is_swap") else None,
            published_at=item.get("published") or item.get("created"),
        )


def _diagnose(pages: int = 5) -> None:
    """`python -m app.sources.flatfox [pages] [key=value ...]`: show why listings are kept or dropped.

    Extra key=value arguments are sent as query parameters, to test whether the API filters on them.
    """
    import sys
    from collections import Counter

    args = sys.argv[1:]
    pages = int(args[0]) if args and args[0].isdigit() else pages
    extra = dict(a.split("=", 1) for a in args if "=" in a)
    counts: dict[str, Counter] = {k: Counter() for k in
                                  ("object_category", "status", "offer_type", "reserved", "price", "parsed")}
    created: list[str] = []
    with httpx.Client(timeout=30, headers={"User-Agent": "Wohnkompass/1.0"}) as client:
        url, params = f"{BASE_URL}/api/v1/public-listing/", {"limit": 100, **extra}
        for _ in range(pages):
            data = client.get(url, params=params).raise_for_status().json()
            for item in data["results"]:
                for key in ("object_category", "status", "offer_type", "reserved"):
                    counts[key][str(item.get(key))] += 1
                raw = FlatfoxSource.parse(item)
                counts["parsed"]["ok" if raw else "dropped by parse()"] += 1
                if raw:
                    counts["price"]["has price" if raw.price else "NO price"] += 1
                created.append(str(item.get("created"))[:4])
            url, params = data.get("next"), None
            if not url:
                break
    for key, counter in counts.items():
        print(f"{key}: {dict(counter)}")
    print("created (year):", dict(Counter(created)))


if __name__ == "__main__":
    _diagnose()
