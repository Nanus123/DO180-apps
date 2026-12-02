"""Synthetic but realistic demo listings.

Generates apartments across all 26 cantons with plausible Swiss price levels,
amenities, lake views, public-transport access and swap apartments, posted on
one or several platforms. The texts are written in German, French or Italian so
the regular enrichment pipeline (swap / lake-view / amenity detection) is
exercised exactly as with real data. Everything is flagged `is_demo`.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

from .. import geo
from .base import RawListing, SourceAdapter

PLATFORM_WEIGHTS = {"homegate": 30, "immoscout24": 25, "flatfox": 18, "comparis": 15, "newhome": 12}

FEATURE_PROBABILITIES = {
    "balkon": 0.6, "terrasse": 0.12, "garten": 0.15, "lift": 0.5, "parkplatz": 0.45,
    "waschturm": 0.35, "geschirrspueler": 0.75, "haustiere": 0.3, "rollstuhlgaengig": 0.15,
    "cheminee": 0.1, "minergie": 0.12, "neubau": 0.1, "moebliert": 0.05,
}
FEATURE_PREMIUM = {
    "balkon": 0.03, "terrasse": 0.05, "garten": 0.03, "lift": 0.02, "parkplatz": 0.025,
    "waschturm": 0.03, "geschirrspueler": 0.015, "haustiere": 0.0, "rollstuhlgaengig": 0.01,
    "cheminee": 0.03, "minergie": 0.04, "neubau": 0.09, "moebliert": 0.15,
}
# Structured tags as a platform API would send them (used for some platforms only).
FEATURE_TAGS = {
    "balkon": "balcony", "terrasse": "terrace", "garten": "garden", "lift": "lift",
    "parkplatz": "parkingspace", "waschturm": "washingmachine", "geschirrspueler": "dishwasher",
    "haustiere": "petsallowed", "rollstuhlgaengig": "wheelchairaccessible", "cheminee": "fireplace",
    "minergie": "minergie", "neubau": "newbuilding", "moebliert": "furnished",
}

TEXT = {
    "de": {
        "streets": ["Bahnhofstrasse", "Seestrasse", "Hauptstrasse", "Dorfstrasse", "Kirchweg",
                    "Schulstrasse", "Gartenstrasse", "Bergstrasse", "Lindenstrasse", "Rosenweg",
                    "Sonnenbergstrasse", "Feldstrasse", "Mühlegasse", "Birkenweg"],
        "adj": ["Helle", "Moderne", "Charmante", "Grosszügige", "Ruhige", "Renovierte", "Sonnige"],
        "rent_title": "{adj} {rooms}-Zimmer-Wohnung in {city}",
        "buy_title": "{adj} {rooms}-Zimmer-Eigentumswohnung in {city}",
        "intro": "Diese {adj_l} {rooms}-Zimmer-Wohnung im {floor} bietet {area} m² Wohnfläche.",
        "floor_names": ["Erdgeschoss", "1. Obergeschoss", "2. Obergeschoss", "3. Obergeschoss",
                        "4. Obergeschoss", "5. Obergeschoss", "6. Obergeschoss", "7. Obergeschoss",
                        "8. Obergeschoss"],
        "features": {
            "balkon": "Der grosszügige Balkon lädt zum Verweilen ein.",
            "terrasse": "Grosse Terrasse mit Abendsonne.",
            "garten": "Gartensitzplatz mit Rasenfläche.",
            "lift": "Das Haus verfügt über einen Lift.",
            "parkplatz": "Ein Platz in der Tiefgarage kann dazugemietet werden.",
            "waschturm": "Eigener Waschturm (Waschmaschine und Tumbler) in der Wohnung.",
            "geschirrspueler": "Moderne Küche mit Geschirrspüler und Glaskeramikherd.",
            "haustiere": "Haustiere sind nach Absprache erlaubt.",
            "rollstuhlgaengig": "Die Wohnung ist rollstuhlgängig und hindernisfrei erreichbar.",
            "cheminee": "Gemütliches Cheminée im Wohnzimmer.",
            "minergie": "Das Gebäude ist Minergie-zertifiziert.",
            "neubau": "Erstbezug nach Fertigstellung des Neubaus.",
            "moebliert": "Die Wohnung wird möbliert vermietet.",
        },
        "lake": "Geniessen Sie die traumhafte Seesicht auf den {lake}.",
        "lake_near": "Der See ist in wenigen Gehminuten erreichbar.",
        "decoy": "Die Küche wurde 2019 komplett ausgetauscht.",
        "transit": "Die Haltestelle {stop} ist in {minutes} Gehminuten erreichbar.",
        "swap": ["Tauschwohnung: Wir bieten unsere günstige Wohnung im Tausch gegen eine grössere Wohnung in {city}.",
                 "Wohnungstausch gesucht – wir möchten unsere Wohnung gegen eine kleinere tauschen.",
                 "Nur Tausch! Suche 4-Zimmer-Wohnung in {city}, biete diese Wohnung."],
        "no_pets": "Keine Haustiere.",
    },
    "fr": {
        "streets": ["Rue du Lac", "Avenue de la Gare", "Chemin des Vignes", "Rue de la Paix",
                    "Route de Genève", "Rue du Marché", "Avenue des Alpes", "Chemin du Bois"],
        "adj": ["Lumineux", "Moderne", "Charmant", "Spacieux", "Calme", "Rénové"],
        "rent_title": "{adj} appartement de {rooms} pièces à {city}",
        "buy_title": "{adj} appartement en PPE de {rooms} pièces à {city}",
        "intro": "Cet appartement de {rooms} pièces au {floor} offre {area} m² habitables.",
        "floor_names": ["rez-de-chaussée", "1er étage", "2e étage", "3e étage", "4e étage",
                        "5e étage", "6e étage", "7e étage", "8e étage"],
        "features": {
            "balkon": "Grand balcon orienté sud.",
            "terrasse": "Belle terrasse ensoleillée.",
            "garten": "Jardin privatif.",
            "lift": "Immeuble avec ascenseur.",
            "parkplatz": "Place de parc intérieure disponible.",
            "waschturm": "Lave-linge et sèche-linge privatifs.",
            "geschirrspueler": "Cuisine agencée avec lave-vaisselle.",
            "haustiere": "Animaux admis.",
            "rollstuhlgaengig": "Accès pour fauteuil roulant.",
            "cheminee": "Cheminée de salon.",
            "minergie": "Bâtiment Minergie.",
            "neubau": "Appartement neuf, premier occupant.",
            "moebliert": "Appartement meublé.",
        },
        "lake": "Magnifique vue sur le {lake_l}.",
        "lake_near": "Le lac est à quelques minutes à pied.",
        "decoy": "La cuisine a été entièrement refaite en 2019.",
        "transit": "Arrêt {stop} à {minutes} minutes à pied.",
        "swap": ["Échange d'appartement : nous cherchons un appartement plus grand à {city}.",
                 "Appartement à échanger contre un 4 pièces à {city}."],
        "no_pets": "Pas d'animaux.",
    },
    "it": {
        "streets": ["Via Cantonale", "Via San Gottardo", "Via Lago", "Via Nassa", "Via Ginevra",
                    "Via Motta", "Via Besso"],
        "adj": ["Luminoso", "Moderno", "Accogliente", "Spazioso", "Tranquillo", "Ristrutturato"],
        "rent_title": "{adj} appartamento di {rooms} locali a {city}",
        "buy_title": "{adj} appartamento di {rooms} locali in vendita a {city}",
        "intro": "Appartamento di {rooms} locali al {floor} con {area} m² di superficie abitabile.",
        "floor_names": ["pianterreno", "1° piano", "2° piano", "3° piano", "4° piano", "5° piano",
                        "6° piano", "7° piano", "8° piano"],
        "features": {
            "balkon": "Ampio balcone.",
            "terrasse": "Terrazza spaziosa.",
            "garten": "Giardino privato.",
            "lift": "Stabile con ascensore.",
            "parkplatz": "Posteggio in autorimessa disponibile.",
            "waschturm": "Lavatrice e asciugatrice private.",
            "geschirrspueler": "Cucina con lavastoviglie.",
            "haustiere": "Animali ammessi.",
            "rollstuhlgaengig": "Accesso senza barriere.",
            "cheminee": "Camino in soggiorno.",
            "minergie": "Edificio Minergie.",
            "neubau": "Nuova costruzione, primo inquilino.",
            "moebliert": "Appartamento ammobiliato.",
        },
        "lake": "Splendida vista sul {lake_l}.",
        "lake_near": "Il lago è raggiungibile a piedi in pochi minuti.",
        "decoy": "La cucina è stata rinnovata nel 2019.",
        "transit": "Fermata {stop} a {minutes} minuti a piedi.",
        "swap": ["Scambio di appartamento: offriamo il nostro appartamento in cambio di uno più grande a {city}."],
        "no_pets": "Animali non ammessi.",
    },
}

RENT_ROOMS = [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6.5]
RENT_ROOM_WEIGHTS = [2, 5, 5, 12, 9, 18, 9, 16, 4, 6, 2]
BUY_ROOMS = [2.5, 3.5, 4.5, 5.5, 6.5]
BUY_ROOM_WEIGHTS = [10, 25, 35, 20, 10]


def _fmt_rooms(rooms: float) -> str:
    return f"{rooms:g}"


class DemoSource(SourceAdapter):
    name = "demo"

    def __init__(self, n_apartments: int = 2500, seed: int = 7):
        self.n = n_apartments
        self.seed = seed

    def fetch(self) -> Iterator[RawListing]:
        rng = random.Random(self.seed)
        towns = geo.TOWNS
        weights = [t.weight for t in towns]
        platforms = list(PLATFORM_WEIGHTS)
        p_weights = list(PLATFORM_WEIGHTS.values())
        now = datetime.now(timezone.utc).replace(microsecond=0)
        year = now.year

        for i in range(self.n):
            town = rng.choices(towns, weights)[0]
            apt = self._apartment(rng, town, year)
            n_copies = rng.choices([1, 2, 3], [78, 17, 5])[0]
            copies = []
            while len(copies) < n_copies:
                p = rng.choices(platforms, p_weights)[0]
                if p not in copies:
                    copies.append(p)
            published = now - timedelta(days=rng.uniform(0, 45), hours=rng.uniform(0, 23))
            for k, platform in enumerate(copies):
                yield self._render(rng, i, k, platform, town, apt, published)

    # -- apartment model -------------------------------------------------------------
    def _apartment(self, rng: random.Random, town: geo.Town, year: int) -> dict:
        offer_type = "buy" if rng.random() < 0.22 else "rent"
        if offer_type == "rent":
            rooms = rng.choices(RENT_ROOMS, RENT_ROOM_WEIGHTS)[0]
        else:
            rooms = rng.choices(BUY_ROOMS, BUY_ROOM_WEIGHTS)[0]
        area = max(18, round(16 + rooms * 21.5 + rng.gauss(0, 9) + (8 if offer_type == "buy" else 0)))
        max_floor = 8 if town.weight >= 2 else 4
        floor = rng.randint(0, max_floor)

        features = {k for k, p in FEATURE_PROBABILITIES.items() if rng.random() < p}
        if floor >= 3 and rng.random() < 0.6:
            features.add("lift")
        if floor == 0 and rng.random() < 0.5:
            features.add("garten")
        if "neubau" in features:
            year_built = rng.choice([year, year - 1])
            features.add("geschirrspueler")
        else:
            year_built = int(min(year - 2, max(1880, rng.gauss(1975, 28))))
        is_swap = offer_type == "rent" and rng.random() < 0.06
        is_temporary = offer_type == "rent" and "moebliert" in features and rng.random() < 0.6
        lake_view = bool(town.lake) and rng.random() < (0.22 + 0.04 * floor)

        spread = 0.035 if town.weight >= 3 else 0.018
        angle = rng.uniform(0, 2 * math.pi)
        radius = spread * math.sqrt(rng.random())
        lat = town.lat + radius * math.sin(angle)
        lon = town.lon + radius * math.cos(angle) * 1.45
        centrality = 1 - radius / spread  # 1 = city centre

        # Public transport
        distance = int(min(2500, max(40, rng.lognormvariate(math.log(300 + 400 * (1 - centrality)), 0.55))))
        if distance < 900 and rng.random() < 0.18:
            stop_type = "train"
        elif town.tram and rng.random() < 0.55:
            stop_type = "tram"
        else:
            stop_type = "bus"
        types = {stop_type}
        if rng.random() < 0.4:
            types.add("bus")
        if town.lake and rng.random() < 0.05:
            types.add("ship")
        hub = geo.TOWNS_BY_NAME[town.hub]
        hub_km = geo.haversine_km(lat, lon, hub.lat, hub.lon)
        travel = int(round(4 + hub_km * 1.1 + distance / 120 + rng.uniform(0, 7)))

        # Price
        base = town.rent_m2 * (1 + 0.10 * centrality)
        factor = (area / 75) ** -0.13
        factor *= 1 + sum(FEATURE_PREMIUM[f] for f in features)
        factor *= 1.15 if lake_view else 1.0
        factor *= 1.04 if distance < 300 else (1.0 if distance < 700 else 0.95)
        factor *= 1.02 if stop_type == "train" else 1.0
        factor *= 1 - 0.003 * max(0, travel - 15)
        if "neubau" not in features:
            factor *= 1 - 0.0012 * min(year - year_built, 80)
        factor *= 1 + 0.008 * min(floor, 8)
        factor *= rng.lognormvariate(0, 0.07)
        market = rng.random()
        if market < 0.05:
            factor *= rng.uniform(0.70, 0.88)   # bargain, e.g. private landlord
        elif market > 0.95:
            factor *= rng.uniform(1.12, 1.30)   # overpriced
        if offer_type == "rent":
            price = area * base * factor
            if is_temporary:
                price *= 1.1
            if is_swap:
                price *= rng.uniform(0.62, 0.85)  # old tenancy contract, below market
            price = round(price / 10) * 10
        else:
            price = area * base * 12 * 31 * factor * (1.05 if lake_view else 1.0)
            price = round(price / 5000) * 5000

        lang = town.lang
        street = f"{rng.choice(TEXT[lang]['streets'])} {rng.randint(1, 120)}"
        return {
            "offer_type": offer_type, "rooms": rooms, "area": area, "floor": floor,
            "features": features, "year_built": year_built, "is_swap": is_swap,
            "is_temporary": is_temporary, "lake_view": lake_view, "lat": lat, "lon": lon,
            "street": street, "price": price,
            "transit": {
                "station": town.name if stop_type == "train" else f"{town.name}, {street.rsplit(' ', 1)[0]}",
                "distance_m": distance, "types": sorted(types),
                "travel_time_hub_min": 0 if (town.name == hub.name and stop_type == "train" and centrality > 0.8) else travel,
                "hub": geo.HUB_STATIONS[hub.name],
            },
            "decoy": rng.random() < 0.12,
            "lake_near": bool(town.lake) and not lake_view and rng.random() < 0.3,
            "no_pets": "haustiere" not in features and rng.random() < 0.2,
            "has_year": rng.random() < 0.8,
            "has_floor": rng.random() < 0.9,
        }

    # -- rendering as a platform listing ---------------------------------------------
    def _render(self, rng: random.Random, i: int, k: int, platform: str, town: geo.Town,
                apt: dict, published: datetime) -> RawListing:
        t = TEXT[town.lang]
        rooms = _fmt_rooms(apt["rooms"])
        adj = rng.choice(t["adj"])
        title_tpl = t["rent_title"] if apt["offer_type"] == "rent" else t["buy_title"]
        title = title_tpl.format(adj=adj, rooms=rooms, city=town.name)
        if k > 0 and rng.random() < 0.5:
            title = ("Neu: " if town.lang == "de" else "") + title
        lake_l = (town.lake or "")
        if town.lang in ("fr", "it") and lake_l:
            lake_l = lake_l[0].lower() + lake_l[1:]

        parts = [t["intro"].format(adj_l=adj.lower(), rooms=rooms, floor=t["floor_names"][apt["floor"]],
                                   area=apt["area"])]
        feats = sorted(apt["features"])
        rng.shuffle(feats)
        structured = platform == "flatfox"
        for f in feats:
            # Platforms with structured attributes don't always repeat everything in the text.
            if structured and rng.random() < 0.5:
                continue
            parts.append(t["features"][f])
        if apt["lake_view"]:
            parts.append(t["lake"].format(lake=town.lake, lake_l=lake_l))
        elif apt["lake_near"]:
            parts.append(t["lake_near"])
        if apt["decoy"]:
            parts.append(t["decoy"])
        if apt["no_pets"]:
            parts.append(t["no_pets"])
        parts.append(t["transit"].format(stop=apt["transit"]["station"],
                                         minutes=max(1, round(apt["transit"]["distance_m"] / 80))))
        if apt["is_swap"]:
            parts.insert(0, rng.choice(t["swap"]).format(city=town.name))

        price = apt["price"]
        if k > 0 and apt["offer_type"] == "rent" and rng.random() < 0.3:
            price += rng.choice([-20, -10, 10, 20])

        return RawListing(
            source=platform,
            source_id=f"demo-{i}",
            offer_type=apt["offer_type"],
            title=title,
            description=" ".join(parts),
            price=price,
            rooms=apt["rooms"],
            area_m2=apt["area"],
            floor=apt["floor"] if apt["has_floor"] else None,
            year_built=apt["year_built"] if apt["has_year"] else None,
            street=apt["street"],
            zip=town.zip,
            city=town.name,
            canton=town.canton,
            lat=round(apt["lat"], 5),
            lon=round(apt["lon"], 5),
            attributes=[FEATURE_TAGS[f] for f in apt["features"]] if structured else [],
            url=None,
            is_temporary=apt["is_temporary"],
            published_at=(published + timedelta(hours=k * 5)).isoformat(),
            transit=dict(apt["transit"]),
            is_demo=True,
        )
