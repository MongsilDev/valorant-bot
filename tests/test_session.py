import asyncio

import pytest

from bot import session


class _DummySession:
    def close(self):
        pass


class _Offer:
    def __init__(self, uuid, vp):
        self.skin_uuid = uuid
        self.cost_vp = vp


def test_fetch_store_maps_offers_to_result(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())

    class _RA:
        def reauth(self, s, cookies):
            from src.models import TokenSet
            return TokenSet(access_token="AT",
                            cookies=[{"name": "ssid", "value": "ROT", "domain": "auth.riotgames.com"}])

        fetch_userinfo = staticmethod(
            lambda s, a: {"sub": "PU", "acct": {"game_name": "몽실", "tag_line": "KR1"}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "")

    monkeypatch.setattr(session, "riot_auth", _RA())

    from src.models import NightOffer, BundleData, BundleItem, AccessoryItem

    class _ST:
        fetch_storefront = staticmethod(lambda s, t, p, sh, v: {"raw": 1})
        parse_storefront = staticmethod(
            lambda raw: ([_Offer("U1", 1775), _Offer("U2", 875)], 3600))
        parse_night_market = staticmethod(
            lambda raw: ([NightOffer(skin_uuid="N1", base=875, disc=517, pct=41)], 7200))
        parse_bundles = staticmethod(
            lambda raw: [BundleData(data_asset_id="B1", base=2375, disc=1425, pct=40, remaining=10800,
                                    items=[BundleItem(type_id="T1", item_id="BI1", amount=2, base=675, disc=405)])])
        parse_accessory = staticmethod(
            lambda raw: ([AccessoryItem(type_id="T1", item_id="A1", kc=4000)], 14400))
        fetch_wallet = staticmethod(lambda s, t, p, sh, v: {"vp": 100, "kc": 200})
        fetch_player_card_id = staticmethod(lambda s, t, p, sh, v: "CARD1")

    monkeypatch.setattr(session, "store", _ST())

    class _VA:
        client_version = staticmethod(lambda s: "1.0")

        @staticmethod
        def resolve(s, uuid, lang="ko-KR"):
            from src.models import SkinMeta
            return SkinMeta(uuid=uuid, name=f"스킨-{uuid}", icon=f"ic-{uuid}")

        tier_color = staticmethod(lambda s, uuid: 0x112233 if uuid in ("U1", "N1") else None)
        resolve_bundle = staticmethod(lambda s, aid: ("매치데이", "bicon"))
        resolve_item = staticmethod(lambda s, t, i: ("스프레이", "aicon"))
        CARD_TYPE_ID = "T-card"

    monkeypatch.setattr(session, "valapi", _VA())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)

    res = asyncio.run(session.fetch_store("SSID"))
    assert [sk.name for sk in res.skins] == ["스킨-U1", "스킨-U2"]
    assert res.skins[0].cost_vp == 1775
    assert res.skins[1].icon == "ic-U2"
    assert res.skins[0].tier_color == 0x112233
    assert res.skins[1].tier_color is None
    assert res.riot_id == "몽실#KR1"
    assert res.vp == 100 and res.kc == 200  # 지갑 잔액
    assert res.card_icon == "aicon"  # 장착 플레이어 카드 아이콘(resolve_item 경유)
    # 야시장: 이름, 할인, 티어색(스킨이므로 적용)
    assert res.night_market[0].name == "스킨-N1" and res.night_market[0].disc == 517
    assert res.night_market[0].tier_color == 0x112233
    # 번들 / 장식
    assert len(res.bundles) == 1
    b = res.bundles[0]
    assert b.name == "매치데이"
    # 번들 구성 상세: resolve_item으로 이름, 아이콘 해석 + 수량/개별가 유지
    assert len(b.items) == 1
    assert b.items[0].name == "스프레이" and b.items[0].icon == "aicon"
    assert b.items[0].amount == 2 and b.items[0].disc == 405
    assert res.accessory[0].name == "스프레이"
    # 상점별 만료시간이 전부 다름 (각각 분 올림, 번들은 번들별 reset_unix)
    assert res.reset_unix == 4620      # daily 1000+3600
    assert res.night_reset == 8220     # 1000+7200
    assert b.reset_unix == 11820       # 1000+10800
    assert res.accessory_reset == 15420  # 1000+14400
    assert len({res.reset_unix, res.night_reset, b.reset_unix, res.accessory_reset}) == 4
    # 재인증으로 회전된 쿠키가 재저장용으로 결과에 실려온다
    assert res.cookies[0]["value"] == "ROT"


