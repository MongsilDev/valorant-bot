import json
import logging
import os
import tempfile
import threading
import time

import httpx

from src.models import SkinMeta

log = logging.getLogger("valorant-bot.valapi")

_CACHE_DIR = ".cache"
DEFAULT_LANG = "ko-KR"
# /상점은 유저별 스레드에서 실행되고 캐시는 전 유저 공유다.
_CACHE_LOCK = threading.Lock()

_VA_BASE = "https://valorant-api.com/v1"
# Astra(teamfortuna.xyz): valorant-api와 스키마 호환 무료 API. 신 패치 반영이 더 빨라
# 신상 출시 직후 valorant-api에 아직 없는 항목을 해석하는 2차 소스로만 조회한다.
# User-Agent가 "{AppName}/{Version}" 형식이 아니면 403
_ASTRA_BASE = "https://astra.teamfortuna.xyz/v1"
_ASTRA_HEADERS = {"User-Agent": "valorant-bot/1.0"}


def _fetch(session, path: str, params: dict | None = None, kind: type = dict, need: str = ""):
    """응답의 data를 반환. valorant-api에서 얻지 못하면 Astra로 한 번 더 시도하고, 둘 다 실패하면 None.

    need: 이 필드가 비어 있으면 아직 수록되지 않은 항목으로 본다.
    """
    for base, headers in ((_VA_BASE, None), (_ASTRA_BASE, _ASTRA_HEADERS)):
        try:
            r = session.get(f"{base}/{path}", params=params or {}, headers=headers)
            body = r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError) as e:
            log.warning("%s/%s 조회 실패: %s", base, path, type(e).__name__)
            continue
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, kind) or not data or (need and not data.get(need)):
            continue
        if base == _ASTRA_BASE:
            log.info("astra 폴백 해석: %s", path)
        return data
    return None


def _read_json(name: str) -> dict | None:
    """캐시 파일 내용. 없거나 깨졌으면 None(다시 조회해 덮어쓴다)."""
    try:
        with open(os.path.join(_CACHE_DIR, name)) as f:
            d = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("캐시 파일 읽기 실패(다시 조회): %s: %s", name, e)
        return None
    return d if isinstance(d, dict) else None


def _save_json(name: str, obj) -> None:
    """캐시 저장. 조회 결과는 그대로 쓰므로 실패는 경고만"""
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        _atomic_write_json(os.path.join(_CACHE_DIR, name), obj)
    except OSError as e:
        log.warning("캐시 저장 실패(무시): %s: %s", name, e)


def _atomic_write_json(path: str, obj) -> None:
    d = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def parse_skinlevel(data: dict) -> SkinMeta:
    d = data["data"]
    # displayName이 null이면 SkinMeta(name:str) 검증 실패 시 uuid 앞8자리 폴백(데일리 전체 실패 방지).
    return SkinMeta(uuid=d["uuid"], name=d.get("displayName") or d["uuid"][:8],
                    icon=d.get("displayIcon") or "")


# ---- 패치 때만 바뀌는 값: 파일+메모리 캐시 ----
_VERSION_TTL = 6 * 3600
_TTL_MEMO = {}  # key: {"v": 값, "t": 저장 시각}


def _ttl_value(key: str, load):
    """TTL 캐시. 갱신 실패 시 만료된 값 사용, 만료된 값도 없으면 RuntimeError"""
    now = time.time()
    c = _TTL_MEMO.get(key)
    if c is None:
        c = _read_json(f"{key}.json")
        if c and c.get("v") and isinstance(c.get("t"), (int, float)):
            _TTL_MEMO[key] = c
        else:
            c = None
    if c and now - c["t"] < _VERSION_TTL:
        return c["v"]
    v = load()
    if not v:
        if c:
            log.warning("%s 갱신 실패, 이전 값 사용", key)
            return c["v"]
        raise RuntimeError(f"{key} 조회 실패")
    _TTL_MEMO[key] = {"v": v, "t": now}
    _save_json(f"{key}.json", _TTL_MEMO[key])
    return v


def client_version(session) -> str:
    return _ttl_value("client_version", lambda: (
        _fetch(session, "version", need="riotClientVersion") or {}).get("riotClientVersion"))


def standard_maps(session, lang: str = DEFAULT_LANG) -> list:
    """스탠다드(폭탄 설치) 맵 목록 [{name, icon}]. 난투/사격장 등은 tacticalDescription 부재로 제외."""
    return _ttl_value(f"maps_{lang}", lambda: [
        {"name": m["displayName"], "icon": m.get("listViewIcon") or m.get("splash") or ""}
        for m in _fetch(session, "maps", {"language": lang}, list) or []
        if m.get("tacticalDescription") and m.get("displayName")])


