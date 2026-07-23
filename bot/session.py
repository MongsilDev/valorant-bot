import asyncio
import concurrent.futures as cf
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
    tier_color: int | None = None
    icon_png: bytes | None = None  # 정사각 패딩된 PNG(디스코드 썸네일 크롭 방지)


@dataclass
class StoreResult:
    skins: list
    reset_unix: int
    riot_id: str = ""


def render_qr_png(url: str) -> bytes:
    import qrcode
    buf = io.BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


def square_icon_png(session, uuid: str, url: str):
    """가로로 긴 스킨 이미지를 정사각(투명 여백)으로 패딩 → 디스코드 썸네일 크롭 방지.
    스킨 uuid로 파일 캐시. 실패 시 None(뷰가 원본 URL로 폴백)."""
    if not url:
        return None
    import os
    os.makedirs(".cache", exist_ok=True)
    p = os.path.join(".cache", f"icon_sq_{uuid}.png")
    if os.path.exists(p):
        return open(p, "rb").read()
    try:
        from PIL import Image
        raw = session.get(url).content
        im = Image.open(io.BytesIO(raw)).convert("RGBA")
        side = max(im.width, im.height)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2), im)
        buf = io.BytesIO()
        canvas.save(buf, format="PNG")
        data = buf.getvalue()
        open(p, "wb").write(data)
        return data
    except Exception:
        return None


def _call(fn, *args):
    # 병렬 호출용: 자체 세션 생성(httpx.Client는 스레드 동시사용 비안전) → 호출 → 정리.
    s2 = new_session()
    try:
        return fn(s2, *args)
    finally:
        try:
            s2.close()
        except Exception:
            pass


def _fetch_store_sync(ssid: str) -> StoreResult:
    s = new_session()
    try:
        access = riot_auth.reauth(s, ssid).access_token
    except Exception as e:
        raise SessionExpired(str(e))
    try:
        # reauth 이후 서로 독립인 3개 호출을 병렬로 (userinfo/entitlements/client_version).
        with cf.ThreadPoolExecutor(max_workers=3) as ex:
            f_info = ex.submit(_call, riot_auth.fetch_userinfo, access)
            f_ent = ex.submit(_call, riot_auth.fetch_entitlements, access)
            f_ver = ex.submit(_call, valapi.client_version)
            info = f_info.result()
            ent = f_ent.result()
            ver = f_ver.result()
        puuid = info["sub"]
        acct = info.get("acct") or {}
        gn, tl = acct.get("game_name") or "", acct.get("tag_line") or ""
        riot_id = f"{gn}#{tl}" if gn and tl else ""
        t = TokenSet(access_token=access, entitlements_token=ent)
        shard = riot_auth.fetch_shard(s, access)
        raw = store.fetch_storefront(s, t, puuid, shard, ver)
        offers, remaining = store.parse_storefront(raw)
        skins = []
        for o in offers:
            meta = valapi.resolve(s, o.skin_uuid, lang="ko-KR")
            color = valapi.tier_color(s, o.skin_uuid)
            icon_png = square_icon_png(s, o.skin_uuid, meta.icon)
            skins.append(StoreSkin(name=meta.name, cost_vp=o.cost_vp, icon=meta.icon,
                                   tier_color=color, icon_png=icon_png))
    except Exception as e:
        raise StoreError(str(e))
    return StoreResult(skins=skins, reset_unix=int(time.time()) + remaining, riot_id=riot_id)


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
