import json

import pytest

from app import enrichment
from app.sources.base import RawListing


@pytest.mark.parametrize("text", [
    "Tauschwohnung: Wir bieten unsere 3-Zimmer-Wohnung im Tausch gegen eine grössere.",
    "Wohnungstausch gesucht in Bern",
    "Nur Tausch! Suche 4-Zimmer-Wohnung",
    "Échange d'appartement : cherchons un 4 pièces à Lausanne",
    "Appartement à échanger contre plus grand",
    "Scambio di appartamento a Lugano",
])
def test_detects_swap(text):
    assert enrichment.detect_swap(text)


@pytest.mark.parametrize("text", [
    "Die Küche wurde 2019 komplett ausgetauscht.",
    "Helle 3.5-Zimmer-Wohnung mit Balkon",
    "Austausch der Fenster im Jahr 2020",
])
def test_no_false_swap(text):
    assert not enrichment.detect_swap(text)


def test_swap_from_platform_attribute():
    assert enrichment.detect_swap("Schöne Wohnung", ["apartment_swap"])


@pytest.mark.parametrize("text", [
    "Traumhafte Seesicht auf den Zürichsee",
    "Unverbaubarer Blick auf den Thunersee",
    "Magnifique vue sur le lac Léman",
    "Splendida vista sul lago di Lugano",
    "Wohnung mit Seeblick",
])
def test_detects_lake_view(text):
    assert enrichment.detect_lake_view(text)


@pytest.mark.parametrize("text", [
    "Der See ist in 5 Gehminuten erreichbar.",
    "Keine Seesicht, dafür ruhig gelegen.",
    "Le lac est à quelques minutes à pied.",
])
def test_no_false_lake_view(text):
    assert not enrichment.detect_lake_view(text)


def test_extract_features_multilingual():
    text = ("Grosser Balkon, Lift vorhanden. Haustiere sind nach Absprache erlaubt. "
            "Eigener Waschturm. Cuisine avec lave-vaisselle.")
    feats = enrichment.extract_features(text)
    assert {"balkon", "lift", "haustiere", "waschturm", "geschirrspueler"} <= set(feats)


def test_extract_features_negations():
    feats = enrichment.extract_features("Unmöblierte Wohnung. Keine Haustiere. Haus ohne Lift. Gartenstrasse 5")
    assert "moebliert" not in feats
    assert "haustiere" not in feats
    assert "lift" not in feats
    assert "garten" not in feats


def test_extract_features_from_attributes():
    assert enrichment.extract_features("", ["Balcony", "parking_space", "pets-allowed"]) == \
        ["balkon", "parkplatz", "haustiere"]


def test_normalize_infers_canton_and_coords():
    raw = RawListing(source="homegate", source_id="1", price=2100, rooms=3.5, area_m2=80,
                     city="Luzern", description="Wohnung mit Seesicht und Balkon")
    row = enrichment.normalize(raw)
    assert row["canton"] == "LU"
    assert row["coords_approx"] == 1 and row["lat"] is not None
    assert row["lake_view"] == 1
    assert json.loads(row["features"]) == ["balkon"]


def test_normalize_rejects_invalid_price():
    assert enrichment.normalize(RawListing(source="x", source_id="1", price=None)) is None
    assert enrichment.normalize(RawListing(source="x", source_id="1", price=5)) is None


def test_normalize_drops_unsafe_urls():
    raw = RawListing(source="x", source_id="1", price=1500, url="javascript:alert(1)",
                     image_url="http://insecure.example/img.jpg")
    row = enrichment.normalize(raw)
    assert row["url"] is None and row["image_url"] is None


@pytest.mark.parametrize("plz,canton", [
    (8001, "ZH"), (3011, "BE"), (4051, "BS"), (1630, "FR"), (1003, "VD"), (1201, "GE"), (6003, "LU"),
    (9000, "SG"), (6900, "TI"), (2800, "JU"), (4464, "BL"), (8808, "SZ"), (4663, "AG"), (2540, "SO"),
    ("1630", "FR"), (9490, None), ("abc", None), (None, None),
])
def test_canton_from_zip(plz, canton):
    from app import geo
    assert geo.canton_from_zip(plz) == canton


def test_canton_from_zip_beats_distance_guess():
    # Bulle is >15 km from any reference town: previously no canton at all.
    row = enrichment.normalize(RawListing(source="x", source_id="1", price=1800, zip="1630", city="Bulle"))
    assert row["canton"] == "FR"
