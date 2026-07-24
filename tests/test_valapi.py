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


def test_parse_skinlevel_falls_back_on_null_name():
    # displayName이 null이면 SkinMeta 검증 크래시 없이 uuid[:8] 폴백.
    meta = parse_skinlevel({"data": {
        "uuid": "ABCDEFGH1234", "displayName": None, "displayIcon": "http://x/i.png"}})
    assert meta.name == "ABCDEFGH" and meta.icon == "http://x/i.png"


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


def test_build_tier_index_tolerates_bad_highlight_color():
    # highlightColor가 빈 문자열이어도 int("",16) 크래시 없이 0으로 폴백.
    class _S:
        def get(self, url, params=None):
            if "contenttiers" in url:
                data = [{"uuid": "T1", "highlightColor": "", "devName": "Free",
                         "displayName": "무료", "displayIcon": ""}]
            else:
                data = [{"contentTierUuid": "T1", "levels": [{"uuid": "L1"}]}]
            return _FakeResp({"data": data})
    idx = valapi.build_tier_index(_S())
    assert idx["L1"]["c"] == 0


def test_atomic_write_json_roundtrip_and_replace(tmp_path):
    p = str(tmp_path / "x.json")
    valapi._atomic_write_json(p, {"a": 1})
    assert json.load(open(p)) == {"a": 1}
    valapi._atomic_write_json(p, {"a": 2})  # 원자적 교체
    assert json.load(open(p)) == {"a": 2}


def test_resolve_item_falls_back_when_no_display_name(tmp_path, monkeypatch):
    # displayName이 None인 200 응답 → 이름 미스로 취급 → item_id[:8] 폴백(None 이름 캐시 방지).
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"data": {"displayName": None, "displayIcon": "http://x/i.png"}})
    name, icon = valapi.resolve_item(
        sess, "e7c63390-eda7-46e0-bb7a-a6abdacd2433", "ABCDEFGH1", lang="ko-KR")
    assert name == "ABCDEFGH" and icon == ""
    # 폴백은 영구 캐시하지 않음 — 다음 조회에서 재시도 가능해야 함(캐시 오염 방지).
    assert not (tmp_path / "meta_ko-KR_ABCDEFGH1.json").exists()


def test_resolve_item_does_not_cache_transient_404(tmp_path, monkeypatch):
    # 신규 아이템이 아직 valorant-api에 없을 때(404) 폴백을 반환하되 캐시 안 함.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"status": 404}, status=404)
    name, icon = valapi.resolve_item(
        sess, "e7c63390-eda7-46e0-bb7a-a6abdacd2433", "NEWITEM12", lang="ko-KR")
    assert name == "NEWITEM1" and icon == ""
    assert not (tmp_path / "meta_ko-KR_NEWITEM12.json").exists()


def test_standard_maps_filters_and_caches():
    # tacticalDescription 없는 맵(난투/사격장)은 제외, 목록은 언어별 TTL 캐시.
    valapi._MAPS_CACHE.clear()
    calls = {"n": 0}

    class _S:
        def get(self, url, params=None):
            calls["n"] += 1
            return _FakeResp({"data": [
                {"displayName": "어센트", "tacticalDescription": "A/B", "listViewIcon": "http://i/a"},
                {"displayName": "사격장", "tacticalDescription": None, "listViewIcon": "http://i/r"},
            ]})

    s = _S()
    try:
        maps = valapi.standard_maps(s)
        assert maps == [{"name": "어센트", "icon": "http://i/a"}]
        assert valapi.standard_maps(s) == maps and calls["n"] == 1  # 두 번째는 캐시
        valapi.standard_maps(s, lang="en-US")
        assert calls["n"] == 2  # 언어가 다르면 캐시 공유 안 함
    finally:
        valapi._MAPS_CACHE.clear()  # 모듈 전역 캐시 오염 방지


def test_tier_info_rebuilds_on_miss(tmp_path, monkeypatch):
    # 인덱스에 없는 uuid(신규 패치 스킨) → 쿨다운 지났으면 재빌드 후 재조회.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    calls = {"n": 0}

    def _build(s):
        calls["n"] += 1
        return {"L1": {"c": 1, "n": "a", "i": ""}, "L2": {"c": 2, "n": "b", "i": ""}}

    monkeypatch.setattr(valapi, "build_tier_index", _build)
    valapi._TIER_MEMO = {"L1": {"c": 1, "n": "a", "i": ""}}
    valapi._TIER_BUILT_AT = 0.0  # 쿨다운 경과 상태
    try:
        assert valapi.tier_info(None, "L2") == {"c": 2, "n": "b", "i": ""}  # 미스 → 재빌드로 발견
        assert calls["n"] == 1
        assert valapi.tier_info(None, "L3") is None  # 쿨다운 내 재미스는 재빌드 안 탐
        assert calls["n"] == 1
    finally:
        valapi._TIER_MEMO = None
        valapi._TIER_BUILT_AT = 0.0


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
