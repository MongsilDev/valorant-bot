import json
import os
import tempfile
import threading
import time

from src.models import SkinMeta

_CACHE_DIR = ".cache"
DEFAULT_LANG = "ko-KR"
# /상점은 유저별 스레드로 돌고 캐시는 전 유저 공유다.
_CACHE_LOCK = threading.Lock()

_VA_BASE = "https://valorant-api.com/v1"
# Astra(teamfortuna.xyz): valorant-api와 스키마 호환 무료 API. 신 패치 반영이 더 빨라
# 신상 출시 직후 valorant-api 미수록 공백을 메우는 2차 소스로만 조회한다.
# 공식 사용법: API 키 없음, "{AppName}/{Version} (+URL)" 형식 User-Agent 필수. 없으면 403.
_ASTRA_BASE = "https://astra.teamfortuna.xyz/v1"
_ASTRA_HEADERS = {"User-Agent": "mongsil-valorant-bot/1.0 (+https://mongsil.dev)"}


def _fetch_json(session, url: str, lang: str, headers: dict | None = None):
    """유효한 {"data": {...}} 응답이면 JSON 전체, 아니면 None."""
    r = session.get(url, params={"language": lang}, headers=headers)
    if r.status_code != 200:
        return None
    data = r.json()
    return data if isinstance(data.get("data"), dict) else None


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
    # displayName이 null이면 SkinMeta(name:str) 검증 실패 → uuid 앞8자리 폴백(데일리 전체 실패 방지).
    return SkinMeta(uuid=d["uuid"], name=d.get("displayName") or d["uuid"][:8],
                    icon=d.get("displayIcon") or "")


_VERSION_CACHE = {"v": None, "t": 0.0}
_VERSION_TTL = 6 * 3600  # 클라이언트 버전은 패치 때만 바뀐다


def client_version(session) -> str:
    now = time.time()
    if _VERSION_CACHE["v"] and now - _VERSION_CACHE["t"] < _VERSION_TTL:
        return _VERSION_CACHE["v"]
    # 프로세스 재시작 직후 첫 조회가 네트워크를 타지 않게 파일로도 얹어둔다.
    p = os.path.join(_CACHE_DIR, "client_version.json")
    try:
        d = json.load(open(p))
        if now - d["t"] < _VERSION_TTL:
            _VERSION_CACHE["v"] = d["v"]
            _VERSION_CACHE["t"] = d["t"]
            return d["v"]
    except Exception:
        pass
    r = session.get("https://valorant-api.com/v1/version")
    v = r.json()["data"]["riotClientVersion"]
    _VERSION_CACHE["v"] = v
    _VERSION_CACHE["t"] = now
    try:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        _atomic_write_json(p, {"v": v, "t": now})
    except Exception as e:
        print("[valorant-bot] 버전 캐시 저장 실패(무시):", e, flush=True)
    return v


_MAPS_CACHE = {}  # lang -> {"v": maps, "t": time}, 맵 목록도 패치 때만 바뀜 → 버전과 같은 TTL


def cached_maps(lang: str = DEFAULT_LANG):
    """TTL 유효한 맵 목록 캐시. 미스면 None을 준다(호출부가 세션 생성 전에 히트를 확인할 수 있게)."""
    c = _MAPS_CACHE.get(lang)
    if c and time.time() - c["t"] < _VERSION_TTL:
        return c["v"]
    return None


def standard_maps(session, lang: str = DEFAULT_LANG) -> list:
    """스탠다드(폭탄 설치) 맵 목록 [{name, icon}]. 난투/사격장 등은 tacticalDescription 부재로 제외."""
    now = time.time()
    cached = cached_maps(lang)
    if cached is not None:
        return cached
    c = _MAPS_CACHE.get(lang)
    r = session.get("https://valorant-api.com/v1/maps", params={"language": lang})
    if r.status_code != 200:
        return c["v"] if c else []  # 실패 시 stale이라도 반환
    maps = [{"name": m["displayName"],
             "icon": m.get("listViewIcon") or m.get("splash") or ""}
            for m in r.json().get("data") or [] if m.get("tacticalDescription")]
    if maps:
        _MAPS_CACHE[lang] = {"v": maps, "t": now}
    return maps


def _cache_path(uuid: str, lang: str) -> str:
    return os.path.join(_CACHE_DIR, f"skin_{lang}_{uuid}.json")


def resolve(session, uuid: str, lang: str = DEFAULT_LANG) -> SkinMeta:
    os.makedirs(_CACHE_DIR, exist_ok=True)
    cpath = _cache_path(uuid, lang)
    if os.path.exists(cpath):
        return parse_skinlevel(json.load(open(cpath)))
    data = _fetch_json(session, f"{_VA_BASE}/weapons/skinlevels/{uuid}", lang)
    if data is None:
        data = _fetch_json(session, f"{_ASTRA_BASE}/weapons/skinlevels/{uuid}", lang,
                           headers=_ASTRA_HEADERS)
        if data is not None:
            print(f"[valorant-bot] astra 폴백 해석: skinlevels/{uuid}", flush=True)
    # 실패 응답을 캐시하면 영구 오염이라 폴백만 준다.
    if data is None:
        print(f"[valorant-bot] 스킨 해석 실패(캐시 안 함): {uuid}", flush=True)
        return SkinMeta(uuid=uuid, name=uuid[:8], icon="")
    _atomic_write_json(cpath, data)
    return parse_skinlevel(data)


