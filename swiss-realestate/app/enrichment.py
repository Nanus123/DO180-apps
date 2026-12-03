"""Normalisation and enrichment of raw listings.

Detects swap apartments (Tauschwohnungen), lake view and amenities from the
listing text in German, French, Italian and English, and merges them with the
platform's structured attributes.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from . import geo
from .sources.base import RawListing

# Canonical amenity keys and their UI labels.
FEATURES: dict[str, str] = {
    "balkon": "Balkon",
    "terrasse": "Terrasse",
    "garten": "Gartensitzplatz",
    "lift": "Lift",
    "parkplatz": "Parkplatz",
    "waschturm": "Waschturm",
    "geschirrspueler": "Geschirrspüler",
    "haustiere": "Haustiere",
    "rollstuhlgaengig": "Rollstuhlgängig",
    "cheminee": "Cheminée",
    "minergie": "Minergie",
    "neubau": "Neubau",
    "moebliert": "Möbliert",
}

TRANSIT_TYPES: dict[str, str] = {
    "train": "Zug", "tram": "Tram / Metro", "bus": "Bus", "ship": "Schiff", "cableway": "Bergbahn",
}

_FEATURE_PATTERNS: dict[str, list[str]] = {
    "balkon": [r"balkon", r"\bbalcon", r"balcone", r"loggia", r"balcony"],
    "terrasse": [r"terrass", r"terrazza", r"terrace"],
    "garten": [r"(?<!kinder)garten(?!str|weg|gasse)", r"sitzplatz", r"jardin", r"giardino", r"\bgarden"],
    "lift": [r"\blift\b", r"aufzug", r"ascenseur", r"ascensore", r"elevator", r"fahrstuhl"],
    "parkplatz": [r"parkpl", r"garage", r"einstellhalle", r"abstellplatz", r"place de parc",
                  r"\bparking", r"posteggio", r"autorimessa"],
    "waschturm": [r"waschturm", r"eigene waschmaschine", r"waschmaschine[^.]{0,30}(tumbler|wohnung)",
                  r"lave-linge", r"lavatrice", r"washing machine"],
    "geschirrspueler": [r"geschirrsp(ü|ue)ler", r"abwaschmaschine", r"lave-vaisselle",
                        r"lavastoviglie", r"dishwasher"],
    "haustiere": [r"haustiere[^.]{0,25}\b(erlaubt|willkommen|gestattet)", r"haustierfreundlich",
                  r"animaux (admis|acceptés|bienvenus)", r"animali (ammessi|benvenuti)", r"pets allowed"],
    "rollstuhlgaengig": [r"rollstuhlg(ä|ae)ngig", r"hindernisfrei", r"barrierefrei", r"fauteuil roulant",
                         r"senza barriere", r"wheelchair"],
    "cheminee": [r"chemin(é|e)e", r"\bkamin\b", r"schwedenofen", r"\bcamino\b", r"fireplace"],
    "minergie": [r"minergie"],
    "neubau": [r"neubau", r"erstbezug", r"(appartement|logement|immeuble) neuf", r"premier occupant",
               r"nuova costruzione", r"primo inquilino", r"new build"],
    "moebliert": [r"(?<!un)m(ö|oe)bliert", r"(?<!non )meublé", r"(?<!non )arredato", r"ammobiliato",
                  r"(?<!un)furnished"],
}
_FEATURE_NEGATIONS: dict[str, list[str]] = {
    "haustiere": [r"keine haustiere", r"haustiere[^.]{0,25}nicht (erlaubt|gestattet)",
                  r"animaux non admis", r"pas d'animaux", r"animali non ammessi", r"no pets"],
    "lift": [r"(kein|ohne) lift", r"sans ascenseur", r"senza ascensore"],
}

# Structured attribute tags as used by different platforms -> canonical feature.
_ATTRIBUTE_MAP: dict[str, str] = {
    "balcony": "balkon", "balkon": "balkon", "loggia": "balkon", "balconygarden": "balkon",
    "terrace": "terrasse", "terrasse": "terrasse", "roofterrace": "terrasse",
    "garden": "garten", "garten": "garten", "privategarden": "garten", "seatingarea": "garten",
    "lift": "lift", "elevator": "lift",
    "parking": "parkplatz", "parkingspace": "parkplatz", "garage": "parkplatz", "parkplatz": "parkplatz",
    "undergroundparking": "parkplatz", "carport": "parkplatz",
    "washingmachine": "waschturm", "tumbler": "waschturm", "tumbledryer": "waschturm",
    "privatewashingmachine": "waschturm", "waschturm": "waschturm",
    "dishwasher": "geschirrspueler", "geschirrspueler": "geschirrspueler",
    "petsallowed": "haustiere", "pets": "haustiere", "haustiere": "haustiere",
    "wheelchairaccessible": "rollstuhlgaengig", "barrierfree": "rollstuhlgaengig",
    "rollstuhlgaengig": "rollstuhlgaengig",
    "fireplace": "cheminee", "cheminee": "cheminee",
    "minergie": "minergie", "minergiecertified": "minergie", "minergiegeneral": "minergie",
    "newbuilding": "neubau", "newconstruction": "neubau", "firstoccupancy": "neubau", "neubau": "neubau",
    "furnished": "moebliert", "moebliert": "moebliert",
}
_LAKE_VIEW_ATTRIBUTES = {"lakeview", "viewlake", "seesicht", "seeblick"}
_SWAP_ATTRIBUTES = {"swap", "exchange", "tausch", "tauschwohnung", "apartmentswap"}

_LAKE_VIEW_PATTERNS = [
    r"seesicht", r"seeblick", r"blick (auf|über) (den|die) [\w-]*see\b", r"sicht auf (den )?[\w-]*see\b",
    r"vue [\w\s]{0,25}?(sur le |sur |)lac\b", r"vue [\w\s]{0,15}?sur le léman", r"vue lac",
    r"vista [\w\s]{0,15}?(sul |)lago", r"lake ?view", r"view (of|over) the lake",
]
_LAKE_VIEW_NEGATIONS = [
    r"(keine|ohne|kein) (see(sicht|blick)|sicht auf den see)", r"sans vue (sur le )?lac", r"senza vista (sul )?lago",
]

_SWAP_PATTERNS = [
    r"\btauschwohnung", r"wohnungstausch", r"\btausch\b", r"\bzum tausch", r"\btausche\b",
    r"\btauschangebot", r"\btauschobjekt", r"échange (d'|d’|de l'|de l’)?appartement",
    r"appartement (à|a) échanger", r"\ben échange\b", r"scambio (di |dell')?appartament",
    r"appartamento in scambio", r"\bin cambio di\b", r"\bapartment (swap|exchange)\b", r"\bflat swap\b",
]


def _compile(patterns: list[str]) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


_FEATURE_RE = {key: _compile(p) for key, p in _FEATURE_PATTERNS.items()}
_FEATURE_NEG_RE = {key: _compile(p) for key, p in _FEATURE_NEGATIONS.items()}
_LAKE_RE = _compile(_LAKE_VIEW_PATTERNS)
_LAKE_NEG_RE = _compile(_LAKE_VIEW_NEGATIONS)
_SWAP_RE = _compile(_SWAP_PATTERNS)


def _norm_attr(tag: str) -> str:
    return re.sub(r"[^a-z]", "", geo.fold(str(tag)))


def detect_swap(text: str, attributes: list[str] | None = None) -> bool:
    if attributes and any(_norm_attr(a) in _SWAP_ATTRIBUTES for a in attributes):
        return True
    return bool(_SWAP_RE.search(text or ""))


def detect_lake_view(text: str, attributes: list[str] | None = None) -> bool:
    if attributes and any(_norm_attr(a) in _LAKE_VIEW_ATTRIBUTES for a in attributes):
        return True
    text = text or ""
    if _LAKE_NEG_RE.search(text):
        return False
    return bool(_LAKE_RE.search(text))


def extract_features(text: str, attributes: list[str] | None = None) -> list[str]:
    found: set[str] = set()
    for tag in attributes or []:
        key = _ATTRIBUTE_MAP.get(_norm_attr(tag))
        if key:
            found.add(key)
    text = text or ""
    for key, regex in _FEATURE_RE.items():
        if key in found:
            continue
        neg = _FEATURE_NEG_RE.get(key)
        if neg and neg.search(text):
            continue
        if regex.search(text):
            found.add(key)
    return [key for key in FEATURES if key in found]


def _clean_number(value, lo: float, hi: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if lo <= number <= hi else None


def normalize(raw: RawListing, now: str | None = None) -> dict | None:
    """Turn a RawListing into a database row. Returns None for unusable records."""
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    offer_type = "buy" if str(raw.offer_type).lower() in {"buy", "sale", "kauf"} else "rent"
    price_bounds = (50_000, 50_000_000) if offer_type == "buy" else (200, 30_000)
    price = _clean_number(raw.price, *price_bounds)
    if price is None:
        return None

    text = f"{raw.title or ''}\n{raw.description or ''}"
    lat = _clean_number(raw.lat, 45.7, 47.9)
    lon = _clean_number(raw.lon, 5.8, 10.6)
    coords_approx = 0
    town = geo.find_town(raw.city) or geo.find_town(raw.zip)
    if (lat is None or lon is None) and town:
        lat, lon, coords_approx = town.lat, town.lon, 1
    canton = (raw.canton or "").upper() or None
    if canton not in geo.CANTONS:
        canton = geo.infer_canton(lat, lon, raw.city, raw.zip)

    transit = raw.transit or {}
    transit_types = [t for t in (transit.get("types") or []) if t in TRANSIT_TYPES]
    year_built = _clean_number(raw.year_built, 1200, 2100)
    floor = _clean_number(raw.floor, -2, 60)

    return {
        "id": f"{raw.source}:{raw.source_id}",
        "source": raw.source,
        "source_id": str(raw.source_id),
        "url": raw.url if raw.url and raw.url.startswith(("http://", "https://")) else None,
        "offer_type": offer_type,
        "title": (raw.title or "").strip()[:300],
        "description": (raw.description or "").strip()[:8000],
        "price": round(price, 2),
        "rooms": _clean_number(raw.rooms, 0.5, 25),
        "area_m2": _clean_number(raw.area_m2, 8, 2000),
        "floor": int(floor) if floor is not None else None,
        "year_built": int(year_built) if year_built is not None else None,
        "street": (raw.street or "").strip() or None,
        "zip": str(raw.zip).strip() if raw.zip else None,
        "city": (raw.city or "").strip() or None,
        "canton": canton,
        "lat": lat,
        "lon": lon,
        "coords_approx": coords_approx,
        "features": json.dumps(extract_features(text, raw.attributes)),
        "lake_view": int(detect_lake_view(text, raw.attributes)),
        "is_swap": int(raw.is_swap if raw.is_swap is not None else detect_swap(text, raw.attributes)),
        "is_temporary": int(bool(raw.is_temporary)),
        "transit_station": transit.get("station"),
        "transit_distance_m": transit.get("distance_m"),
        "transit_types": json.dumps(transit_types),
        "travel_time_hub_min": transit.get("travel_time_hub_min"),
        "hub_name": transit.get("hub"),
        "image_url": raw.image_url if raw.image_url and raw.image_url.startswith("https://") else None,
        "is_demo": int(bool(raw.is_demo)),
        "published_at": raw.published_at,
        "first_seen": now,
        "last_seen": now,
    }
