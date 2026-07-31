"""'/랭크' 프로필 도메인: PD 호출과 순수 파서.

스펙: docs/superpowers/specs/2026-07-31-rank-profile-command-design.md
티어 정규화: 구 에피소드(어센던트 이전) 티어 번호를 하드코딩 오프셋 대신
시즌→티어셋 매핑으로 최신 세트 번호로 환산한다.
"""
import datetime
import json
import os
from dataclasses import dataclass, field

from src import valapi
from src.store import _pd_headers

MATCH_QUEUES = {"competitive", "unrated", "swiftplay", ""}  # ""=커스텀(내전)
MATCH_WINDOW = 20  # match-history 요청당 최대 20


@dataclass
class ProfileResult:
    riot_id: str = ""
    puuid: str = ""
    shard: str = ""
    tier: int = 0            # 현재 티어 번호 (0=언랭)
    tier_name: str = ""
    tier_icon: str = ""
    tier_color: int | None = None
    rr: int = 0
    leaderboard: int = 0     # 0=리더보드 밖
    peak_name: str = ""
    peak_season: str = ""    # 예 "V25 액트 II"
    games: int = 0           # 이번 액트 경쟁전
    wins: int = 0
    level: int = 0           # 0=모름
    title: str = ""
    card_icon: str = ""
    card_wide: str = ""
    act_label: str = ""                                 # 현재 액트 표시명
    stats: dict = field(default_factory=dict)           # 최근 경쟁전 집계 {kd,hs,adr,acs,games}
    results: list = field(default_factory=list)         # 최근 승패 "w"/"l"/"d", 최신 먼저
    recent_matches: list = field(default_factory=list)  # 최근 매치
    cookies: list = field(default_factory=list)         # 회전 쿠키(재저장용)


def _ts(iso: str) -> float:
    return datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()


def current_act(seasons: list, now: float) -> str:
    for s in seasons:
        if s.get("type") != "EAresSeasonType::Act":
            continue
        try:
            if _ts(s["startTime"]) <= now < _ts(s["endTime"]):
                return s["uuid"]
        except (KeyError, ValueError):
            continue
    return ""


def season_label(seasons: list, season_id: str) -> str:
    by_id = {s["uuid"]: s for s in seasons}
    act = by_id.get(season_id)
    if not act:
        return ""
    parent = by_id.get(act.get("parentUuid") or "")
    name = act.get("displayName") or ""
    return f"{parent['displayName']} {name}".strip() if parent else name


def seasonal_of(mmr: dict, act_id: str):
    infos = ((mmr.get("QueueSkills") or {}).get("competitive") or {}) \
        .get("SeasonalInfoBySeasonID") or {}
    return infos.get(act_id)


def has_competitive(mmr: dict) -> bool:
    """경쟁전 기록 유무. 오답 shard의 MMR도 200 빈 응답으로 오므로 shard 판정에 쓴다."""
    return bool(((mmr.get("QueueSkills") or {}).get("competitive") or {})
                .get("SeasonalInfoBySeasonID"))


def _div(s: str) -> str:
    return (s or "").split("::")[-1]


def _ranked_positions(tier_set: dict) -> dict:
    """tier 번호 → (division, 등급 내 순번). UNRANKED/INVALID 제외."""
    pos, counts = {}, {}
    for t in sorted(tier_set.get("tiers") or [], key=lambda x: x["tier"]):
        d = _div(t.get("division"))
        if d in ("", "UNRANKED", "INVALID"):
            continue
        pos[t["tier"]] = (d, counts.get(d, 0))
        counts[d] = counts.get(d, 0) + 1
    return pos


def canonical_tier(comp_seasons: list, tier_sets: list, season_id: str, tier: int) -> int:
    """시즌의 티어 번호를 최신 세트 번호로 환산. (등급, 등급 내 순번)이 같은 티어를 찾는다."""
    if not tier_sets or tier <= 0:
        return 0
    sets_by_id = {s["uuid"]: s for s in tier_sets}
    set_id = next((c.get("competitiveTiersUuid") for c in comp_seasons
                   if c.get("seasonUuid") == season_id), None)
    src = sets_by_id.get(set_id) or tier_sets[-1]
    cur = tier_sets[-1]
    if src is cur:
        return tier if tier in _ranked_positions(cur) else 0
    key = _ranked_positions(src).get(tier)
    if key is None:
        return 0
    for t, k in _ranked_positions(cur).items():
        if k == key:
            return t
    return 0


