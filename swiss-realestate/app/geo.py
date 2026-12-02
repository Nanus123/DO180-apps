"""Swiss geography helpers: cantons, reference towns, distance calculations.

The town table serves three purposes:
  * canton inference for listings that only carry coordinates or a town name,
  * approximate coordinates for listings without geocoding,
  * realistic demo data (price level per m², lake, nearest centre).
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass

CANTONS: dict[str, str] = {
    "AG": "Aargau", "AI": "Appenzell Innerrhoden", "AR": "Appenzell Ausserrhoden",
    "BE": "Bern", "BL": "Basel-Landschaft", "BS": "Basel-Stadt", "FR": "Freiburg",
    "GE": "Genf", "GL": "Glarus", "GR": "Graubünden", "JU": "Jura", "LU": "Luzern",
    "NE": "Neuenburg", "NW": "Nidwalden", "OW": "Obwalden", "SG": "St. Gallen",
    "SH": "Schaffhausen", "SO": "Solothurn", "SZ": "Schwyz", "TG": "Thurgau",
    "TI": "Tessin", "UR": "Uri", "VD": "Waadt", "VS": "Wallis", "ZG": "Zug", "ZH": "Zürich",
}
CANTON_CODES: list[str] = sorted(CANTONS)


@dataclass(frozen=True)
class Town:
    name: str
    canton: str
    zip: str
    lat: float
    lon: float
    rent_m2: float          # typical gross rent, CHF per m² and month
    lake: str | None        # lake visible from parts of the town
    hub: str                # nearest regional centre (a town name in this table)
    lang: str               # de / fr / it
    weight: float = 1.0     # relative share of listings in demo data
    tram: bool = False      # has a tram / metro network


TOWNS: list[Town] = [
    Town("Zürich", "ZH", "8001", 47.3769, 8.5417, 33, "Zürichsee", "Zürich", "de", 12, True),
    Town("Winterthur", "ZH", "8400", 47.4988, 8.7237, 23, None, "Winterthur", "de", 3),
    Town("Uster", "ZH", "8610", 47.3471, 8.7209, 25, "Greifensee", "Zürich", "de", 1.2),
    Town("Dübendorf", "ZH", "8600", 47.3972, 8.6186, 27, None, "Zürich", "de", 1.2),
    Town("Bülach", "ZH", "8180", 47.5220, 8.5404, 23, None, "Zürich", "de"),
    Town("Thalwil", "ZH", "8800", 47.2953, 8.5636, 29, "Zürichsee", "Zürich", "de"),
    Town("Küsnacht", "ZH", "8700", 47.3183, 8.5833, 37, "Zürichsee", "Zürich", "de"),
    Town("Meilen", "ZH", "8706", 47.2700, 8.6430, 31, "Zürichsee", "Zürich", "de"),
    Town("Horgen", "ZH", "8810", 47.2596, 8.5976, 27, "Zürichsee", "Zürich", "de"),
    Town("Wädenswil", "ZH", "8820", 47.2297, 8.6722, 25, "Zürichsee", "Zürich", "de"),
    Town("Bern", "BE", "3011", 46.9480, 7.4474, 23, None, "Bern", "de", 5, True),
    Town("Thun", "BE", "3600", 46.7580, 7.6280, 20, "Thunersee", "Bern", "de", 1.5),
    Town("Spiez", "BE", "3700", 46.6880, 7.6790, 19, "Thunersee", "Bern", "de"),
    Town("Interlaken", "BE", "3800", 46.6863, 7.8632, 19, "Brienzersee", "Bern", "de"),
    Town("Biel/Bienne", "BE", "2502", 47.1368, 7.2468, 17, "Bielersee", "Biel/Bienne", "de", 2),
    Town("Basel", "BS", "4051", 47.5596, 7.5886, 25, None, "Basel", "de", 5, True),
    Town("Liestal", "BL", "4410", 47.4840, 7.7350, 20, None, "Basel", "de"),
    Town("Luzern", "LU", "6003", 47.0502, 8.3093, 25, "Vierwaldstättersee", "Luzern", "de", 3),
    Town("Kriens", "LU", "6010", 47.0340, 8.2770, 22, None, "Luzern", "de"),
    Town("Zug", "ZG", "6300", 47.1662, 8.5155, 32, "Zugersee", "Zug", "de", 1.5),
    Town("Baar", "ZG", "6340", 47.1960, 8.5290, 28, None, "Zug", "de"),
    Town("St. Gallen", "SG", "9000", 47.4245, 9.3767, 18, None, "St. Gallen", "de", 2.5),
    Town("Rapperswil-Jona", "SG", "8640", 47.2266, 8.8184, 26, "Zürichsee", "Zürich", "de"),
    Town("Chur", "GR", "7000", 46.8508, 9.5320, 19, None, "Chur", "de", 1.2),
    Town("Davos", "GR", "7270", 46.8027, 9.8360, 25, "Davosersee", "Chur", "de", 0.6),
    Town("St. Moritz", "GR", "7500", 46.4908, 9.8355, 34, "St. Moritzersee", "Chur", "de", 0.5),
    Town("Aarau", "AG", "5000", 47.3925, 8.0444, 20, None, "Aarau", "de", 1.2),
    Town("Baden", "AG", "5400", 47.4733, 8.3059, 22, None, "Zürich", "de", 1.2),
    Town("Schaffhausen", "SH", "8200", 47.6973, 8.6349, 18, None, "Schaffhausen", "de"),
    Town("Frauenfeld", "TG", "8500", 47.5536, 8.8987, 18, None, "Winterthur", "de"),
    Town("Kreuzlingen", "TG", "8280", 47.6458, 9.1757, 18, "Bodensee", "St. Gallen", "de"),
    Town("Romanshorn", "TG", "8590", 47.5656, 9.3790, 17, "Bodensee", "St. Gallen", "de", 0.6),
    Town("Solothurn", "SO", "4500", 47.2088, 7.5323, 18, None, "Bern", "de"),
    Town("Olten", "SO", "4600", 47.3500, 7.9030, 18, None, "Olten", "de"),
    Town("Schwyz", "SZ", "6430", 47.0207, 8.6530, 20, None, "Luzern", "de", 0.6),
    Town("Pfäffikon SZ", "SZ", "8808", 47.2010, 8.7780, 28, "Zürichsee", "Zürich", "de", 0.7),
    Town("Altdorf", "UR", "6460", 46.8804, 8.6444, 17, None, "Luzern", "de", 0.5),
    Town("Stans", "NW", "6370", 46.9580, 8.3660, 21, None, "Luzern", "de", 0.5),
    Town("Sarnen", "OW", "6060", 46.8960, 8.2460, 19, "Sarnersee", "Luzern", "de", 0.5),
    Town("Glarus", "GL", "8750", 47.0404, 9.0680, 16, None, "Zürich", "de", 0.5),
    Town("Herisau", "AR", "9100", 47.3860, 9.2790, 16, None, "St. Gallen", "de", 0.5),
    Town("Appenzell", "AI", "9050", 47.3310, 9.4090, 17, None, "St. Gallen", "de", 0.4),
    Town("Fribourg", "FR", "1700", 46.8065, 7.1619, 20, None, "Fribourg", "fr", 1.5),
    Town("Neuchâtel", "NE", "2000", 46.9900, 6.9293, 18, "Lac de Neuchâtel", "Neuchâtel", "fr", 1.2),
    Town("La Chaux-de-Fonds", "NE", "2300", 47.1035, 6.8328, 13, None, "Neuchâtel", "fr"),
    Town("Genève", "GE", "1201", 46.2044, 6.1432, 33, "Lac Léman", "Genève", "fr", 6, True),
    Town("Carouge", "GE", "1227", 46.1810, 6.1390, 30, None, "Genève", "fr", 1, True),
    Town("Lausanne", "VD", "1003", 46.5197, 6.6323, 28, "Lac Léman", "Lausanne", "fr", 5, True),
    Town("Montreux", "VD", "1820", 46.4312, 6.9107, 26, "Lac Léman", "Lausanne", "fr"),
    Town("Vevey", "VD", "1800", 46.4628, 6.8419, 26, "Lac Léman", "Lausanne", "fr"),
    Town("Nyon", "VD", "1260", 46.3833, 6.2398, 30, "Lac Léman", "Genève", "fr"),
    Town("Yverdon-les-Bains", "VD", "1400", 46.7785, 6.6411, 19, "Lac de Neuchâtel", "Lausanne", "fr"),
    Town("Sion", "VS", "1950", 46.2331, 7.3606, 17, None, "Sion", "fr", 1.2),
    Town("Martigny", "VS", "1920", 46.1028, 7.0727, 16, None, "Sion", "fr", 0.7),
    Town("Brig", "VS", "3900", 46.3159, 7.9875, 16, None, "Sion", "de", 0.6),
    Town("Delémont", "JU", "2800", 47.3653, 7.3445, 14, None, "Basel", "fr", 0.6),
    Town("Lugano", "TI", "6900", 46.0037, 8.9511, 21, "Lago di Lugano", "Lugano", "it", 2.5),
    Town("Locarno", "TI", "6600", 46.1670, 8.7943, 20, "Lago Maggiore", "Lugano", "it"),
    Town("Ascona", "TI", "6612", 46.1543, 8.7710, 25, "Lago Maggiore", "Lugano", "it", 0.6),
    Town("Bellinzona", "TI", "6500", 46.1950, 9.0230, 17, None, "Lugano", "it"),
    Town("Mendrisio", "TI", "6850", 45.8700, 8.9810, 17, None, "Lugano", "it", 0.6),
]

TOWNS_BY_NAME: dict[str, Town] = {t.name: t for t in TOWNS}

# Station names used to compute "travel time to the nearest centre".
HUB_STATIONS: dict[str, str] = {
    "Zürich": "Zürich HB", "Winterthur": "Winterthur", "Bern": "Bern", "Biel/Bienne": "Biel/Bienne",
    "Basel": "Basel SBB", "Luzern": "Luzern", "Zug": "Zug", "St. Gallen": "St. Gallen",
    "Chur": "Chur", "Aarau": "Aarau", "Schaffhausen": "Schaffhausen", "Olten": "Olten",
    "Fribourg": "Fribourg", "Neuchâtel": "Neuchâtel", "Genève": "Genève", "Lausanne": "Lausanne",
    "Sion": "Sion", "Lugano": "Lugano",
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def fold(text: str) -> str:
    """Lower-case and strip accents: 'Zürich' -> 'zurich', 'Genève' -> 'geneve'."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).strip()


