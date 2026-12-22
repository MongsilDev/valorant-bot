import datetime

import pytest

from src import profile
from src.models import TokenSet

TOKENS = TokenSet(access_token="a", entitlements_token="e")

OLD_SET = {"uuid": "set-ep1", "tiers": [
    {"tier": 21, "tierName": "불멸 1", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 22, "tierName": "불멸 2", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 23, "tierName": "불멸 3", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 24, "tierName": "레디언트", "division": "ECompetitiveDivision::RADIANT"},
]}
NEW_SET = {"uuid": "set-cur", "tiers": [
    {"tier": 0, "tierName": "랭크 없음", "division": "ECompetitiveDivision::UNRANKED"},
    {"tier": 21, "tierName": "초월자 1", "division": "ECompetitiveDivision::ASCENDANT"},
    {"tier": 24, "tierName": "불멸 1", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 25, "tierName": "불멸 2", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 26, "tierName": "불멸 3", "division": "ECompetitiveDivision::IMMORTAL"},
    {"tier": 27, "tierName": "레디언트", "division": "ECompetitiveDivision::RADIANT"},
]}
TIER_SETS = [OLD_SET, NEW_SET]
COMP_SEASONS = [
    {"seasonUuid": "act-old", "competitiveTiersUuid": "set-ep1",
     "startTime": "2021-01-01T00:00:00Z"},
    {"seasonUuid": "act-cur", "competitiveTiersUuid": "set-cur",
     "startTime": "2026-06-24T00:00:00Z"},
]
SEASONS = [
    {"uuid": "ep", "displayName": "V26", "type": None, "parentUuid": None,
     "startTime": "2026-06-01T00:00:00Z", "endTime": "2026-12-31T00:00:00Z"},
    {"uuid": "act-cur", "displayName": "액트 IV", "type": "EAresSeasonType::Act",
     "parentUuid": "ep", "startTime": "2026-06-24T00:00:00Z",
     "endTime": "2026-08-19T00:00:00Z"},
]


def test_current_act_and_label():
    now = datetime.datetime(2026, 7, 31, tzinfo=datetime.timezone.utc).timestamp()
    assert profile.current_act(SEASONS, now) == "act-cur"
    assert profile.season_label(SEASONS, "act-cur") == "V26 액트 IV"
    assert profile.season_label(SEASONS, "없음") == ""


def test_current_act_outside_range():
    past = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
    assert profile.current_act(SEASONS, past) == ""


def test_canonical_tier_old_episode_offset():
    # Ep1 세트의 22(불멸 2)는 최신 세트 25, 24(레디언트)는 27
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "act-old", 22) == 25
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "act-old", 24) == 27
    # 최신 세트 시즌은 그대로
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "act-cur", 24) == 24
    # 미지 시즌은 최신 세트로 가정
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "??", 27) == 27
    # UNRANKED와 없는 티어는 0
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "act-cur", 0) == 0
    assert profile.canonical_tier(COMP_SEASONS, TIER_SETS, "act-cur", 99) == 0


def _mmr(seasonal):
    return {"QueueSkills": {"competitive": {"SeasonalInfoBySeasonID": seasonal}}}


def test_peak_uses_wins_by_tier_and_competitive_tier():
    mmr = _mmr({
        "act-old": {"CompetitiveTier": 20, "WinsByTier": {"0": 3, "22": 5}},
        "act-cur": {"CompetitiveTier": 24, "WinsByTier": None},
    })
    # act-old 22를 환산한 25(불멸 2)가 act-cur 24(불멸 1)보다 높다. "0" 키는 무시.
    assert profile.peak_of(mmr, COMP_SEASONS, TIER_SETS) == (25, "act-old")


def test_peak_tie_prefers_recent_season():
    mmr = _mmr({
        "act-old": {"CompetitiveTier": 0, "WinsByTier": {"22": 1}},   # 구세트 22와 최신 세트 25는 둘 다 불멸 2
        "act-cur": {"CompetitiveTier": 25, "WinsByTier": None},
    })
    assert profile.peak_of(mmr, COMP_SEASONS, TIER_SETS) == (25, "act-cur")


def test_peak_empty():
    assert profile.peak_of(_mmr({}), COMP_SEASONS, TIER_SETS) == (0, "")
    assert profile.peak_of({}, COMP_SEASONS, TIER_SETS) == (0, "")


