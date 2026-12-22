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
        fetch_loadout_identity = staticmethod(lambda s, t, p, sh, v: {"card": "CARD1", "title": ""})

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
    # 재인증으로 회전된 쿠키가 재저장용으로 결과에 포함된다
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
        fetch_loadout_identity = staticmethod(lambda s, t, p, sh, v: {"card": "C1", "title": ""})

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
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())
    cookies, ident = asyncio.run(session.exchange("LT"))
    assert cookies[0]["value"] == "S"
    assert ident == {}  # identity 조회 실패는 백필로 대체(best-effort)


MMR = {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": {
    "act-cur": {"CompetitiveTier": 24, "RankedRating": 87, "LeaderboardRank": 0,
                "NumberOfWins": 18, "NumberOfGames": 31, "WinsByTier": {"24": 18}},
}}}}
SEASONS = [
    {"uuid": "ep", "displayName": "V26", "type": None, "parentUuid": None,
     "startTime": "1970-01-01T00:00:00Z", "endTime": "2100-01-01T00:00:00Z"},
    {"uuid": "act-cur", "displayName": "액트 IV", "type": "EAresSeasonType::Act",
     "parentUuid": "ep", "startTime": "1970-01-01T00:00:00Z",
     "endTime": "2100-01-01T00:00:00Z"},
]
COMP_SEASONS = [{"seasonUuid": "act-cur", "competitiveTiersUuid": "set-cur",
                 "startTime": "1970-01-01T00:00:00Z"}]
TIER_SETS = [{"uuid": "set-cur", "tiers": [
    {"tier": 0, "tierName": "랭크 없음", "division": "ECompetitiveDivision::UNRANKED",
     "largeIcon": "http://t0", "color": ""},
    {"tier": 24, "tierName": "불멸 1", "division": "ECompetitiveDivision::IMMORTAL",
     "largeIcon": "http://t24", "color": "bb3d65ff"},
]}]


def _profile_env(monkeypatch, counters):
    """fetch_profile 오케스트레이션 스텁. 네트워크 호출 전부 대체, 순수 파서는 실물."""
    session._TOKEN_CACHE.clear()
    session._PROFILE_CACHE.clear()
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)

    class _RA:
        def reauth(self, s, cookies):
            from src.models import TokenSet
            return TokenSet(access_token="AT",
                            cookies=[{"name": "ssid", "value": "ROT", "domain": "d"}])
        fetch_userinfo = staticmethod(
            lambda s, a: {"sub": "PU", "acct": {"game_name": "나", "tag_line": "KR1"}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "PU")

    monkeypatch.setattr(session, "riot_auth", _RA())

    def _mmr(s, t, puuid, shard, ver):
        counters["mmr"] += 1
        counters["mmr_shard"] = shard
        return MMR

    def _level(s, t, puuid, shard, ver):
        counters["level"] += 1
        return 142

    pr = session.profile
    monkeypatch.setattr(pr, "fetch_mmr", _mmr)
    monkeypatch.setattr(pr, "fetch_level", _level)
    monkeypatch.setattr(pr, "fetch_match_ids",
                        lambda s, t, p, sh, v, q="": ["m1", "m2"])
    monkeypatch.setattr(pr, "fetch_match_player",
                        lambda s, t, m, p, sh, v: {"k": 10, "d": 5, "score": 2500,
                                                   "rounds": 10, "dmg": 1500,
                                                   "head": 10, "body": 30, "leg": 0,
                                                   "res": "w", "t": 9, "card": "mcard",
                                                   "title": "mtitle", "lvl": 33})
    monkeypatch.setattr(pr, "load_match_cache", lambda p: {})
    monkeypatch.setattr(pr, "save_match_cache", lambda p, e: None)
    monkeypatch.setattr(pr, "resolve_alias", lambda s, a, n, t: "OTHER")
    monkeypatch.setattr(pr, "fetch_names",
                        lambda s, t, ps, sh, v: {p: "남#KR1" for p in ps})

    class _ST:
        fetch_loadout_identity = staticmethod(
            lambda s, t, p, sh, v: {"card": "card-1", "title": "title-1"})

    class _VA:
        client_version = staticmethod(lambda s: "1.0")
        seasons = staticmethod(lambda s: SEASONS)
        competitive_seasons = staticmethod(lambda s: COMP_SEASONS)
        tier_sets = staticmethod(lambda s: TIER_SETS)
        title_text = staticmethod(lambda s, u: "타이틀" if u else "")
        card_arts = staticmethod(
            lambda s, u: {"icon": f"icon-{u}", "wide": f"wide-{u}"} if u
            else {"icon": "", "wide": ""})
        _hex_color = staticmethod(session.valapi._hex_color)

    monkeypatch.setattr(session, "store", _ST())
    monkeypatch.setattr(session, "valapi", _VA())


def test_fetch_profile_self(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    r = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}]))
    assert r.riot_id == "나#KR1" and r.puuid == "PU" and r.shard == "kr"
    assert r.tier == 24 and r.tier_name == "불멸 1" and r.rr == 87
    assert r.tier_icon == "http://t24" and r.tier_color == 0xBB3D65
    assert r.games == 31 and r.wins == 18
    assert r.level == 142                       # 본인은 account-xp
    assert r.title == "타이틀"
    assert r.card_icon == "icon-card-1" and r.card_wide == "wide-card-1"  # 로드아웃 카드
    assert r.peak_name == "불멸 1" and r.peak_season == "V26 액트 IV"
    assert r.act_label == "V26 액트 IV"
    assert r.stats["games"] == 2 and r.stats["kd"] == 2.0  # 20킬 10데스
    assert r.stats["adr"] == 150.0 and r.stats["acs"] == 250.0
    assert r.results == ["w", "w"]  # 승패 도트용, 최신 먼저
    assert r.cookies and r.cookies[0]["value"] == "ROT"  # 회전 쿠키 재저장용