CARD_TYPE_ID = "3f296c07-64c3-494c-923b-fe692a4fa1bd"  # 플레이어 카드 (프로필 아이콘 해석에도 사용)

# ItemTypeID → valorant-api 엔드포인트 (장식/번들 아이템 이름 해석용)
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
    """(이름, 아이콘 URL) 또는 None. displayName이 없으면 미스로 취급(None 이름 캐시 방지).

    valorant-api 미스는 Astra로 한 번 더 시도한다.
    """
    for base, headers in ((_VA_BASE, None), (_ASTRA_BASE, _ASTRA_HEADERS)):
        data = _fetch_json(session, f"{base}/{path}/{uuid}", lang, headers=headers)
        if data is None:
            continue
        d = data["data"]
        name = d.get("displayName")
        if not name:
            continue
        if base == _ASTRA_BASE:
            print(f"[valorant-bot] astra 폴백 해석: {path}/{uuid}", flush=True)
        icon = d.get("displayIcon") or d.get("largeArt") or d.get("smallArt") or ""
        return name, icon
    return None


def _cached_meta(session, uuid: str, lang: str, resolver, fallback):
    """이름, 아이콘은 uuid당 불변 → 파일 캐시 (매 /상점 API 호출 방지).

    resolver가 None이면 캐시하지 않는다: 일시 실패(404, 429)의 폴백값이 영구 캐시되는 오염 방지.
    """
    os.makedirs(_CACHE_DIR, exist_ok=True)
    cp = os.path.join(_CACHE_DIR, f"meta_{lang}_{uuid}.json")
    if os.path.exists(cp):
        d = json.load(open(cp))
        return d["name"], d["icon"]
    m = resolver()
    if m is None:
        return fallback
    _atomic_write_json(cp, {"name": m[0], "icon": m[1]})
    return m


def resolve_item(session, type_id: str, item_id: str, lang: str = DEFAULT_LANG):
    """장식/번들 아이템 → (이름, 아이콘). 실패 시 (UUID앞8, ""), 캐시 안 함."""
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
    """번들 → (이름, 아이콘). 실패 시 ("번들", ""), 캐시 안 함."""
    return _cached_meta(session, data_asset_id, lang,
                        lambda: _va_meta(session, "bundles", data_asset_id, lang),
                        ("번들", ""))


# ---- 리스트형 메타 (시즌·티어셋): 패치 때만 바뀜 → 버전과 같은 TTL, 파일+메모리 캐시 ----
_TTL_MEMO = {}  # key -> {"v": data, "t": time}


def _ttl_list(session, key: str, url: str, params: dict | None = None) -> list:
    now = time.time()
    c = _TTL_MEMO.get(key)
    if c and now - c["t"] < _VERSION_TTL:
        return c["v"]
    os.makedirs(_CACHE_DIR, exist_ok=True)
    p = os.path.join(_CACHE_DIR, f"{key}.json")
    try:
        d = json.load(open(p))
        if now - d["t"] < _VERSION_TTL:
            _TTL_MEMO[key] = {"v": d["v"], "t": d["t"]}
            return d["v"]
    except Exception:
        pass
    r = session.get(url, params=params or {})
    if r.status_code != 200:
        if c:
            return c["v"]  # stale이라도 반환
        raise RuntimeError(f"{key} 조회 실패: {r.status_code}")
    data = r.json().get("data") or []
    _TTL_MEMO[key] = {"v": data, "t": now}
    try:
        _atomic_write_json(p, {"v": data, "t": now})
    except Exception as e:
        print(f"[valorant-bot] {key} 캐시 저장 실패(무시):", e, flush=True)
    return data


def tier_sets(session) -> list:
    """경쟁전 티어 세트 전체(에피소드별). 마지막 요소가 현행 세트."""
    return _ttl_list(session, "tier_sets",
                     f"{_VA_BASE}/competitivetiers", {"language": DEFAULT_LANG})


def seasons(session) -> list:
    return _ttl_list(session, "seasons",
                     f"{_VA_BASE}/seasons", {"language": DEFAULT_LANG})


def competitive_seasons(session) -> list:
    """시즌 uuid → 티어셋 uuid 매핑 원천. 언어 무관."""
    return _ttl_list(session, "comp_seasons", f"{_VA_BASE}/seasons/competitive")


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
        for base, headers in ((_VA_BASE, None), (_ASTRA_BASE, _ASTRA_HEADERS)):
            data = _fetch_json(session, f"{base}/playertitles/{uuid}", DEFAULT_LANG,
                               headers=headers)
            if data is not None and data["data"].get("titleText"):
                return data["data"]["titleText"], ""
        return None
    # 캐시 파일명이 스킨 meta와 겹치지 않게 uuid 자리에 접두사를 붙인다.
    return _cached_meta(session, f"title_{uuid}", DEFAULT_LANG, _resolve, ("", ""))[0]


