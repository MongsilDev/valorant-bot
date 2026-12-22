import json
import re

import httpx
import pytest

from src.valapi import parse_skinlevel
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
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        self.last_params = params
        return _FakeResp(self._p, self.status)


class _DualSession:
    """valorant-api는 404, astra는 주어진 payload로 응답하는 세션."""

    def __init__(self, astra_payload):
        self._astra = astra_payload
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append((url, params, headers))
        if "astra.teamfortuna.xyz" in url:
            return _FakeResp(self._astra)
        return _FakeResp({"status": 404}, 404)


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
    def get(self, url, params=None, headers=None):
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
        def get(self, url, params=None, headers=None):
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
    # displayName이 None인 200 응답은 이름 미스로 취급해 item_id[:8] 폴백(None 이름 캐시 방지).
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"data": {"displayName": None, "displayIcon": "http://x/i.png"}})
    name, icon = valapi.resolve_item(
        sess, "e7c63390-eda7-46e0-bb7a-a6abdacd2433", "ABCDEFGH1", lang="ko-KR")
    assert name == "ABCDEFGH" and icon == ""
    # 폴백은 영구 캐시하지 않음: 다음 조회에서 재시도 가능해야 함(캐시 오염 방지).
    assert not (tmp_path / "meta_ko-KR_ABCDEFGH1.json").exists()


def test_resolve_item_does_not_cache_transient_404(tmp_path, monkeypatch):
    # 신규 아이템이 아직 valorant-api에 없을 때(404) 폴백을 반환하되 캐시 안 함.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"status": 404}, status=404)
    name, icon = valapi.resolve_item(
        sess, "e7c63390-eda7-46e0-bb7a-a6abdacd2433", "NEWITEM12", lang="ko-KR")
    assert name == "NEWITEM1" and icon == ""
    assert not (tmp_path / "meta_ko-KR_NEWITEM12.json").exists()


def test_resolve_falls_back_to_astra_and_caches(tmp_path, monkeypatch):
    # valorant-api가 신 패치 데이터를 아직 수록 안 했을 때(404) Astra에서 해석.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _DualSession({"data": {
        "uuid": "NEW1", "displayName": "네오 프런티어 올가미", "displayIcon": "http://x/i.png"}})
    meta = valapi.resolve(sess, "NEW1", lang="ko-KR")
    assert meta.name == "네오 프런티어 올가미"
    assert meta.icon == "http://x/i.png"
    assert (tmp_path / "skin_ko-KR_NEW1.json").exists()  # 성공 응답은 소스 무관 캐시


def test_astra_request_follows_official_usage(tmp_path, monkeypatch):
    # Astra 요구: {AppName}/{Version} 형식 User-Agent, 필요한 locale만 요청.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _DualSession({"data": {"uuid": "NEW2", "displayName": "n", "displayIcon": ""}})
    valapi.resolve(sess, "NEW2", lang="ko-KR")
    astra_calls = [c for c in sess.calls if "astra.teamfortuna.xyz" in c[0]]
    assert len(astra_calls) == 1
    url, params, headers = astra_calls[0]
    assert url == "https://astra.teamfortuna.xyz/v1/weapons/skinlevels/NEW2"
    assert params == {"language": "ko-KR"}
    assert re.match(r"^[A-Za-z0-9-]+/[\d.]+$", headers["User-Agent"])