def tier_sets(session) -> list:
    """경쟁전 티어 세트 전체(에피소드별). 마지막 요소가 현행 세트."""
    return _ttl_value("tier_sets", lambda: _fetch(
        session, "competitivetiers", {"language": DEFAULT_LANG}, list))


def seasons(session) -> list:
    return _ttl_value("seasons", lambda: _fetch(
        session, "seasons", {"language": DEFAULT_LANG}, list))


def competitive_seasons(session) -> list:
    """시즌 uuid별 티어셋 uuid 매핑 원천. 언어 무관."""
    return _ttl_value("comp_seasons", lambda: _fetch(session, "seasons/competitive", kind=list))


def resolve(session, uuid: str, lang: str = DEFAULT_LANG) -> SkinMeta:
    cname = f"skin_{lang}_{uuid}.json"
    cached = _read_json(cname)
    if cached and isinstance(cached.get("data"), dict) and cached["data"].get("uuid"):
        return parse_skinlevel(cached)
    d = _fetch(session, f"weapons/skinlevels/{uuid}", {"language": lang}, need="displayName")
    # 실패 응답을 캐시하면 영구 오염이라 폴백만 반환한다.
    if d is None:
        log.warning("스킨 해석 실패(캐시 안 함): %s", uuid)
        return SkinMeta(uuid=uuid, name=uuid[:8], icon="")
    data = {"data": {"uuid": uuid, **d}}
    _save_json(cname, data)
    return parse_skinlevel(data)


CARD_TYPE_ID = "3f296c07-64c3-494c-923b-fe692a4fa1bd"  # 플레이어 카드 (프로필 아이콘 해석에도 사용)

# ItemTypeID별 valorant-api 엔드포인트 (장식/번들 아이템 이름 해석용)
_ITEM_ENDPOINTS = {
    "e7c63390-eda7-46e0-bb7a-a6abdacd2433": "weapons/skinlevels",  # 스킨
    "d5f120f8-ff8c-4aac-92ea-f2b5acbe9475": "sprays",              # 스프레이
    "dd3bf334-87f3-40bd-b043-682a57a8dc3a": "buddies",             # 총기 부적
    CARD_TYPE_ID: "playercards",                                   # 플레이어 카드
    "de7caa6b-adf7-4588-bbd1-143831e786c6": "playertitles",        # 타이틀
    "01bb38e1-da47-4e6a-9b3d-945fe4655707": "agents",              # 요원
    "03a572de-4234-31ed-d344-ababa488f981": "flex",                # 플렉스 (2026-07 번들 실측)
}


def _va_meta(session, path: str, uuid: str, lang: str):
    """이름과 아이콘 URL, 없으면 None. displayName 누락도 None 이름이 캐시되지 않게 미스 처리"""
    d = _fetch(session, f"{path}/{uuid}", {"language": lang}, need="displayName")
    if d is None:
        return None
    return d["displayName"], d.get("displayIcon") or d.get("largeArt") or d.get("smallArt") or ""


def _cached_meta(session, uuid: str, lang: str, resolver, fallback):
    """이름, 아이콘은 uuid당 불변이라 파일 캐시 (매 /상점 API 호출 방지).

    resolver가 None이면 캐시하지 않는다: 일시 실패(404, 429)의 폴백값이 영구 캐시되는 오염 방지.
    """
    cname = f"meta_{lang}_{uuid}.json"
    cached = _read_json(cname)
    if cached and "name" in cached:
        return cached["name"], cached.get("icon") or ""
    m = resolver()
    if m is None:
        return fallback
    _save_json(cname, {"name": m[0], "icon": m[1]})
    return m


def resolve_item(session, type_id: str, item_id: str, lang: str = DEFAULT_LANG):
    """장식/번들 아이템의 (이름, 아이콘). 실패 시 (UUID앞8, ""), 캐시 안 함."""
    def _resolve():
        ep = _ITEM_ENDPOINTS.get(type_id)
        if not ep:
            return None
        paths = [ep, ep + "/levels"] if ep == "buddies" else [ep]  # 부적은 level 엔드포인트일 수 있음
        for path in paths:
            m = _va_meta(session, path, item_id, lang)
            if m:
                return m
        return None
    return _cached_meta(session, item_id, lang, _resolve, (item_id[:8], ""))


def resolve_bundle(session, data_asset_id: str, lang: str = DEFAULT_LANG):
    """번들의 (이름, 아이콘). 실패 시 ("번들", ""), 캐시 안 함."""
    return _cached_meta(session, data_asset_id, lang,
                        lambda: _va_meta(session, "bundles", data_asset_id, lang),
                        ("번들", ""))


def _hex_color(s: str):
    try:
        return int((s or "")[:6], 16)
    except ValueError:
        return None


