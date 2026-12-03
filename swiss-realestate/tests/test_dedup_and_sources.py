import json
from pathlib import Path

from app import db, dedup, enrichment
from app.sources.base import RawListing
from app.sources.feed import FeedSource
from app.sources.flatfox import FlatfoxSource

EXAMPLE_FEED = Path(__file__).resolve().parent.parent / "examples" / "feed-example.json"


def _raw(source, sid, price, street="Seestrasse 12", area=80.0, rooms=3.5):
    return RawListing(source=source, source_id=sid, price=price, rooms=rooms, area_m2=area,
                      street=street, zip="8002", city="Zürich")


def test_normalize_street():
    assert dedup.normalize_street("Seestrasse 12") == dedup.normalize_street("Seestr. 12")
    assert dedup.normalize_street("Avenue de la Gare 3") == dedup.normalize_street("av. de la Gare 3")


def test_cross_platform_duplicates_are_grouped(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.init_db(conn)
    rows = [enrichment.normalize(r) for r in [
        _raw("homegate", "a", 2500),
        _raw("immoscout24", "b", 2480, street="Seestr. 12"),   # same flat, cheaper
        _raw("comparis", "c", 2500, area=81),                  # same flat
        _raw("flatfox", "d", 3900),                            # same address, different price -> other flat
        _raw("newhome", "e", 2500, street="Bergstrasse 1"),    # different address
    ]]
    db.upsert_listings(conn, rows)
    stats = dedup.assign_groups(conn)
    assert stats["duplicates"] == 2
    primary = {r["id"]: r["is_primary"] for r in conn.execute("SELECT id, is_primary FROM listings")}
    assert primary["immoscout24:b"] == 1          # cheapest copy is shown
    assert primary["homegate:a"] == 0 and primary["comparis:c"] == 0
    assert primary["flatfox:d"] == 1 and primary["newhome:e"] == 1


def test_feed_source_reads_canonical_example():
    listings = [r for r in FeedSource("homegate", str(EXAMPLE_FEED)).fetch() if r]
    assert len(listings) == 3
    assert listings[0].source == "homegate"
    assert any(enrichment.normalize(r)["is_swap"] for r in listings)


def test_feed_source_mapping(tmp_path):
    feed = tmp_path / "feed.json"
    feed.write_text(json.dumps({"data": {"items": [
        {"ref": "X1", "prices": {"gross": 1990}, "geo": {"zip": "3011", "town": "Bern"},
         "specs": {"rooms": "2.5", "living": 61}, "text": "Mit Balkon"}]}}))
    src = FeedSource("newhome", str(feed), records_path="data.items", mapping={
        "source_id": "ref", "price": "prices.gross", "zip": "geo.zip", "city": "geo.town",
        "rooms": "specs.rooms", "area_m2": "specs.living", "description": "text"})
    row = enrichment.normalize(next(iter(src.fetch())))
    assert row["id"] == "newhome:X1" and row["price"] == 1990 and row["canton"] == "BE"
    assert row["rooms"] == 2.5 and json.loads(row["features"]) == ["balkon"]


def test_flatfox_parser():
    item = {
        "pk": 42, "offer_type": "RENT", "object_category": "APARTMENT", "rent_gross": "2150",
        "number_of_rooms": "3.5", "surface_living": 78, "zipcode": 8004, "city": "Zürich",
        "street": "Badenerstrasse 100", "latitude": 47.376, "longitude": 8.52,
        "attributes": [{"name": "balcony"}, {"name": "lift"}], "url": "/de/wohnung/42/",
        "public_title": "3.5 Zimmer", "description": "Tauschwohnung, nur gegen 4 Zimmer.",
    }
    raw = FlatfoxSource.parse(item)
    assert raw.url == "https://flatfox.ch/de/wohnung/42/"
    row = enrichment.normalize(raw)
    assert row["price"] == 2150 and row["canton"] == "ZH" and row["is_swap"] == 1
    assert json.loads(row["features"]) == ["balkon", "lift"]
    assert FlatfoxSource.parse({**item, "object_category": "PARK"}) is None


def test_flatfox_real_record_shape():
    """Fields as returned by the live API (listing 32751)."""
    item = {
        "pk": 32751, "slug": "4464-maisprach", "url": "/en/flat/4464-maisprach/32751/", "status": "act",
        "offer_type": "RENT", "object_category": "HOUSE", "price_display": 4280, "rent_net": 4280,
        "rent_charges": None, "rent_gross": None, "public_title": "4474 Maisprach",
        "description": "Eigener Garten, Garage, Cheminéeöfen, Erstbezug.", "surface_living": 270,
        "number_of_rooms": "7.0", "floor": None, "attributes": [{"name": "view"}, {"name": "parkingspace"}],
        "is_furnished": True, "is_temporary": False, "is_swap": True, "street": None, "zipcode": 4464,
        "city": "Maisprach", "latitude": 47.5205, "longitude": 7.8403, "year_built": None, "cover_image": 51209566,
    }
    row = enrichment.normalize(FlatfoxSource.parse(item))
    assert row["price"] == 4280 and row["rooms"] == 7.0 and row["area_m2"] == 270
    assert row["lat"] == 47.5205 and row["coords_approx"] == 0
    print("canton inferred:", row["canton"])
    assert row["is_swap"] == 1 and row["image_url"] is None
    assert {"moebliert", "parkplatz", "garten"} <= set(json.loads(row["features"]))
    assert FlatfoxSource.parse({**item, "status": "inactive"}) is None
    assert FlatfoxSource.parse({**item, "rent_net": 3000, "rent_charges": 250})  .price == 3250