def test_seasonal_of_absent_means_unranked():
    assert profile.seasonal_of(_mmr({}), "act-cur") is None
    assert profile.seasonal_of({}, "act-cur") is None
    assert profile.seasonal_of(_mmr({"act-cur": {"CompetitiveTier": 9}}),
                               "act-cur") == {"CompetitiveTier": 9}


class _Resp:
    def __init__(self, payload, status=200, headers=None):
        self.status_code = status
        self._p = payload
        self.headers = headers or {}

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Sess:
    """URL 부분 문자열별 응답 매핑 스텁."""

    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def get(self, url, **kw):
        self.urls.append((url, kw))
        for frag, resp in self.routes.items():
            if frag in url:
                return resp() if callable(resp) else resp
        return _Resp({}, 404)

    def put(self, url, **kw):
        return self.get(url, **kw)


def test_fetch_mmr_wrong_shard_raises_lookup():
    s = _Sess({"mmr/v1/players": _Resp({}, 404)})
    try:
        profile.fetch_mmr(s, TOKENS, "p", "na", "v")
        assert False, "LookupError 기대"
    except LookupError:
        pass


def test_fetch_mmr_ok_and_headers():
    s = _Sess({"mmr/v1/players": _Resp({"Subject": "p"})})
    assert profile.fetch_mmr(s, TOKENS, "p", "kr", "ver-1") == {"Subject": "p"}
    url, kw = s.urls[0]
    assert url == "https://pd.kr.a.pvp.net/mmr/v1/players/p"
    h = kw["headers"]
    assert h["Authorization"] == "Bearer a"
    assert h["X-Riot-Entitlements-JWT"] == "e"
    assert h["X-Riot-ClientVersion"] == "ver-1"
    assert "X-Riot-ClientPlatform" in h


def test_fetch_level():
    s = _Sess({"account-xp": _Resp({"Progress": {"Level": 142, "XP": 3}})})
    assert profile.fetch_level(s, TOKENS, "p", "kr", "v") == 142


def test_fetch_names():
    s = _Sess({"name-service": _Resp([
        {"Subject": "p1", "GameName": "몽실", "TagLine": "KR1"},
        {"Subject": "p2", "GameName": "", "TagLine": "X"}])})
    assert profile.fetch_names(s, TOKENS, ["p1", "p2"], "kr", "v") == {"p1": "몽실#KR1"}


def test_has_competitive():
    assert profile.has_competitive(_mmr({"act": {"CompetitiveTier": 3}})) is True
    assert profile.has_competitive(_mmr({})) is False
    assert profile.has_competitive({}) is False


def test_fetch_match_ids_wrong_shard_raises_lookup():
    s = _Sess({"match-history": _Resp({}, 404)})
    try:
        profile.fetch_match_ids(s, TOKENS, "p", "na", "v")
        assert False, "LookupError 기대"
    except LookupError:
        pass


def test_fetch_match_ids_filters_queue():
    hist = {"History": [
        {"MatchID": "m1", "QueueID": "competitive"},
        {"MatchID": "m2", "QueueID": "deathmatch"},
        {"MatchID": "m3", "QueueID": ""},
        {"MatchID": "m4", "QueueID": "unrated"},
    ]}
    s = _Sess({"match-history": _Resp(hist)})
    assert profile.fetch_match_ids(s, TOKENS, "p", "kr", "v") == ["m1", "m3", "m4"]
    # queue 지정 시 서버 파라미터 + 클라이언트 필터 모두 그 큐만
    assert profile.fetch_match_ids(s, TOKENS, "p", "kr", "v", "competitive") == ["m1"]
    _, kw = s.urls[-1]
    assert kw["params"]["queue"] == "competitive"