def card_arts(session, uuid: str) -> dict:
    """플레이어 카드 → {icon(128²), wide(452×128)}. 실패 시 빈값(캐시 안 함)."""
    if not uuid:
        return {"icon": "", "wide": ""}
    os.makedirs(_CACHE_DIR, exist_ok=True)
    cp = os.path.join(_CACHE_DIR, f"card_{uuid}.json")
    if os.path.exists(cp):
        return json.load(open(cp))
    data = _fetch_json(session, f"{_VA_BASE}/playercards/{uuid}", DEFAULT_LANG)
    if data is None:
        data = _fetch_json(session, f"{_ASTRA_BASE}/playercards/{uuid}", DEFAULT_LANG,
                           headers=_ASTRA_HEADERS)
    if data is None:
        return {"icon": "", "wide": ""}
    d = data["data"]
    m = {"icon": d.get("displayIcon") or "", "wide": d.get("wideArt") or ""}
    _atomic_write_json(cp, m)
    return m


# ---- 컨텐츠 티어 (스킨 레벨 UUID → 대표색/이름/아이콘) ----
# skinlevels 단건엔 티어가 없어, skins의 levels[]+contentTierUuid로 매핑을 만든다.

def build_tier_index(session) -> dict:
    # 레벨 UUID → {"c": 대표색 int, "n": 티어명(ko), "i": 티어 아이콘 URL}
    tiers = session.get("https://valorant-api.com/v1/contenttiers",
                        params={"language": "ko-KR"}).json()["data"]
    meta = {}
    for t in tiers:
        name = (t.get("displayName") or t["devName"]).replace(" 에디션", "")
        # highlightColor는 "5a9fe233"(RGBA hex) 형태 → 앞 6자리(RGB). 빈값/비hex여도 크래시 금지.
        hc = (t.get("highlightColor") or "")[:6]
        try:
            color = int(hc, 16)
        except ValueError:
            color = 0
        meta[t["uuid"]] = {"c": color, "n": name, "i": t.get("displayIcon") or ""}
    skins = session.get("https://valorant-api.com/v1/weapons/skins").json()["data"]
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


def _tier_index(session) -> dict:
    global _TIER_MEMO, _TIER_BUILT_AT
    if _TIER_MEMO is not None:
        return _TIER_MEMO
    # 동시 /상점 시 이중 빌드(4회 중복 네트워크), 동시 파일쓰기 방지, 락 안에서 double-check.
    with _CACHE_LOCK:
        if _TIER_MEMO is not None:
            return _TIER_MEMO
        os.makedirs(_CACHE_DIR, exist_ok=True)
        p = os.path.join(_CACHE_DIR, _TIER_PATH)
        if os.path.exists(p):
            memo = json.load(open(p))
            _TIER_BUILT_AT = os.path.getmtime(p)  # 파일 나이 기준 쿨다운(오래됐으면 미스 시 즉시 재빌드)
        else:
            memo = build_tier_index(session)
            _atomic_write_json(p, memo)
            _TIER_BUILT_AT = time.time()
        _TIER_MEMO = memo
    return _TIER_MEMO


def _tier_rebuild(session) -> dict:
    """미스(신규 패치 스킨) 시 인덱스 재빌드. 쿨다운(_VERSION_TTL)으로 무의미한 반복 방지.

    실패해도 기존 인덱스를 반환: 티어색은 장식 요소라 상점 조회를 죽이면 안 됨.
    """
    global _TIER_MEMO, _TIER_BUILT_AT
    with _CACHE_LOCK:
        if time.time() - _TIER_BUILT_AT < _VERSION_TTL:
            return _TIER_MEMO or {}
        _TIER_BUILT_AT = time.time()  # 실패해도 쿨다운(연속 미스가 매번 네트워크 타지 않게)
        try:
            memo = build_tier_index(session)
        except Exception as e:
            print("[valorant-bot] 티어 인덱스 재빌드 실패:", e, flush=True)
            return _TIER_MEMO or {}
        _atomic_write_json(os.path.join(_CACHE_DIR, _TIER_PATH), memo)
        _TIER_MEMO = memo
    return memo


def tier_info(session, level_uuid: str):
    """스킨 레벨 UUID → {"c","n","i"} 또는 None.

    인덱스에 없는 uuid는 신규 패치 스킨일 수 있어 재빌드 후 한 번 더 조회한다.
    """
    info = _tier_index(session).get(level_uuid)
    if info is None:
        info = _tier_rebuild(session).get(level_uuid)
    return info


def tier_color(session, level_uuid: str):
    info = tier_info(session, level_uuid)
    return info["c"] if info else None
