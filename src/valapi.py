import json
import os
import tempfile
import threading
import time

from src.models import SkinMeta

_CACHE_DIR = ".cache"
DEFAULT_LANG = "ko-KR"
# /상점은 유저마다 별도 스레드(asyncio.to_thread)에서 돌고 모든 유저가 같은 로테이션(=같은 캐시파일)을
# 조회하므로, 캐시 쓰기는 반드시 원자적이어야 한다(동시 truncate+write → 파일 손상 → 이후 전원 크래시).
_CACHE_LOCK = threading.Lock()


def _atomic_write_json(path: str, obj) -> None:
    """임시파일에 쓴 뒤 os.replace로 원자 교체 — 읽는 쪽은 항상 완전한 파일만 본다."""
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
_VERSION_TTL = 6 * 3600  # 클라이언트 버전은 패치 때만 바뀜 → 6시간 캐시


def client_version(session) -> str:
    now = time.time()
    if _VERSION_CACHE["v"] and now - _VERSION_CACHE["t"] < _VERSION_TTL:
        return _VERSION_CACHE["v"]
    r = session.get("https://valorant-api.com/v1/version")
    v = r.json()["data"]["riotClientVersion"]
    _VERSION_CACHE["v"] = v
    _VERSION_CACHE["t"] = now
    return v


_MAPS_CACHE = {}  # lang -> {"v": maps, "t": time} — 맵 목록도 패치 때만 바뀜 → 버전과 같은 TTL


def cached_maps(lang: str = DEFAULT_LANG):
    """TTL 유효한 맵 목록 캐시. 미스면 None — 호출부가 세션 생성 없이 히트를 먼저 확인할 수 있게."""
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
    r = session.get(f"https://valorant-api.com/v1/weapons/skinlevels/{uuid}",
                    params={"language": lang})
    # 비200(신규스킨 404·레이트리밋 429·5xx)이나 스키마 이상 시 폴백 + 캐시 안 함(에러응답 오염 방지).
    if r.status_code != 200:
        return SkinMeta(uuid=uuid, name=uuid[:8], icon="")
    data = r.json()
    if not isinstance(data.get("data"), dict):
        return SkinMeta(uuid=uuid, name=uuid[:8], icon="")
    _atomic_write_json(cpath, data)  # 성공만 캐시(원자적)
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
    """(이름, 아이콘 URL) 또는 None. displayName이 없으면 미스로 취급(None 이름 캐시 방지)."""
    r = session.get(f"https://valorant-api.com/v1/{path}/{uuid}", params={"language": lang})
    if r.status_code == 200:
        d = r.json()["data"]
        name = d.get("displayName")
        if not name:
            return None
        icon = d.get("displayIcon") or d.get("largeArt") or d.get("smallArt") or ""
        return name, icon
    return None


def _cached_meta(session, uuid: str, lang: str, resolver, fallback):
    """이름·아이콘은 uuid당 불변 → 파일 캐시 (매 /상점 API 호출 방지).

    resolver가 None(미해석)이면 캐시에 쓰지 않고 fallback 반환 —
    일시 실패(신규 아이템 404·429 등)의 폴백값이 영구 캐시되는 오염 방지(resolve()와 동일 원칙).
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
    """장식/번들 아이템 → (이름, 아이콘). 실패 시 (UUID앞8, "") — 캐시 안 함."""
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
    """번들 → (이름, 아이콘). 실패 시 ("번들", "") — 캐시 안 함."""
    return _cached_meta(session, data_asset_id, lang,
                        lambda: _va_meta(session, "bundles", data_asset_id, lang),
                        ("번들", ""))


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
_TIER_BUILT_AT = 0.0  # 마지막 빌드/재빌드 시각 — 미스 재빌드 쿨다운용
_TIER_PATH = "tier_index_v2.json"


def _tier_index(session) -> dict:
    global _TIER_MEMO, _TIER_BUILT_AT
    if _TIER_MEMO is not None:
        return _TIER_MEMO
    # 동시 /상점 시 이중 빌드(4회 중복 네트워크)·동시 파일쓰기 방지 — 락 안에서 double-check.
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

    실패해도 기존 인덱스를 반환 — 티어색은 장식 요소라 상점 조회를 죽이면 안 됨.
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

    인덱스에 없는 uuid는 신규 패치 스킨일 수 있어 재빌드 후 한 번 더 조회
    (영구 캐시가 신 스킨의 티어색을 영영 못 내던 문제 방지)."""
    info = _tier_index(session).get(level_uuid)
    if info is None:
        info = _tier_rebuild(session).get(level_uuid)
    return info


def tier_color(session, level_uuid: str):  # 하위호환
    info = tier_info(session, level_uuid)
    return info["c"] if info else None