def peak_of(mmr: dict, comp_seasons: list, tier_sets: list) -> tuple:
    """전 시즌 최고 티어 (canonical, season_id). WinsByTier는 무승 도달 티어를
    놓치므로 CompetitiveTier도 후보에 넣는다. 동률이면 늦은 시즌 우선."""
    starts = {c.get("seasonUuid"): c.get("startTime") or "" for c in comp_seasons}
    infos = ((mmr.get("QueueSkills") or {}).get("competitive") or {}) \
        .get("SeasonalInfoBySeasonID") or {}
    best, best_sid = 0, ""
    for sid, info in sorted(infos.items(), key=lambda kv: starts.get(kv[0], "")):
        cands = {int(k) for k in (info.get("WinsByTier") or {})
                 if str(k).isdigit() and int(k) > 0}
        if info.get("CompetitiveTier"):
            cands.add(info["CompetitiveTier"])
        for t in cands:
            c = canonical_tier(comp_seasons, tier_sets, sid, t)
            if c >= best and c > 0:
                best, best_sid = c, sid
    return best, best_sid


# ---- PD API 호출 ----

def _pd(shard: str) -> str:
    return f"https://pd.{shard}.a.pvp.net"


def fetch_mmr(session, tokens, puuid, shard, ver) -> dict:
    r = session.get(f"{_pd(shard)}/mmr/v1/players/{puuid}",
                    headers=_pd_headers(tokens, ver))
    if r.status_code == 404:
        # shard 불일치 판정 신호: 호출부가 다음 shard 후보로 넘어간다.
        raise LookupError(f"mmr 404 (shard {shard})")
    r.raise_for_status()
    return r.json()


def fetch_level(session, tokens, puuid, shard, ver) -> int:
    """계정 레벨. 본인 puuid 전용 엔드포인트."""
    r = session.get(f"{_pd(shard)}/account-xp/v1/players/{puuid}",
                    headers=_pd_headers(tokens, ver))
    r.raise_for_status()
    return int((r.json().get("Progress") or {}).get("Level") or 0)


def fetch_names(session, tokens, puuids, shard, ver) -> dict:
    r = session.put(f"{_pd(shard)}/name-service/v2/players",
                    headers=_pd_headers(tokens, ver), json=list(puuids))
    r.raise_for_status()
    out = {}
    for e in r.json() or []:
        gn, tl = e.get("GameName") or "", e.get("TagLine") or ""
        if gn and tl:
            out[e.get("Subject")] = f"{gn}#{tl}"
    return out


def fetch_match_ids(session, tokens, puuid, shard, ver, queue: str = "") -> list:
    """최근 매치 ID들. queue를 주면 그 큐만 서버 측에서 걸러 받는다."""
    params = {"startIndex": 0, "endIndex": MATCH_WINDOW}
    if queue:
        params["queue"] = queue
    r = session.get(f"{_pd(shard)}/match-history/v1/history/{puuid}",
                    params=params, headers=_pd_headers(tokens, ver))
    if r.status_code == 404:
        # MMR과 달리 match-history는 오답 shard에서 404가 온다(실측) → shard 판정 신호.
        raise LookupError(f"match-history 404 (shard {shard})")
    r.raise_for_status()
    keep = {queue} if queue else MATCH_QUEUES
    return [h["MatchID"] for h in r.json().get("History") or []
            if h.get("QueueID") in keep and h.get("MatchID")]