def test_fetch_match_player_extracts_stats_and_identity():
    d = {"matchInfo": {"gameStartMillis": 123},
         "players": [
             {"subject": "me", "teamId": "Blue", "playerCard": "card",
              "playerTitle": "title", "accountLevel": 55,
              "stats": {"kills": 20, "deaths": 10, "score": 5000,
                        "roundsPlayed": 20}},
             {"subject": "other", "teamId": "Red"}],
         "teams": [{"teamId": "Blue", "won": True}, {"teamId": "Red", "won": False}],
         "roundResults": [
             {"playerStats": [
                 {"subject": "me", "damage": [
                     {"damage": 100, "headshots": 1, "bodyshots": 2, "legshots": 0},
                     {"damage": 50, "headshots": 0, "bodyshots": 1, "legshots": 1}]},
                 {"subject": "other", "damage": [
                     {"damage": 999, "headshots": 9, "bodyshots": 9, "legshots": 9}]},
             ]},
             {"playerStats": [
                 {"subject": "me", "damage": [
                     {"damage": 150, "headshots": 2, "bodyshots": 0, "legshots": 0}]},
             ]}]}
    s = _Sess({"match-details": _Resp(d)})
    got = profile.fetch_match_player(s, TOKENS, "m1", "me", "kr", "v")
    assert got == {"k": 20, "d": 10, "score": 5000, "rounds": 20,
                   "dmg": 300, "head": 3, "body": 3, "leg": 1, "res": "w",
                   "t": 123, "card": "card", "title": "title", "lvl": 55}
    assert profile.fetch_match_player(s, TOKENS, "m1", "ghost", "kr", "v") is None
    # 패배와 무승부 판정
    lose = profile.fetch_match_player(s, TOKENS, "m1", "other", "kr", "v")
    assert lose["res"] == "l"
    d["teams"] = [{"teamId": "Blue", "won": False}, {"teamId": "Red", "won": False}]
    assert profile.fetch_match_player(s, TOKENS, "m1", "me", "kr", "v")["res"] == "d"


def test_aggregate_stats():
    entries = [
        {"k": 20, "d": 10, "score": 5000, "rounds": 20, "dmg": 3000,
         "head": 30, "body": 60, "leg": 10},
        {"k": 10, "d": 10, "score": 2500, "rounds": 20, "dmg": 2000,
         "head": 20, "body": 70, "leg": 10},
    ]
    s = profile.aggregate_stats(entries)
    assert s["games"] == 2
    assert s["kd"] == 1.5                    # 30킬 / 20데스
    assert s["hs"] == 25.0                   # 50 헤드 / 200 히트
    assert s["adr"] == 125.0                 # 5000딜 / 40라운드
    assert s["acs"] == 187.5                 # 7500점 / 40라운드
    assert profile.aggregate_stats([]) == {}
    assert profile.aggregate_stats([{"k": 1}]) == {}  # 라운드 정보 없으면 미표시
    # 데스 0이면 킬 수 그대로 (0 나누기 방지)
    assert profile.aggregate_stats([{"k": 5, "d": 0, "rounds": 10}])["kd"] == 5


def test_latest_identity():
    entries = [
        {"t": 100, "card": "c1", "title": "t1", "lvl": 10},
        {"t": 300, "card": "c3", "title": "t3", "lvl": 12},
        {"t": 200, "card": "c2", "title": "t2", "lvl": 11},
    ]
    assert profile.latest_identity(entries) == {"card": "c3", "title": "t3", "lvl": 12}
    assert profile.latest_identity([]) is None


def test_match_cache_roundtrip(tmp_path, monkeypatch):
    from src import valapi
    monkeypatch.setattr(valapi, "_CACHE_DIR", str(tmp_path))
    assert profile.load_match_cache("p1") == {}
    profile.save_match_cache("p1", {"m1": {"k": 1}})
    assert profile.load_match_cache("p1") == {"m1": {"k": 1}}


def test_resolve_alias():
    ok = _Resp([{"puuid": "p-1", "alias": {"game_name": "몽실", "tag_line": "KR1"}}])
    s = _Sess({"aliases/v1/aliases": ok})
    assert profile.resolve_alias(s, "tok", "몽실", "KR1") == "p-1"
    _, kw = s.urls[0]
    assert kw["params"] == {"gameName": "몽실", "tagLine": "KR1"}
    assert kw["headers"] == {"Authorization": "Bearer tok"}
    assert profile.resolve_alias(_Sess({"aliases/v1/aliases": _Resp([])}),
                                 "tok", "없는", "계정") == ""
    assert profile.resolve_alias(_Sess({"aliases/v1/aliases": _Resp({}, 404)}),
                                 "tok", "몽", "실") == ""
    for status in (401, 429, 500):  # 없는 계정과 구분
        with pytest.raises(RuntimeError):
            profile.resolve_alias(_Sess({"aliases/v1/aliases": _Resp({}, status)}),
                                  "tok", "몽", "실")


