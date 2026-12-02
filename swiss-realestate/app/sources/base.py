"""Common data model every source adapter produces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, field

PLATFORM_LABELS: dict[str, str] = {
    "homegate": "Homegate",
    "immoscout24": "ImmoScout24",
    "comparis": "Comparis",
    "newhome": "Newhome",
    "flatfox": "Flatfox",
}


def platform_label(name: str) -> str:
    return PLATFORM_LABELS.get(name, name.capitalize())


@dataclass
class RawListing:
    """A listing as delivered by a platform, before enrichment.

    `price` is the gross monthly rent (offer_type "rent") or the purchase price
    (offer_type "buy"), in CHF.
    """

    source: str
    source_id: str
    offer_type: str = "rent"
    title: str = ""
    description: str = ""
    price: float | None = None
    rooms: float | None = None
    area_m2: float | None = None
    floor: int | None = None
    year_built: int | None = None
    street: str | None = None
    zip: str | None = None
    city: str | None = None
    canton: str | None = None
    lat: float | None = None
    lon: float | None = None
    # Platform-specific structured feature tags ("balcony", "lift", ...).
    attributes: list[str] = field(default_factory=list)
    url: str | None = None
    image_url: str | None = None
    is_temporary: bool = False
    # Explicit swap flag when the platform provides one; otherwise detected from text.
    is_swap: bool | None = None
    published_at: str | None = None
    # Pre-computed public-transport info (keys: station, distance_m, types, travel_time_hub_min, hub).
    transit: dict | None = None
    is_demo: bool = False


class SourceAdapter(ABC):
    """A data source. `fetch` yields RawListing objects (or None for skipped records)."""

    name: str = "source"

    @abstractmethod
    def fetch(self) -> Iterable[RawListing | None]:
        raise NotImplementedError

    def platform_of(self, raw: RawListing) -> str:
        return raw.source