def test_fetch_profile_cache_hit_skips_refetch(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    r1 = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}]))
    r2 = asyncio.run(session.fetch_profile(r1.cookies))
    assert counters["mmr"] == 1        # 30분 TTL 캐시 히트
    assert r2.cookies == []            # 캐시 경로는 쿠키 회전 재저장 불필요
    assert r2.tier == r1.tier


def test_fetch_profile_nickname_probes_shard(monkeypatch):
    # 오답 shard(kr)는 MMR 200 + 빈 데이터, match-history 404. 정답 ap는 MMR에 기록 있음.
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)

    def _mmr(s, t, puuid, shard, ver):
        counters["mmr"] += 1
        if shard == "kr":
            return {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": {}}}}
        counters["mmr_shard"] = shard
        return MMR

    def _ids(s, t, puuid, shard, ver, q=""):
        if shard == "kr":
            raise LookupError("match-history 404")
        return ["m1", "m2"]

    monkeypatch.setattr(session.profile, "fetch_mmr", _mmr)
    monkeypatch.setattr(session.profile, "fetch_match_ids", _ids)
    r = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="남#KR1"))
    assert r.puuid == "OTHER" and r.shard == "ap"   # kr 실패 후 ap에서 확보
    assert counters["level"] == 0                   # account-xp는 본인 전용이라 미호출
    assert r.level == 33                            # 타인 레벨은 최근 매치에서
    assert r.card_icon == "icon-mcard" and r.title == "타이틀"  # 카드와 칭호도 동일
    assert r.stats["games"] == 2                    # 스탯은 타인도 동일 집계
    assert r.riot_id == "남#KR1"
    assert r.cookies and r.cookies[0]["value"] == "ROT"  # 명령자 쿠키 회전은 유지


def test_fetch_profile_nickname_not_found(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    monkeypatch.setattr(session.profile, "resolve_alias", lambda s, a, n, t: "")
    with pytest.raises(session.StoreError):
        asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="없는#계정"))


def test_fetch_profile_all_shards_fail(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)

    def _mmr(*a):
        raise LookupError("404")

    monkeypatch.setattr(session.profile, "fetch_mmr", _mmr)
    with pytest.raises(session.StoreError):
        asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="남#KR1"))


def test_fetch_profile_unranked_everywhere_uses_match_history(monkeypatch):
    # 전 shard에서 경쟁 기록이 비어도, 매치 기록이 조회되는 shard를 소속으로 확정한다.
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    empty = {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": {}}}}

    def _ids(s, t, puuid, shard, ver, q=""):
        if shard != "na":
            raise LookupError("match-history 404")
        return []

    monkeypatch.setattr(session.profile, "fetch_mmr", lambda *a: empty)
    monkeypatch.setattr(session.profile, "fetch_match_ids", _ids)
    r = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="남#NA1"))
    assert r.shard == "na" and r.tier == 0 and r.tier_name == "랭크 없음"


