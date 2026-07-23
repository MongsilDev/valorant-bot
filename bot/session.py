import asyncio
import io
import time
from dataclasses import dataclass

from src.http import new_session
from src import riot_auth, store, valapi
from src.models import TokenSet


class SessionExpired(Exception):
    """ssid 만료/무효 — 재로그인 필요."""


class StoreError(Exception):
    """상점 조회 실패."""


@dataclass
class StoreSkin:
    name: str
    cost_vp: int
    icon: str


@dataclass
class StoreResult:
    skins: list
    reset_unix: int


def render_qr_png(url: str) -> bytes:
    import qrcode
    buf = io.BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


def _fetch_store_sync(ssid: str) -> StoreResult:
    s = new_session()
    try:
        access = riot_auth.reauth(s, ssid).access_token
    except Exception as e:
        raise SessionExpired(str(e))
    try:
        t = TokenSet(access_token=access)
        t.entitlements_token = riot_auth.fetch_entitlements(s, access)
        puuid = riot_auth.fetch_puuid(s, access)
        shard = riot_auth.fetch_shard(s, access)
        ver = valapi.client_version(s)
        raw = store.fetch_storefront(s, t, puuid, shard, ver)
        offers, remaining = store.parse_storefront(raw)
        skins = []
        for o in offers:
            meta = valapi.resolve(s, o.skin_uuid, lang="ko-KR")
            skins.append(StoreSkin(name=meta.name, cost_vp=o.cost_vp, icon=meta.icon))
    except Exception as e:
        raise StoreError(str(e))
    return StoreResult(skins=skins, reset_unix=int(time.time()) + remaining)


async def fetch_store(ssid: str) -> StoreResult:
    return await asyncio.to_thread(_fetch_store_sync, ssid)


def _start_login_sync():
    s = new_session()
    info = riot_auth.create_qr_login(s)
    info["qr_png"] = render_qr_png(info["qr_url"])
    return s, info


async def start_login():
    return await asyncio.to_thread(_start_login_sync)


async def poll_login(session_obj, sdk_sid: str):
    return await asyncio.to_thread(riot_auth.poll_once, session_obj, sdk_sid)


def _exchange_sync(login_token: str) -> str:
    ts = riot_auth.exchange_login_token(login_token)
    if not ts.ssid:
        raise StoreError("ssid 획득 실패")
    return ts.ssid


async def exchange(login_token: str) -> str:
    return await asyncio.to_thread(_exchange_sync, login_token)
