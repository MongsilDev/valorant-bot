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
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status

    def json(self):
        return self._p


class _FakeSession:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status = status
        self.last_params = None

    def get(self, url, params=None):
        self.last_params = params
        return _FakeResp(self._p, self.status)


def test_resolve_passes_language_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    payload = {"data": {"uuid": "U1", "displayName": "리버 밴달", "displayIcon": "http://x/i.png"}}
    sess = _FakeSession(payload)
    meta = valapi.resolve(sess, "U1", lang="ko-KR")
    assert meta.name == "리버 밴달"
    assert sess.last_params == {"language": "ko-KR"}
    assert (tmp_path / "skin_ko-KR_U1.json").exists()


def test_resolve_falls_back_and_skips_cache_on_error(tmp_path, monkeypatch):
    # 비200(404 등)이면 폴백 SkinMeta 반환 + 에러응답을 캐시에 쓰지 않음(오염 방지).
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"status": 404, "error": "not found"}, status=404)
    meta = valapi.resolve(sess, "BADUUID12", lang="ko-KR")
    assert meta.name == "BADUUID1"  # uuid[:8] 폴백
    assert meta.icon == ""
    assert not (tmp_path / "skin_ko-KR_BADUUID12.json").exists()  # 캐시 안 함


class _TierSession:
    def get(self, url, params=None):
        if "contenttiers" in url:
            data = [{"uuid": "T1", "highlightColor": "5a9fe233",
                     "devName": "Deluxe", "displayName": "디럭스 에디션", "displayIcon": "http://ic"}]
        else:  # weapons/skins
            data = [{"contentTierUuid": "T1", "levels": [{"uuid": "L1"}, {"uuid": "L2"}]},
                    {"contentTierUuid": "UNKNOWN", "levels": [{"uuid": "L3"}]}]
        return _FakeResp({"data": data})


def test_build_tier_index_maps_level_to_tier():
    idx = valapi.build_tier_index(_TierSession())
    assert idx["L1"]["c"] == 0x5a9fe2
    assert idx["L1"]["n"] == "디럭스"       # " 에디션" 접미사 제거
    assert idx["L2"]["i"] == "http://ic"
    assert "L3" not in idx  # 알 수 없는 티어는 제외


def test_client_version_is_cached():
    valapi._VERSION_CACHE["v"] = None
    valapi._VERSION_CACHE["t"] = 0.0
    calls = {"n": 0}

    class _R:
        def json(self):
            return {"data": {"riotClientVersion": "1.2.3"}}

    class _S:
        def get(self, url, params=None):
            calls["n"] += 1
            return _R()

    s = _S()
    assert valapi.client_version(s) == "1.2.3"
    assert valapi.client_version(s) == "1.2.3"
    assert calls["n"] == 1  # 두 번째 호출은 네트워크 안 탐(캐시)