def test_exchange_returns_identity(monkeypatch):
    from src.models import TokenSet

    class _RA:
        exchange_login_token = staticmethod(lambda tok: TokenSet(
            access_token="AT", id_token="IT", ssid="S",
            cookies=[{"name": "ssid", "value": "S", "domain": "d"}]))
        fetch_userinfo = staticmethod(
            lambda s, a: {"sub": "PU", "acct": {"game_name": "나", "tag_line": "KR1"}})
        fetch_shard = staticmethod(lambda s, a, i="": "kr")
        puuid_from_token = staticmethod(lambda a: "PU")

    monkeypatch.setattr(session, "riot_auth", _RA())
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())
    cookies, ident = asyncio.run(session.exchange("LT"))
    assert cookies[0]["value"] == "S"
    assert ident == {"puuid": "PU", "riot_id": "나#KR1", "shard": "kr"}


def test_riot_logout_swallows_errors(monkeypatch):
    # 서버측 로그아웃은 best-effort: 실패해도 예외가 호출부로 전파되지 않는다.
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
    # 지갑/야시장 등 선택 상점이 실패해도 핵심 daily는 그대로 반환되어야 한다(부분 성공).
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
    assert res.night_market == [] and res.vp is None and res.kc is None
    assert res.failed == ["잔액", "야시장"]  # 잔액 0이나 야시장 없음과 구분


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
        fetch_loadout_identity = staticmethod(lambda s, t, p, sh, v: {"card": "", "title": ""})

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
        # 다음 조회는 DB에 재저장된 회전 쿠키를 사용하므로 캐시 히트로 재인증 생략.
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
        # 캐시 경로 실패 시 캐시를 삭제하고 전체 재인증으로 재시도(그쪽도 실패면 StoreError).
        with pytest.raises(session.StoreError):
            asyncio.run(session.fetch_store(r1.cookies))
        assert counters["reauth"] == 2
        # 재인증 자체는 성공했으므로 새 토큰이 다시 캐시돼 있어야 한다(다음 시도에 재사용).
        assert "ROT" in session._TOKEN_CACHE
    finally:
        session._TOKEN_CACHE.clear()


def _profile_cached_token_env(monkeypatch, reauth_after):
    """캐시 토큰 준비 스텁. 재인증 전까지 모든 shard의 MMR 조회 실패."""
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    r1 = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}]))
    assert "ROT" in session._TOKEN_CACHE
    session._PROFILE_CACHE.clear()  # 프로필 캐시 히트로 조회가 생략되지 않게

    state = {"reauth": 0, "token_ok": False}

    def _mmr(s, t, puuid, shard, ver):
        if not state["token_ok"]:
            raise RuntimeError("401")
        return MMR

    def _reauth(s, cookies):
        state["reauth"] += 1
        return reauth_after(state)

    monkeypatch.setattr(session.profile, "fetch_mmr", _mmr)
    monkeypatch.setattr(session.riot_auth, "reauth", _reauth)
    return r1, state


def test_fetch_profile_cached_token_failure_falls_back_to_reauth(monkeypatch):
    from src.models import TokenSet

    def _ok(state):
        state["token_ok"] = True
        return TokenSet(access_token="AT2",
                        cookies=[{"name": "ssid", "value": "ROT2", "domain": "d"}])

    try:
        r1, state = _profile_cached_token_env(monkeypatch, _ok)
        r2 = asyncio.run(session.fetch_profile(r1.cookies))
        assert state["reauth"] == 1
        assert r2.tier == 24 and r2.shard == "kr"
        assert r2.cookies and r2.cookies[0]["value"] == "ROT2"  # 재인증으로 회전된 쿠키 재저장용
        assert "ROT" not in session._TOKEN_CACHE and "ROT2" in session._TOKEN_CACHE
    finally:
        session._TOKEN_CACHE.clear()
        session._PROFILE_CACHE.clear()


@pytest.mark.parametrize("exc, expected", [
    (ValueError("expired"), session.SessionExpired),
    (RuntimeError("network"), session.StoreError),
])
def test_fetch_profile_cached_token_failure_reauth_fails(monkeypatch, exc, expected):
    def _fail(state):
        raise exc

    try:
        r1, state = _profile_cached_token_env(monkeypatch, _fail)
        with pytest.raises(expected):
            asyncio.run(session.fetch_profile(r1.cookies))
        assert state["reauth"] == 1
        assert "ROT" not in session._TOKEN_CACHE  # 실패한 캐시 토큰은 삭제
    finally:
        session._TOKEN_CACHE.clear()
        session._PROFILE_CACHE.clear()


