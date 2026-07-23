import json
from src.store import parse_storefront, parse_bundle, VP_UUID
from src.models import Offer


def test_parse_storefront():
    data = json.load(open("tests/fixtures/storefront.json"))
    offers, remaining = parse_storefront(data)
    assert remaining == 83520
    assert len(offers) == 4
    assert all(isinstance(o, Offer) for o in offers)
    assert offers[0].skin_uuid == "uuid-1"
    assert offers[0].cost_vp == 1775
    assert offers[3].cost_vp == 875


def test_parse_bundle_handles_null_totals():
    # 레거시 Bundle은 total/할인/Items가 JSON null로 올 수 있음 → 크래시 없이 0.
    data = {"FeaturedBundle": {"Bundle": {
        "DataAssetID": "B1",
        "TotalBaseCost": None, "TotalDiscountedCost": None,
        "TotalDiscountPercent": None, "Items": None,
        "DurationRemainingInSeconds": None,
    }}}
    b = parse_bundle(data)
    assert b["base"] == 0 and b["disc"] == 0 and b["pct"] == 0
    assert b["count"] == 0 and b["remaining"] == 0


def test_parse_bundle_normal():
    data = {"FeaturedBundle": {"Bundle": {
        "DataAssetID": "B1",
        "TotalBaseCost": {VP_UUID: 2375}, "TotalDiscountedCost": {VP_UUID: 1425},
        "TotalDiscountPercent": 0.4, "Items": [1, 2, 3],
        "DurationRemainingInSeconds": 10800,
    }}}
    b = parse_bundle(data)
    assert b["base"] == 2375 and b["disc"] == 1425 and b["pct"] == 40 and b["count"] == 3
