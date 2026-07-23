import json
from src.store import parse_storefront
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