def test_probe_skips_bad_hint_and_survives_connect_error(monkeypatch):
    # 저장 shard jp1, 첫 후보 접속 오류여도 다음 shard에서 확보
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    tried = []

    def _mmr(s, t, puuid, shard, ver):
        tried.append(shard)
        if shard == "kr":
            raise session.httpx.ConnectError("boom")
        return MMR

    monkeypatch.setattr(session.profile, "fetch_mmr", _mmr)
    r = asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          puuid="OTHER", shard="jp1"))
    assert "jp1" not in tried
    assert r.shard == "ap"


def test_probe_all_connect_errors_raise_store_error(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)

    def _mmr(*a):
        raise session.httpx.ConnectError("boom")

    monkeypatch.setattr(session.profile, "fetch_mmr", _mmr)
    with pytest.raises(session.StoreError) as ei:
        asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="남#KR1"))
    assert ei.value.user_message == ""


def test_user_facing_store_error_has_message(monkeypatch):
    counters = {"mmr": 0, "level": 0}
    _profile_env(monkeypatch, counters)
    monkeypatch.setattr(session.profile, "resolve_alias", lambda s, a, n, t: "")
    with pytest.raises(session.StoreError) as ei:
        asyncio.run(session.fetch_profile([{"name": "ssid", "value": "S"}],
                                          riot_name="없는#계정"))
    assert ei.value.user_message.endswith("확인해주세요.")


def test_loadout_404_cross_checks_other_shards():
    calls = []

    def _fetch(s, t, puuid, shard, ver):
        calls.append(shard)
        if shard == "ap":
            req = session.httpx.Request("GET", "https://pd.ap.a.pvp.net/x")
            raise session.httpx.HTTPStatusError(
                "404", request=req, response=session.httpx.Response(404, request=req))
        return {"card": "C", "title": ""}

    class _ST:
        fetch_loadout_identity = staticmethod(_fetch)

    orig = session.store
    session.store = _ST()
    try:
        assert session._loadout_identity(None, None, "P", "ap", "v")["card"] == "C"
    finally:
        session.store = orig
    assert calls[0] == "ap" and len(calls) == 2


def test_bounded_cache_prunes_expired_and_caps(monkeypatch):
    cache = {"old": ("x", 0.0)}
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)
    session._put_bounded(cache, "new", "y", ttl=100)
    assert "old" not in cache and cache["new"] == ("y", 1000.0)
    monkeypatch.setattr(session, "_CACHE_MAX", 3)
    for i in range(5):
        session._put_bounded(cache, i, i, ttl=100)
    assert len(cache) == 3


_SSID = [{"name": "ssid", "value": "S"}]


def _boom(*a, **k):
    raise RuntimeError("500")


def test_reset_ts_ignores_response_delay():
    # 23:59:58에 요청해 남은 2초를 받은 경우 응답 지연과 무관하게 만료는 정각
    assert session._reset_ts(86398.0, 2) == 86400
    assert session._reset_ts(86398.0, 0) == 0


def test_store_reset_uses_request_time(monkeypatch):
    _core_stubs(monkeypatch)
    clock = {"t": 86398.0}
    monkeypatch.setattr(session.time, "time", lambda: clock["t"])

    def _storefront(*a):
        clock["t"] += 5
        return {}

    class _ST:
        fetch_storefront = staticmethod(_storefront)
        parse_storefront = staticmethod(lambda raw: ([], 2))
        parse_night_market = staticmethod(lambda raw: ([], 2))
        parse_bundles = staticmethod(lambda raw: [])
        parse_accessory = staticmethod(lambda raw: ([], 2))
        fetch_wallet = staticmethod(lambda *a: {"vp": 0, "kc": 0})

    monkeypatch.setattr(session, "store", _ST())
    res = asyncio.run(session.fetch_store(_SSID))
    assert (res.reset_unix, res.night_reset, res.accessory_reset) == (86400,) * 3


@pytest.mark.parametrize("name", ["seasons", "tier_sets"])
def test_profile_without_required_meta_is_error_not_unranked(monkeypatch, name):
    _profile_env(monkeypatch, {"mmr": 0, "level": 0})
    monkeypatch.setattr(session.valapi, name, _boom)
    with pytest.raises(session.StoreError) as ei:
        asyncio.run(session.fetch_profile(_SSID))
    assert ei.value.cookies[0]["value"] == "ROT"  # 회전된 쿠키는 호출부가 저장
    assert not session._PROFILE_CACHE