def test_resolve_item_falls_back_to_astra(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _DualSession({"data": {"displayName": "프런티어, V26 카드", "displayIcon": "http://x/c.png"}})
    name, icon = valapi.resolve_item(
        sess, "3f296c07-64c3-494c-923b-fe692a4fa1bd", "NEWCARD1", lang="ko-KR")
    assert name == "프런티어, V26 카드" and icon == "http://x/c.png"
    assert (tmp_path / "meta_ko-KR_NEWCARD1.json").exists()


def test_resolve_bundle_falls_back_to_astra(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _DualSession({"data": {"displayName": "역습: 네오 프런티어", "displayIcon": "http://x/b.png"}})
    name, icon = valapi.resolve_bundle(sess, "NEWBUNDLE1", lang="ko-KR")
    assert name == "역습: 네오 프런티어" and icon == "http://x/b.png"


def test_astra_not_called_when_primary_succeeds(tmp_path, monkeypatch):
    # Astra 사용 수칙: 1차 소스로 해석되면 Astra에 요청을 보내지 않는다.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"data": {"uuid": "U9", "displayName": "리버 밴달", "displayIcon": ""}})
    valapi.resolve(sess, "U9", lang="ko-KR")
    valapi.resolve_item(sess, "e7c63390-eda7-46e0-bb7a-a6abdacd2433", "U10", lang="ko-KR")
    assert not any("astra" in c[0] for c in sess.calls)


def test_standard_maps_filters_and_caches(tmp_path, monkeypatch):
    # tacticalDescription 없는 맵(난투/사격장)은 제외, 목록은 언어별 TTL 캐시.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    calls = {"n": 0}

    class _S:
        def get(self, url, params=None, headers=None):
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
        valapi._TTL_MEMO.clear()  # 모듈 전역 캐시 격리


def test_tier_info_rebuilds_on_miss(tmp_path, monkeypatch):
    # 인덱스에 없는 uuid(신규 패치 스킨)는 쿨다운 지났으면 재빌드 후 재조회.
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    calls = {"n": 0}

    def _build(s):
        calls["n"] += 1
        return {"L1": {"c": 1, "n": "a", "i": ""}, "L2": {"c": 2, "n": "b", "i": ""}}

    monkeypatch.setattr(valapi, "build_tier_index", _build)
    valapi._TIER_MEMO = {"L1": {"c": 1, "n": "a", "i": ""}}
    valapi._TIER_BUILT_AT = 0.0  # 쿨다운 경과 상태
    try:
        assert valapi.tier_info(None, "L2") == {"c": 2, "n": "b", "i": ""}  # 미스 시 재빌드로 발견
        assert calls["n"] == 1
        assert valapi.tier_info(None, "L3") is None  # 쿨다운 내 재미스는 재빌드 안 함
        assert calls["n"] == 1
    finally:
        valapi._TIER_MEMO = None
        valapi._TIER_BUILT_AT = 0.0


def test_ttl_list_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    sess = _FakeSession({"status": 200, "data": [{"uuid": "set-1", "tiers": []}]})
    try:
        assert valapi.tier_sets(sess) == [{"uuid": "set-1", "tiers": []}]
        assert valapi.tier_sets(sess) == [{"uuid": "set-1", "tiers": []}]
        assert len(sess.calls) == 1  # 두 번째는 캐시
        # 프로세스 재시작(메모 초기화) 후에도 TTL 안이면 파일 캐시로 네트워크 요청 없음.
        valapi._TTL_MEMO.clear()
        assert valapi.tier_sets(sess) == [{"uuid": "set-1", "tiers": []}]
        assert len(sess.calls) == 1
    finally:
        valapi._TTL_MEMO.clear()


def test_ttl_list_keys_are_distinct(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    sess = _FakeSession({"status": 200, "data": [{"uuid": "x"}]})
    try:
        valapi.tier_sets(sess)
        valapi.seasons(sess)
        valapi.competitive_seasons(sess)
        assert len(sess.calls) == 3  # 서로 캐시 공유 안 함
        assert sess.calls[1][1] == {"language": "ko-KR"}    # seasons는 ko-KR
        assert sess.calls[2][1] == {}                        # competitive는 언어 없음
    finally:
        valapi._TTL_MEMO.clear()


def test_hex_color():
    assert valapi._hex_color("bb3d65ff") == 0xBB3D65  # RGBA hex 앞 6자리
    assert valapi._hex_color("") is None
    assert valapi._hex_color("nothex") is None


def test_title_text(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"data": {"displayName": "칭호", "titleText": "전장의 지배자"}})
    assert valapi.title_text(sess, "t-uuid") == "전장의 지배자"
    assert valapi.title_text(sess, "") == ""  # 미장착
    sess404 = _FakeSession({"status": 404}, status=404)
    assert valapi.title_text(sess404, "t-miss") == ""


def test_card_arts(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    sess = _FakeSession({"data": {
        "displayName": "카드", "displayIcon": "http://icon", "wideArt": "http://wide"}})
    assert valapi.card_arts(sess, "card-uuid") == {"icon": "http://icon", "wide": "http://wide"}
    assert valapi.card_arts(sess, "") == {"icon": "", "wide": ""}
    sess404 = _FakeSession({"status": 404}, status=404)
    assert valapi.card_arts(sess404, "miss") == {"icon": "", "wide": ""}
    assert not (tmp_path / "card_miss.json").exists()  # 실패는 캐시 안 함


def test_client_version_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    calls = {"n": 0}

    class _S:
        def get(self, url, params=None, headers=None):
            calls["n"] += 1
            return _FakeResp({"data": {"riotClientVersion": "1.2.3"}})

    s = _S()
    assert valapi.client_version(s) == "1.2.3"
    assert valapi.client_version(s) == "1.2.3"
    assert calls["n"] == 1  # 두 번째 호출은 네트워크 요청 없음(캐시)
    # 프로세스 재시작(메모 초기화) 후에도 TTL 안이면 파일 캐시로 네트워크 요청 없음.
    valapi._TTL_MEMO.clear()
    assert valapi.client_version(s) == "1.2.3"
    assert calls["n"] == 1


class _DownSession:
    """valorant-api는 접속 실패, astra는 경로별 payload로 응답(없으면 역시 접속 실패)."""

    def __init__(self, astra=None):
        self._astra = astra or {}
        self.calls = []

    def get(self, url, params=None, headers=None):
        self.calls.append(url)
        for path, payload in self._astra.items():
            if url == f"https://astra.teamfortuna.xyz/v1/{path}":
                return _FakeResp({"data": payload})
        raise httpx.ConnectError("down")


def test_connect_error_falls_back_to_astra(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    s = _DownSession({
        "weapons/skinlevels/U1": {"uuid": "U1", "displayName": "리버 밴달", "displayIcon": "i"},
        "version": {"riotClientVersion": "9.9"},
        "maps": [{"displayName": "어센트", "tacticalDescription": "A/B", "listViewIcon": "i"}],
        "seasons": [{"uuid": "x"}],
    })
    try:
        assert valapi.resolve(s, "U1").name == "리버 밴달"
        assert valapi.client_version(s) == "9.9"
        assert valapi.standard_maps(s) == [{"name": "어센트", "icon": "i"}]
        assert valapi.seasons(s) == [{"uuid": "x"}]
    finally:
        valapi._TTL_MEMO.clear()


def test_all_sources_down_uses_expired_value(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    valapi._TTL_MEMO.clear()
    (tmp_path / "client_version.json").write_text(json.dumps({"v": "1.0", "t": 1.0}))
    try:
        assert valapi.client_version(_DownSession()) == "1.0"
        with pytest.raises(RuntimeError):
            valapi.seasons(_DownSession())
        assert valapi.resolve(_DownSession(), "ABCDEFGH1").name == "ABCDEFGH"
    finally:
        valapi._TTL_MEMO.clear()


def test_broken_cache_files_are_refetched(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    for name in ("skin_ko-KR_U1", "meta_ko-KR_U1", "card_U1", "tier_index_v2"):
        (tmp_path / f"{name}.json").write_text("{")
    sess = _FakeSession({"data": {"uuid": "U1", "displayName": "이름", "displayIcon": "i"}})
    assert valapi.resolve(sess, "U1").name == "이름"
    assert valapi.resolve_bundle(sess, "U1") == ("이름", "i")
    assert valapi.card_arts(sess, "U1") == {"icon": "i", "wide": ""}
    monkeypatch.setattr(valapi, "_TIER_MEMO", None)
    monkeypatch.setattr(valapi, "_TIER_BUILT_AT", 0.0)
    assert valapi.tier_color(_TierSession(), "L1") == 0x5a9fe2


def test_tier_color_survives_outage_and_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(valapi, "_TIER_MEMO", None)
    monkeypatch.setattr(valapi, "_TIER_BUILT_AT", 0.0)
    clock = {"t": 1_000_000.0}
    monkeypatch.setattr(valapi.time, "time", lambda: clock["t"])
    assert valapi.tier_color(_DownSession(), "L1") is None
    assert valapi.tier_color(_TierSession(), "L1") is None  # 재시도 간격 안
    clock["t"] += valapi._TIER_RETRY + 1
    assert valapi.tier_color(_TierSession(), "L1") == 0x5a9fe2


def test_unwritable_cache_dir_keeps_result(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("")
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(blocker))
    sess = _FakeSession({"data": {"uuid": "U1", "displayName": "이름", "displayIcon": ""}})
    assert valapi.resolve(sess, "U1").name == "이름"
