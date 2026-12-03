def test_health_and_meta(client):
    assert client.get("/healthz").json()["status"] == "ok"
    meta = client.get("/api/meta").json()
    assert meta["demo_mode"] is True
    assert {s["name"] for s in meta["sources"]} == {"homegate", "immoscout24", "comparis", "newhome", "flatfox"}
    assert meta["swap_count"] > 0
    assert len(meta["features"]) == 13


def test_swaps_hidden_by_default(client):
    hidden = client.get("/api/listings", params={"page_size": 100}).json()
    shown = client.get("/api/listings", params={"page_size": 100, "hide_swap": "false"}).json()
    assert shown["total"] > hidden["total"]
    assert not any(i["is_swap"] for i in hidden["items"])


def test_filters_are_respected(client):
    params = {"rooms_min": 3, "rooms_max": 4.5, "area_min": 70, "area_max": 120, "features": "balkon,lift",
              "transit_max_m": 600, "page_size": 100}
    data = client.get("/api/listings", params=params).json()
    assert data["total"] > 0
    for it in data["items"]:
        assert 3 <= it["rooms"] <= 4.5 and 70 <= it["area_m2"] <= 120
        assert {"balkon", "lift"} <= set(it["features"])
        assert it["transit"]["distance_m"] <= 600


def test_lake_view_location_and_transit_type(client):
    data = client.get("/api/listings", params={
        "lake_view": "true", "location": "Zürich", "radius_km": 25, "transit_types": "tram,train",
        "travel_max_min": 40, "page_size": 100}).json()
    assert data["total"] > 0
    for it in data["items"]:
        assert it["lake_view"] and it["canton"] in {"ZH", "SG", "SZ", "ZG", "AG"}
        assert set(it["transit"]["types"]) & {"tram", "train"}
        assert it["transit"]["travel_time_hub_min"] <= 40


def test_canton_and_source_filters(client):
    data = client.get("/api/listings", params={"cantons": "GE,VD", "sources": "flatfox", "page_size": 100}).json()
    assert data["total"] > 0
    for it in data["items"]:
        assert it["canton"] in {"GE", "VD"}
        assert "flatfox" in {it["source"], *[a["source"] for a in it["also_on"]]}


def test_cross_posted_listings_shown_once(client):
    data = client.get("/api/listings", params={"page_size": 100, "hide_swap": "false"}).json()
    assert any(it["also_on"] for it in data["items"])


def test_buy_listings_and_sorting(client):
    data = client.get("/api/listings", params={"offer_type": "buy", "sort": "price_asc", "page_size": 50}).json()
    prices = [it["price"] for it in data["items"]]
    assert prices == sorted(prices) and prices[0] > 50_000


def test_detail_and_map(client):
    first = client.get("/api/listings", params={"page_size": 1}).json()["items"][0]
    detail = client.get(f"/api/listings/{first['id']}").json()
    assert detail["description"] and detail["prediction"]["low"] <= detail["prediction"]["high"]
    assert client.get("/api/listings/does-not:exist").status_code == 404
    points = client.get("/api/map", params={"cantons": "BE"}).json()["points"]
    assert points and all(-100 < p["lat"] < 100 for p in points)


def test_model_quality(client):
    models = client.get("/api/model").json()["models"]
    rent = models["rent"]["metrics"]
    assert rent["r2"] > 0.7
    assert rent["mape_pct"] < 20
    assert models["rent"]["importances"][0]["share"] > 0


def test_prediction_reflects_location_and_lake_view(client):
    base = {"rooms": 3.5, "area_m2": 85, "features": ["balkon"]}
    zurich = client.post("/api/predict", json={**base, "location": "Zürich"}).json()
    jura = client.post("/api/predict", json={**base, "location": "La Chaux-de-Fonds"}).json()
    lake = client.post("/api/predict", json={**base, "location": "Zürich", "lake_view": True}).json()
    assert zurich["low"] <= zurich["price"] <= zurich["high"]
    assert zurich["price"] > jura["price"] * 1.5
    assert lake["price"] > zurich["price"]
    assert zurich["comparables"]


def test_prediction_unknown_location(client):
    r = client.post("/api/predict", json={"rooms": 3, "area_m2": 70, "location": "Atlantis"})
    assert r.status_code == 422


def test_refresh_endpoint(client):
    stats = client.post("/api/admin/refresh", json={}).json()
    assert stats["sources"]["demo"]["stored"] > 0
    assert "rent" in stats["models"]


def test_training_survives_empty_and_constant_columns():
    """Real data without transit lookup: those columns are entirely empty."""
    import numpy as np
    from app.ml import price_model as pm

    rng = np.random.default_rng(0)
    records = []
    for i in range(120):
        area = float(rng.integers(40, 140))
        records.append({"rooms": 3.5, "area_m2": area, "lat": 47.0 + i * 1e-3, "lon": 8.0, "canton": "ZH",
                        "city": "Zürich" if i % 2 else "Bern", "features": ["balkon"], "transit_types": []})
    X = pm.build_frame(records)
    y = np.log(np.array([r["area_m2"] * 25 for r in records]))
    assert X["transit_distance_m"].isna().all() and X["rooms"].nunique() == 1
    for q in (None, 0.1, 0.9):
        model = pm._make_regressor(q, X).fit(X, y)
        assert np.isfinite(model.predict(X)).all()


def test_unreliable_listings_get_no_rating(client):
    from app.ml.price_model import plausibility_warning

    assert plausibility_warning({"area_m2": 87, "rooms": 1}) is not None      # 87 m² for one room
    assert plausibility_warning({"area_m2": 17, "rooms": 1}, (25, 150)) is not None  # tiny, outside range
    assert plausibility_warning({"area_m2": 85, "rooms": 3.5}, (25, 150)) is None
    r = client.post("/api/predict", json={"rooms": 1, "area_m2": 90, "location": "Basel"}).json()
    assert r["warning"]
    ok = client.post("/api/predict", json={"rooms": 3.5, "area_m2": 85, "location": "Basel"}).json()
    assert ok["warning"] is None
