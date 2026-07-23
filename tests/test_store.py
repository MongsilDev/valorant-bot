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
    assert b.base == 0 and b.disc == 0 and b.pct == 0
    assert b.count == 0 and b.remaining == 0
    assert b.items == []


def test_parse_bundle_normal_with_items():
    # Items[] 실구조(2026-07 실측): Item.{ItemTypeID,ItemID,Amount} + BasePrice/DiscountedPrice.
    data = {"FeaturedBundle": {"Bundle": {
        "DataAssetID": "B1",
        "TotalBaseCost": {VP_UUID: 2375}, "TotalDiscountedCost": {VP_UUID: 1425},
        "TotalDiscountPercent": 0.4,
        "Items": [
            {"Item": {"ItemTypeID": "T-buddy", "ItemID": "I1", "Amount": 2},
             "BasePrice": 675, "DiscountedPrice": 405, "DiscountPercent": 0.4},
            {"Item": {"ItemTypeID": "T-spray", "ItemID": "I2", "Amount": 1},
             "BasePrice": 325, "DiscountedPrice": 195, "DiscountPercent": 0.4},
            {"Item": {}},  # ItemID 없는 이상 항목은 상세에서 제외
        ],
        "DurationRemainingInSeconds": 10800,
    }}}
    b = parse_bundle(data)
    assert b.base == 2375 and b.disc == 1425 and b.pct == 40 and b.count == 3
    assert len(b.items) == 2  # 이상 항목 제외
    assert b.items[0].item_id == "I1" and b.items[0].amount == 2
    assert b.items[0].base == 675 and b.items[0].disc == 405
    assert b.items[1].type_id == "T-spray"