@pytest.mark.parametrize("target, name", [("valapi", "competitive_seasons"),
                                          ("profile", "fetch_match_player")])
def test_partial_profile_is_not_cached(monkeypatch, target, name):
    _profile_env(monkeypatch, {"mmr": 0, "level": 0})
    monkeypatch.setattr(getattr(session, target), name, _boom)
    assert asyncio.run(session.fetch_profile(_SSID)).tier == 24
    assert not session._PROFILE_CACHE


def test_probe_does_not_report_unranked_when_a_shard_failed(monkeypatch):
    _profile_env(monkeypatch, {"mmr": 0, "level": 0})
    monkeypatch.setattr(session.profile, "fetch_mmr", lambda *a: {"QueueSkills": {}})

    def _ids(s, t, puuid, shard, ver, q=""):
        raise LookupError("404") if shard == "ap" else RuntimeError("500")

    monkeypatch.setattr(session.profile, "fetch_match_ids", _ids)
    with pytest.raises(session.StoreError) as ei:
        asyncio.run(session.fetch_profile(_SSID, riot_name="남#KR1"))
    assert ei.value.user_message == ""


def test_not_found_does_not_trigger_reauth(monkeypatch):
    from src.models import TokenSet
    try:
        r1, state = _profile_cached_token_env(monkeypatch, lambda st: TokenSet(access_token="A"))
        monkeypatch.setattr(session.profile, "resolve_alias", lambda s, a, n, t: "")
        with pytest.raises(session.StoreError) as ei:
            asyncio.run(session.fetch_profile(r1.cookies, riot_name="없는#계정"))
        assert ei.value.user_message and state["reauth"] == 0
    finally:
        session._TOKEN_CACHE.clear()
        session._PROFILE_CACHE.clear()


def test_match_cache_keeps_only_recent_ids(monkeypatch):
    _profile_env(monkeypatch, {"mmr": 0, "level": 0})
    saved = []
    monkeypatch.setattr(session.profile, "load_match_cache", lambda p: {"old": {"k": 1}})
    monkeypatch.setattr(session.profile, "save_match_cache", lambda p, e: saved.append(e))
    asyncio.run(session.fetch_profile(_SSID))
    assert list(saved[0]) == ["m1", "m2"]


def test_account_survives_shard_failure(monkeypatch):
    _core_stubs(monkeypatch)
    monkeypatch.setattr(session.riot_auth, "fetch_shard", _boom, raising=False)
    monkeypatch.setattr(session.riot_auth, "fetch_userinfo",
                        lambda s, a: {"sub": "PU", "acct": {"game_name": "나", "tag_line": "K"}},
                        raising=False)
    info = asyncio.run(session.fetch_account(_SSID))
    assert info.riot_id == "나#K" and info.shard == ""


@pytest.mark.parametrize("cookies", [None, []])
def test_missing_cookies_ask_for_login(cookies):
    with pytest.raises(session.SessionExpired):
        asyncio.run(session.fetch_store(cookies))


def test_logout_drops_cached_token(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())
    session._TOKEN_CACHE["S"] = (object(), 0)
    asyncio.run(session.riot_logout(_SSID))
    assert "S" not in session._TOKEN_CACHE


def test_maps_failure_returns_empty(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: _DummySession())
    monkeypatch.setattr(session.valapi, "standard_maps", lambda s: [{"name": "펄"}])
    assert asyncio.run(session.fetch_maps()) == [{"name": "펄"}]
    monkeypatch.setattr(session.valapi, "standard_maps", _boom)
    assert asyncio.run(session.fetch_maps()) == []


def test_repr_hides_credentials():
    from src.models import TokenSet
    ck = [{"name": "ssid", "value": "SECRET"}]
    tokens = TokenSet(access_token="SECRET", entitlements_token="SECRET", id_token="SECRET",
                      cookies=ck)
    objs = [tokens, session.AccountInfo(cookies=ck),
            session.StoreResult(skins=[], reset_unix=0, riot_id="", cookies=ck),
            session.ProfileResult(cookies=ck),
            session._AuthCtx(tokens=tokens, puuid="", shard="", ver="", cookies=ck)]
    assert "SECRET" not in repr(objs)
