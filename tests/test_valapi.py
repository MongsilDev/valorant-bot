import json
from src.valapi import parse_skinlevel
from src.models import SkinMeta


def test_parse_skinlevel():
    data = json.load(open("tests/fixtures/skinlevel.json"))
    meta = parse_skinlevel(data)
    assert isinstance(meta, SkinMeta)
    assert meta.name == "Reaver Vandal"
    assert meta.uuid == "e5b3f6d0-0000-0000-0000-000000000000"
    assert meta.icon.endswith("displayicon.png")
