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
    data = r.json()
    json.dump(data, open(cpath, "w"))
    return parse_skinlevel(data)


# ---- 컨텐츠 티어 색상 (스킨 레벨 UUID → 대표색 RGB int) ----
# skinlevels 단건엔 티어가 없어, skins의 levels[]+contentTierUuid로 매핑을 만든다.

def build_tier_index(session) -> dict:
    tiers = session.get("https://valorant-api.com/v1/contenttiers").json()["data"]
    color_by_tier = {t["uuid"]: int(t["highlightColor"][:6], 16) for t in tiers}
    skins = session.get("https://valorant-api.com/v1/weapons/skins").json()["data"]
    index = {}
    for s in skins:
        ct = s.get("contentTierUuid")
        if ct not in color_by_tier:
            continue
        for lv in s.get("levels", []):
            index[lv["uuid"]] = color_by_tier[ct]
    return index


_TIER_MEMO = None


def tier_color(session, level_uuid: str):
    """스킨 레벨 UUID → 티어 대표색(RGB int) 또는 None. 인덱스는 파일+메모리 캐시."""
    global _TIER_MEMO
    if _TIER_MEMO is None:
        os.makedirs(_CACHE_DIR, exist_ok=True)
        p = os.path.join(_CACHE_DIR, "tier_index.json")
        if os.path.exists(p):
            _TIER_MEMO = json.load(open(p))
        else:
            _TIER_MEMO = build_tier_index(session)
            json.dump(_TIER_MEMO, open(p, "w"))
    return _TIER_MEMO.get(level_uuid)
