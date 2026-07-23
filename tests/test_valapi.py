import json
from src.valapi import parse_skinlevel, _cache_path
from src import valapi
from src.models import SkinMeta


def test_parse_skinlevel():
    data = json.load(open("tests/fixtures/skinlevel.json"))
    meta = parse_skinlevel(data)
    assert isinstance(meta, SkinMeta)
    assert meta.name == "Reaver Vandal"
    assert meta.uuid == "e5b3f6d0-0000-0000-0000-000000000000"
    assert meta.icon.endswith("displayicon.png")


def test_cache_path_is_language_scoped():
    p_ko = _cache_path("ABC", "ko-KR")
    p_en = _cache_path("ABC", "en-US")
    assert p_ko != p_en
    assert p_ko.endswith("skin_ko-KR_ABC.json")


class _FakeResp:
    def __init__(self, payload):
        self._p = payload

    def json(self):
        return self._p


class _FakeSession:
    def __init__(self, payload):
        self._p = payload
        self.last_params = None

    def get(self, url, params=None):
        self.last_params = params
        return _FakeResp(self._p)


def test_resolve_passes_language_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    payload = {"data": {"uuid": "U1", "displayName": "리버 밴달", "displayIcon": "http://x/i.png"}}
    sess = _FakeSession(payload)
    meta = valapi.resolve(sess, "U1", lang="ko-KR")
    assert meta.name == "리버 밴달"
    assert sess.last_params == {"language": "ko-KR"}
    assert (tmp_path / "skin_ko-KR_U1.json").exists()


class _TierSession:
    def get(self, url, params=None):
        if "contenttiers" in url:
            data = [{"uuid": "T1", "highlightColor": "5a9fe233"}]
        else:  # weapons/skins
            data = [{"contentTierUuid": "T1", "levels": [{"uuid": "L1"}, {"uuid": "L2"}]},
                    {"contentTierUuid": "UNKNOWN", "levels": [{"uuid": "L3"}]}]
        return _FakeResp({"data": data})


def test_build_tier_index_maps_level_to_color():
    idx = valapi.build_tier_index(_TierSession())
    assert idx["L1"] == 0x5a9fe2
    assert idx["L2"] == 0x5a9fe2
    assert "L3" not in idx  # 알 수 없는 티어는 제외
