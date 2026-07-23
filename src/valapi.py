import json
import os

from src.models import SkinMeta

_CACHE_DIR = ".cache"
DEFAULT_LANG = "ko-KR"


def parse_skinlevel(data: dict) -> SkinMeta:
    d = data["data"]
    return SkinMeta(uuid=d["uuid"], name=d["displayName"], icon=d.get("displayIcon") or "")


def client_version(session) -> str:
    r = session.get("https://valorant-api.com/v1/version")
    return r.json()["data"]["riotClientVersion"]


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