def fetch_match_player(session, tokens, mid, puuid, shard, ver):
    """매치 상세에서 대상의 스탯과 장착 정보 요약. 대상이 매치에 없으면 None.

    스탯(K/D, ACS 재료)은 players[].stats, ADR·헤드샷% 재료는 roundResults의
    피해 내역에서 뽑는다. 카드·칭호·레벨은 본인 전용 API가 안 주는 타인 정보 대체용.
    """
    r = session.get(f"{_pd(shard)}/match-details/v1/matches/{mid}",
                    headers=_pd_headers(tokens, ver))
    r.raise_for_status()
    d = r.json()
    me = next((p for p in d.get("players") or []
               if p.get("subject") == puuid), None)
    if me is None:
        return None
    dmg = head = body = leg = 0
    for rr in d.get("roundResults") or []:
        for ps in rr.get("playerStats") or []:
            if ps.get("subject") != puuid:
                continue
            for e in ps.get("damage") or []:
                dmg += e.get("damage") or 0
                head += e.get("headshots") or 0
                body += e.get("bodyshots") or 0
                leg += e.get("legshots") or 0
    teams = d.get("teams") or []
    won = any(t.get("won") for t in teams if t.get("teamId") == me.get("teamId"))
    res = "w" if won else ("l" if any(t.get("won") for t in teams) else "d")
    st = me.get("stats") or {}
    return {"k": st.get("kills") or 0, 
            "d": st.get("deaths") or 0,
            "a": st.get("assists") or 0,
            "score": st.get("score") or 0, 
            "rounds": st.get("roundsPlayed") or 0,
            "dmg": dmg, "head": head, "body": body, "leg": leg, "res": res,
            "t": (d.get("matchInfo") or {}).get("gameStartMillis") or 0,
            "card": me.get("playerCard") or "",
            "title": me.get("playerTitle") or "",
            "lvl": me.get("accountLevel") or 0}


def aggregate_stats(entries: list) -> dict:
    """매치 요약들 → {kd, hs, adr, acs, games}. 라운드 정보가 없으면 빈 dict."""
    k = d = score = rounds = dmg = head = hits = 0
    for e in entries:
        k += e.get("k") or 0
        d += e.get("d") or 0
        score += e.get("score") or 0
        rounds += e.get("rounds") or 0
        dmg += e.get("dmg") or 0
        head += e.get("head") or 0
        hits += (e.get("head") or 0) + (e.get("body") or 0) + (e.get("leg") or 0)
    if not rounds:
        return {}
    return {"kd": k / max(d, 1), "hs": (100 * head / hits) if hits else 0.0,
            "adr": dmg / rounds, "acs": score / rounds, "games": len(entries)}


def latest_identity(entries: list):
    """가장 최근 매치의 카드·칭호·레벨. 없으면 None."""
    if not entries:
        return None
    e = max(entries, key=lambda x: x.get("t") or 0)
    return {"card": e.get("card") or "", "title": e.get("title") or "",
            "lvl": e.get("lvl") or 0}


# ---- 매치 캐시 (matchId → 플레이어 요약; 매치는 불변이라 영구) ----

def _match_cache_path(puuid: str) -> str:
    # v2: 요원 집계용 옛 스키마(k/rounds 없음)와 파일을 분리해 오염을 막는다.
    return os.path.join(valapi._CACHE_DIR, f"matches_v2_{puuid}.json")


def load_match_cache(puuid: str) -> dict:
    try:
        return json.load(open(_match_cache_path(puuid)))
    except Exception:
        return {}


def save_match_cache(puuid: str, entries: dict) -> None:
    os.makedirs(valapi._CACHE_DIR, exist_ok=True)
    try:
        valapi._atomic_write_json(_match_cache_path(puuid), entries)
    except Exception as e:
        print("[valorant-bot] 매치 캐시 저장 실패(무시):", e, flush=True)


def resolve_alias(session, access_token, name, tag) -> str:
    """Riot ID → puuid. 미문서 계정 alias 서비스, Bearer 헤더만 필요."""
    r = session.get("https://api.account.riotgames.com/aliases/v1/aliases",
                    params={"gameName": name, "tagLine": tag},
                    headers={"Authorization": f"Bearer {access_token}"})
    if r.status_code != 200:
        return ""
    data = r.json()
    return (data[0].get("puuid") or "") if isinstance(data, list) and data else ""
