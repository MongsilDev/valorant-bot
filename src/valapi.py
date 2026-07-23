import json
import os
import time

from src.models import SkinMeta

_CACHE_DIR = ".cache"
DEFAULT_LANG = "ko-KR"


def parse_skinlevel(data: dict) -> SkinMeta:
    d = data["data"]
    return SkinMeta(uuid=d["uuid"], name=d["displayName"], icon=d.get("displayIcon") or "")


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
    json.dump(data, open(cpath, "w"))  # 성공만 캐시
    return parse_skinlevel(data)


# ItemTypeID → valorant-api 엔드포인트 (장식/번들 아이템 이름 해석용)
_ITEM_ENDPOINTS = {
    "e7c63390-eda7-46e0-bb7a-a6abdacd2433": "weapons/skinlevels",  # 스킨
    "d5f120f8-ff8c-4aac-92ea-f2b5acbe9475": "sprays",              # 스프레이
    "dd3bf334-87f3-40bd-b043-682a57a8dc3a": "buddies",             # 총기 부적
    "3f296c07-64c3-494c-923b-fe692a4fa1bd": "playercards",         # 플레이어 카드
    "de7caa6b-adf7-4588-bbd1-143831e786c6": "playertitles",        # 타이틀
    "01bb38e1-da47-4e6a-9b3d-945fe4655707": "agents",              # 요원
}


def _va_meta(session, path: str, uuid: str, lang: str):
    """(이름, 아이콘 URL) 또는 None."""
    r = session.get(f"https://valorant-api.com/v1/{path}/{uuid}", params={"language": lang})
    if r.status_code == 200:
        d = r.json()["data"]
        icon = d.get("displayIcon") or d.get("largeArt") or d.get("smallArt") or ""
        return d.get("displayName"), icon
    return None


def _cached_meta(session, uuid: str, lang: str, resolver):
    # 이름·아이콘은 uuid당 불변 → 파일 캐시 (매 /상점 API 호출 방지)
    os.makedirs(_CACHE_DIR, exist_ok=True)
    cp = os.path.join(_CACHE_DIR, f"meta_{lang}_{uuid}.json")
    if os.path.exists(cp):
        d = json.load(open(cp))
        return d["name"], d["icon"]
    name, icon = resolver()
    json.dump({"name": name, "icon": icon}, open(cp, "w"))
    return name, icon


def resolve_item(session, type_id: str, item_id: str, lang: str = DEFAULT_LANG):
    """장식/번들 아이템 → (이름, 아이콘). 실패 시 (UUID앞8, "")."""
    def _resolve():
        ep = _ITEM_ENDPOINTS.get(type_id)
        if not ep:
            return item_id[:8], ""
        paths = [ep, ep + "/levels"] if ep == "buddies" else [ep]  # 부적은 level 엔드포인트일 수 있음
        for path in paths:
            m = _va_meta(session, path, item_id, lang)
            if m:
                return m
        return item_id[:8], ""
    return _cached_meta(session, item_id, lang, _resolve)


def resolve_bundle(session, data_asset_id: str, lang: str = DEFAULT_LANG):
    """번들 → (이름, 아이콘)."""
    return _cached_meta(session, data_asset_id, lang,
                        lambda: _va_meta(session, "bundles", data_asset_id, lang) or ("번들", ""))


# ---- 컨텐츠 티어 (스킨 레벨 UUID → 대표색/이름/아이콘) ----
# skinlevels 단건엔 티어가 없어, skins의 levels[]+contentTierUuid로 매핑을 만든다.

def build_tier_index(session) -> dict:
    # 레벨 UUID → {"c": 대표색 int, "n": 티어명(ko), "i": 티어 아이콘 URL}
    tiers = session.get("https://valorant-api.com/v1/contenttiers",
                        params={"language": "ko-KR"}).json()["data"]
    meta = {}
    for t in tiers:
        name = (t.get("displayName") or t["devName"]).replace(" 에디션", "")
        meta[t["uuid"]] = {"c": int(t["highlightColor"][:6], 16), "n": name,
                           "i": t.get("displayIcon") or ""}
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


def _tier_index(session) -> dict:
    global _TIER_MEMO
    if _TIER_MEMO is None:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        p = os.path.join(_CACHE_DIR, "tier_index_v2.json")
        if os.path.exists(p):
            _TIER_MEMO = json.load(open(p))
        else:
            _TIER_MEMO = build_tier_index(session)
            json.dump(_TIER_MEMO, open(p, "w"))
    return _TIER_MEMO


def tier_info(session, level_uuid: str):
    """스킨 레벨 UUID → {"c","n","i"} 또는 None."""
    return _tier_index(session).get(level_uuid)


def tier_color(session, level_uuid: str):  # 하위호환
    info = tier_info(session, level_uuid)
    return info["c"] if info else None
