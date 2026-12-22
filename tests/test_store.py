import json
from src.store import parse_storefront, parse_bundles, VP_UUID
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


def test_parse_bundles_handles_null_totals():
    # 레거시 단수 Bundle은 total/할인/Items가 JSON null일 수 있음. 크래시 없이 0.
    data = {"FeaturedBundle": {"Bundle": {
        "DataAssetID": "B1",
        "TotalBaseCost": None, "TotalDiscountedCost": None,
        "TotalDiscountPercent": None, "Items": None,
        "DurationRemainingInSeconds": None,
    }}}
    bs = parse_bundles(data)
    assert len(bs) == 1  # 단수 Bundle 폴백
    b = bs[0]
    assert b.base == 0 and b.disc == 0 and b.pct == 0
    assert b.remaining == 0
    assert b.items == []


def _bundle_payload(asset_id, remaining=10800):
    return {
        "DataAssetID": asset_id,
        "TotalBaseCost": {VP_UUID: 2375}, "TotalDiscountedCost": {VP_UUID: 1425},
        "TotalDiscountPercent": 0.4,
        "Items": [
            {"Item": {"ItemTypeID": "T-buddy", "ItemID": "I1", "Amount": 2},
             "BasePrice": 675, "DiscountedPrice": 405, "DiscountPercent": 0.4},
            {"Item": {"ItemTypeID": "T-spray", "ItemID": "I2", "Amount": 1},
             "BasePrice": 325, "DiscountedPrice": 195, "DiscountPercent": 0.4},
            {"Item": {}},  # ItemID 없는 이상 항목은 상세에서 제외
        ],
        "DurationRemainingInSeconds": remaining,
    }


def test_parse_bundles_normal_with_items():
    # Items[] 실구조(2026-07 실측): Item.{ItemTypeID,ItemID,Amount} + BasePrice/DiscountedPrice.
    data = {"FeaturedBundle": {"Bundles": [_bundle_payload("B1")], "Bundle": _bundle_payload("B1")}}
    bs = parse_bundles(data)
    assert len(bs) == 1  # Bundles 복수형 우선(단수와 중복 집계 안 함)
    b = bs[0]
    assert b.base == 2375 and b.disc == 1425 and b.pct == 40
    assert len(b.items) == 2  # 이상 항목 제외
    assert b.items[0].item_id == "I1" and b.items[0].amount == 2
    assert b.items[0].base == 675 and b.items[0].disc == 405
    assert b.items[0].pct == 40  # 개별 할인율
    assert b.items[1].type_id == "T-spray"


def test_parse_bundles_multiple():
    # 동시 운영 번들 2개: 각각 파싱되고 만료시간 개별 유지.
    data = {"FeaturedBundle": {"Bundles": [
        _bundle_payload("B1", remaining=10800), _bundle_payload("B2", remaining=99999)]}}
    bs = parse_bundles(data)
    assert [b.data_asset_id for b in bs] == ["B1", "B2"]
    assert bs[0].remaining == 10800 and bs[1].remaining == 99999


def test_parse_bundles_absent():
    assert parse_bundles({}) == []
    assert parse_bundles({"FeaturedBundle": {"Bundle": None, "Bundles": None}}) == []


def test_missing_price_is_none_not_zero():
    data = {"SkinsPanelLayout": {"SingleItemOffers": ["a", "b"],
                                 "SingleItemStoreOffers": [{"OfferID": "b", "Cost": None}],
                                 "SingleItemOffersRemainingDurationInSeconds": 1}}
    assert [o.cost_vp for o in parse_storefront(data)[0]] == [None, None]