def test_fetch_account_summary(monkeypatch):
    # /계정 요약: Riot ID + 서버 + 프로필 카드.
    class _S:
        def close(self):
            pass

    monkeypatch.setattr(session, "new_session", lambda: _S())

    class _RA:
        def reauth(self, s, cookies):
            from src.models import TokenSet
            return TokenSet(access_token="AT",
                            cookies=[{"name": "ssid", "value": "ROT", "domain": "auth.riotgames.com"}])
        fetch_userinfo = staticmethod(
            lambda s, a: {"sub": "PU", "acct": {"game_name": "몽실", "tag_line": "KR1"}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "")

    class _ST:
        fetch_player_card_id = staticmethod(lambda s, t, p, sh, v: "C1")

    class _VA:
        client_version = staticmethod(lambda s: "1.0")
        resolve_item = staticmethod(lambda s, t, i: ("카드", "cicon"))
        CARD_TYPE_ID = "T-card"

    monkeypatch.setattr(session, "riot_auth", _RA())
    monkeypatch.setattr(session, "store", _ST())
    monkeypatch.setattr(session, "valapi", _VA())
    a = asyncio.run(session.fetch_account("SSID"))
    assert a.riot_id == "몽실#KR1" and a.shard == "kr" and a.card_icon == "cicon"
    assert a.cookies[0]["value"] == "ROT"  # 회전 쿠키 전달


def test_fetch_store_reauth_fail_raises(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())

    class _RA:
        def reauth(self, s, cookies):
            raise ValueError("expired")

    monkeypatch.setattr(session, "riot_auth", _RA())
    with pytest.raises(session.SessionExpired):
        asyncio.run(session.fetch_store("SSID"))


def test_exchange_returns_cookies(monkeypatch):
    from src.models import TokenSet

    class _RA:
        exchange_login_token = staticmethod(lambda tok: TokenSet(
            access_token="AT", ssid="S",
            cookies=[{"name": "ssid", "value": "S", "domain": "d"}]))

    monkeypatch.setattr(session, "riot_auth", _RA())
    assert asyncio.run(session.exchange("LT"))[0]["value"] == "S"


def test_riot_logout_swallows_errors(monkeypatch):
    # 서버측 로그아웃은 best-effort: 실패해도 예외가 밖으로 새지 않는다.
    class _S:
        cookies = None

        def get(self, url):
            raise RuntimeError("down")

        def close(self):
            pass

    monkeypatch.setattr(session, "new_session", lambda: _S())

    class _RA:
        @staticmethod
        def load_cookies(s, cookies):
            pass

    monkeypatch.setattr(session, "riot_auth", _RA())
    asyncio.run(session.riot_logout("SSID"))  # 예외 없이 통과하면 성공


def test_exchange_without_ssid_raises(monkeypatch):
    from src.models import TokenSet

    class _RA:
        exchange_login_token = staticmethod(lambda tok: TokenSet(access_token="AT"))

    monkeypatch.setattr(session, "riot_auth", _RA())
    with pytest.raises(session.StoreError):
        asyncio.run(session.exchange("LT"))


def _core_stubs(monkeypatch):
    """오늘의 상점(핵심)만 성공하는 최소 스텁: 선택 상점 격리 테스트용."""
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())

    class _RA:
        def reauth(self, s, ssid):
            from src.models import TokenSet
            return TokenSet(access_token="AT")
        fetch_userinfo = staticmethod(lambda s, a: {"sub": "PU", "acct": {}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "")

    monkeypatch.setattr(session, "riot_auth", _RA())

    class _VA:
        client_version = staticmethod(lambda s: "1.0")

        @staticmethod
        def resolve(s, uuid, lang="ko-KR"):
            from src.models import SkinMeta
            return SkinMeta(uuid=uuid, name=f"스킨-{uuid}", icon="")
        tier_color = staticmethod(lambda s, uuid: None)

    monkeypatch.setattr(session, "valapi", _VA())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)


def test_optional_store_failure_keeps_daily(monkeypatch):
    # 지갑/야시장 등 선택 상점이 터져도 핵심 daily는 그대로 반환되어야 한다(부분 성공).
    _core_stubs(monkeypatch)

    def _boom(*a, **k):
        raise RuntimeError("500")

    class _ST:
        fetch_storefront = staticmethod(lambda s, t, p, sh, v: {"raw": 1})
        parse_storefront = staticmethod(lambda raw: ([_Offer("U1", 1775)], 3600))
        parse_night_market = staticmethod(_boom)   # 야시장 파싱 실패
        parse_bundles = staticmethod(lambda raw: [])
        parse_accessory = staticmethod(lambda raw: ([], 0))
        fetch_wallet = staticmethod(_boom)         # 지갑 조회 실패

    monkeypatch.setattr(session, "store", _ST())
    res = asyncio.run(session.fetch_store("SSID"))
    assert [sk.name for sk in res.skins] == ["스킨-U1"]  # 핵심 유지
    assert res.night_market == [] and res.vp == 0 and res.kc == 0  # 선택 실패는 생략


