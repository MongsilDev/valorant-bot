import json
import os

from src.models import SkinMeta

_CACHE_DIR = ".cache"


def parse_skinlevel(data: dict) -> SkinMeta:
    d = data["data"]
    return SkinMeta(uuid=d["uuid"], name=d["displayName"], icon=d.get("displayIcon") or "")


def client_version(session) -> str:
    r = session.get("https://valorant-api.com/v1/version")
    return r.json()["data"]["riotClientVersion"]


def resolve(session, uuid: str) -> SkinMeta:
    os.makedirs(_CACHE_DIR, exist_ok=True)
    cpath = os.path.join(_CACHE_DIR, f"skin_{uuid}.json")
    if os.path.exists(cpath):
        return parse_skinlevel(json.load(open(cpath)))
    r = session.get(f"https://valorant-api.com/v1/weapons/skinlevels/{uuid}")
    data = r.json()
    json.dump(data, open(cpath, "w"))
    return parse_skinlevel(data)