def title_text(session, uuid: str) -> str:
    """장착 타이틀 텍스트. 미장착/실패 ""."""
    if not uuid:
        return ""

    def _resolve():
        d = _fetch(session, f"playertitles/{uuid}", {"language": DEFAULT_LANG}, need="titleText")
        return (d["titleText"], "") if d else None
    # 캐시 파일명이 스킨 meta와 겹치지 않게 uuid 자리에 접두사를 붙인다.
    return _cached_meta(session, f"title_{uuid}", DEFAULT_LANG, _resolve, ("", ""))[0]


def card_arts(session, uuid: str) -> dict:
    """플레이어 카드의 {icon(128²), wide(452×128)}. 실패 시 빈값(캐시 안 함)."""
    if not uuid:
        return {"icon": "", "wide": ""}
    cname = f"card_{uuid}.json"
    cached = _read_json(cname)
    if cached and "icon" in cached:
        return {"icon": cached["icon"], "wide": cached.get("wide") or ""}
    d = _fetch(session, f"playercards/{uuid}", {"language": DEFAULT_LANG})
    if d is None:
        return {"icon": "", "wide": ""}
    m = {"icon": d.get("displayIcon") or "", "wide": d.get("wideArt") or ""}
    _save_json(cname, m)
    return m


# ---- 컨텐츠 티어 (스킨 레벨 UUID별 대표색/이름/아이콘) ----
# skinlevels 단건엔 티어가 없어, skins의 levels[]+contentTierUuid로 매핑을 만든다.

def build_tier_index(session) -> dict:
    # 레벨 UUID: {"c": 대표색 int, "n": 티어명(ko), "i": 티어 아이콘 URL}
    tiers = _fetch(session, "contenttiers", {"language": DEFAULT_LANG}, list)
    skins = _fetch(session, "weapons/skins", kind=list)
    if tiers is None or skins is None:
        raise RuntimeError("컨텐츠 티어 목록 조회 실패")
    meta = {}
    for t in tiers:
        name = (t.get("displayName") or t.get("devName") or "").replace(" 에디션", "")
        # highlightColor는 "5a9fe233"(RGBA hex) 형태라 앞 6자리(RGB). 빈값/비hex여도 크래시 금지.
        hc = (t.get("highlightColor") or "")[:6]
        try:
            color = int(hc, 16)
        except ValueError:
            color = 0
        meta[t["uuid"]] = {"c": color, "n": name, "i": t.get("displayIcon") or ""}
    index = {}
    for s in skins:
        ct = s.get("contentTierUuid")
        if ct not in meta:
            continue
        for lv in s.get("levels", []):
            index[lv["uuid"]] = meta[ct]
    return index


_TIER_MEMO = None
_TIER_BUILT_AT = 0.0  # 미스 재빌드 쿨다운 기준 시각
_TIER_PATH = "tier_index_v2.json"
_TIER_RETRY = 600     # 재빌드에 실패했을 때 다시 시도하기까지의 간격


def _tier_index() -> dict:
    global _TIER_MEMO, _TIER_BUILT_AT
    if _TIER_MEMO is not None:
        return _TIER_MEMO
    with _CACHE_LOCK:
        if _TIER_MEMO is None:
            memo = _read_json(_TIER_PATH)
            if memo:  # 파일 나이 기준 쿨다운(오래됐으면 미스 시 즉시 재빌드)
                _TIER_BUILT_AT = os.path.getmtime(os.path.join(_CACHE_DIR, _TIER_PATH))
            _TIER_MEMO = memo or {}
        return _TIER_MEMO


def _tier_rebuild(session) -> dict:
    """미스 시 재빌드. 신규 패치 스킨과 빈 인덱스 대상이며 쿨다운은 _VERSION_TTL

    실패해도 기존 인덱스를 반환: 티어색은 장식 요소라 상점 조회를 실패시키면 안 됨.
    """
    global _TIER_MEMO, _TIER_BUILT_AT
    with _CACHE_LOCK:
        now = time.time()
        if now - _TIER_BUILT_AT < _VERSION_TTL:
            return _TIER_MEMO
        try:
            memo = build_tier_index(session)
        except Exception as e:
            log.warning("티어 인덱스 재빌드 실패: %s", e)
            memo = {}
        if not memo:
            _TIER_BUILT_AT = now - _VERSION_TTL + _TIER_RETRY
            return _TIER_MEMO
        _TIER_BUILT_AT = now
        _TIER_MEMO = memo
        _save_json(_TIER_PATH, memo)
        return memo


def tier_info(session, level_uuid: str):
    """스킨 레벨 UUID의 {"c","n","i"} 또는 None.

    인덱스에 없는 uuid는 신규 패치 스킨일 수 있어 재빌드 후 한 번 더 조회한다.
    """
    info = _tier_index().get(level_uuid)
    if info is None:
        info = _tier_rebuild(session).get(level_uuid)
    return info


def tier_color(session, level_uuid: str):
    info = tier_info(session, level_uuid)
    return info["c"] if info else None