_TOWN_ALIASES = {fold(t.name): t for t in TOWNS}
_TOWN_ALIASES.update({
    "geneva": TOWNS_BY_NAME["Genève"], "genf": TOWNS_BY_NAME["Genève"],
    "biel": TOWNS_BY_NAME["Biel/Bienne"], "bienne": TOWNS_BY_NAME["Biel/Bienne"],
    "neuenburg": TOWNS_BY_NAME["Neuchâtel"], "freiburg": TOWNS_BY_NAME["Fribourg"],
    "lucerne": TOWNS_BY_NAME["Luzern"], "berne": TOWNS_BY_NAME["Bern"],
    "bale": TOWNS_BY_NAME["Basel"], "zurich": TOWNS_BY_NAME["Zürich"],
    "sitten": TOWNS_BY_NAME["Sion"], "pfaffikon": TOWNS_BY_NAME["Pfäffikon SZ"],
})


def find_town(query: str | None) -> Town | None:
    """Resolve a town name, common alias or exact postcode to a reference town."""
    if not query:
        return None
    q = fold(query)
    if q in _TOWN_ALIASES:
        return _TOWN_ALIASES[q]
    for town in TOWNS:
        if town.zip == q:
            return town
    return None


def nearest_town(lat: float, lon: float, max_km: float = 30.0) -> Town | None:
    best, best_d = None, max_km
    for town in TOWNS:
        d = haversine_km(lat, lon, town.lat, town.lon)
        if d < best_d:
            best, best_d = town, d
    return best


def infer_canton(lat: float | None, lon: float | None, city: str | None) -> str | None:
    town = find_town(city)
    if town:
        return town.canton
    if lat is not None and lon is not None:
        near = nearest_town(lat, lon, max_km=15)
        if near:
            return near.canton
    return None


def nearest_hub(lat: float, lon: float) -> Town:
    hubs = [TOWNS_BY_NAME[name] for name in HUB_STATIONS]
    return min(hubs, key=lambda t: haversine_km(lat, lon, t.lat, t.lon))