def test_client_version_failure_is_store_error_not_expired(monkeypatch):
    # client_version(서드파티 valorant-api) 스키마 이상은 ssid 만료가 아니므로 StoreError(재로그인 유도 금지).
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())

    class _RA:
        def reauth(self, s, ssid):
            from src.models import TokenSet
            return TokenSet(access_token="AT")
        fetch_userinfo = staticmethod(lambda s, a: {"sub": "PU", "acct": {}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "")

    monkeypatch.setattr(session, "riot_auth", _RA())

    def _boom(*a, **k):
        raise KeyError("riotClientVersion")

    class _VA:
        client_version = staticmethod(_boom)

    monkeypatch.setattr(session, "valapi", _VA())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)
    with pytest.raises(session.StoreError):
        asyncio.run(session.fetch_store("SSID"))


def test_missing_auth_field_raises_session_expired(monkeypatch):
    # 200이지만 userinfo에 sub가 없으면(=만료 추정) SessionExpired로 재로그인 유도.
    _core_stubs(monkeypatch)

    class _RA:
        def reauth(self, s, ssid):
            from src.models import TokenSet
            return TokenSet(access_token="AT")
        fetch_userinfo = staticmethod(lambda s, a: {})  # sub 누락
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "")

    monkeypatch.setattr(session, "riot_auth", _RA())
    with pytest.raises(session.SessionExpired):
        asyncio.run(session.fetch_store("SSID"))


def _cache_stubs(monkeypatch, counters):
    """토큰 캐시 검증용 최소 스텁: reauth 횟수를 센다."""
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())

    class _RA:
        def reauth(self, s, cookies):
            counters["reauth"] += 1
            from src.models import TokenSet
            return TokenSet(access_token="AT",
                            cookies=[{"name": "ssid", "value": "ROT", "domain": "d"}])
        fetch_userinfo = staticmethod(lambda s, a: {"sub": "PU", "acct": {}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "PU")

    class _ST:
        fetch_storefront = staticmethod(lambda s, t, p, sh, v: {"raw": 1})
        parse_storefront = staticmethod(lambda raw: ([], 3600))
        parse_night_market = staticmethod(lambda raw: None)
        parse_bundles = staticmethod(lambda raw: [])
        parse_accessory = staticmethod(lambda raw: ([], 0))
        fetch_wallet = staticmethod(lambda s, t, p, sh, v: {"vp": 0, "kc": 0})
        fetch_player_card_id = staticmethod(lambda s, t, p, sh, v: "")

    class _VA:
        client_version = staticmethod(lambda s: "1.0")
        CARD_TYPE_ID = "T"
        resolve_item = staticmethod(lambda s, t, i: ("", ""))

    monkeypatch.setattr(session, "riot_auth", _RA())
    monkeypatch.setattr(session, "store", _ST())
    monkeypatch.setattr(session, "valapi", _VA())


def test_token_cache_skips_reauth_within_ttl(monkeypatch):
    session._TOKEN_CACHE.clear()
    counters = {"reauth": 0}
    _cache_stubs(monkeypatch, counters)
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)
    try:
        r1 = asyncio.run(session.fetch_store([{"name": "ssid", "value": "S1"}]))
        assert counters["reauth"] == 1
        # 다음 조회는 DB에 재저장된 회전 쿠키로 온다 → 캐시 히트로 재인증 생략.
        r2 = asyncio.run(session.fetch_store(r1.cookies))
        assert counters["reauth"] == 1
        assert r2.cookies == []  # 캐시 경로는 쿠키 회전이 없어 재저장도 생략된다
    finally:
        session._TOKEN_CACHE.clear()


def test_token_cache_expires_after_ttl(monkeypatch):
    session._TOKEN_CACHE.clear()
    counters = {"reauth": 0}
    _cache_stubs(monkeypatch, counters)
    clock = {"t": 1000.0}
    monkeypatch.setattr(session.time, "time", lambda: clock["t"])
    try:
        r1 = asyncio.run(session.fetch_store([{"name": "ssid", "value": "S1"}]))
        clock["t"] += session._TOKEN_TTL + 1
        asyncio.run(session.fetch_store(r1.cookies))
        assert counters["reauth"] == 2
    finally:
        session._TOKEN_CACHE.clear()


def test_token_cache_falls_back_to_full_auth_on_failure(monkeypatch):
    session._TOKEN_CACHE.clear()
    counters = {"reauth": 0}
    _cache_stubs(monkeypatch, counters)
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)
    try:
        r1 = asyncio.run(session.fetch_store([{"name": "ssid", "value": "S1"}]))
        assert counters["reauth"] == 1

        def _boom(*a, **k):
            raise RuntimeError("401")

        monkeypatch.setattr(session.store, "fetch_storefront", _boom)
        # 캐시 경로 실패 → 캐시 버리고 전체 재인증으로 재시도(그쪽도 실패면 StoreError).
        with pytest.raises(session.StoreError):
            asyncio.run(session.fetch_store(r1.cookies))
        assert counters["reauth"] == 2
        # 재인증 자체는 성공했으므로 새 토큰이 다시 캐시돼 있어야 한다(다음 시도에 재사용).
        assert "ROT" in session._TOKEN_CACHE
    finally:
        session._TOKEN_CACHE.clear()
