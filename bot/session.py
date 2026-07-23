import asyncio
import concurrent.futures as cf
import io
import time
from dataclasses import dataclass, field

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


@dataclass
class NightSkin:
    name: str
    disc: int
    base: int
    pct: int
    icon: str = ""
    tier_color: int | None = None


@dataclass
class BundleInfo:
    name: str
    disc: int
    base: int
    pct: int
    count: int
    icon: str = ""


@dataclass
class Accessory:
    name: str
    kc: int
    icon: str = ""


@dataclass
class StoreResult:
    skins: list
    reset_unix: int  # 초기화 시각(unix) = 조회시각 + API remaining (원시값 그대로)
    riot_id: str = ""
    night_market: list = field(default_factory=list)  # NightSkin (야시장, 비활성 시 빈 리스트)
    bundle: object = None                              # BundleInfo (번들)
    accessory: list = field(default_factory=list)      # Accessory (장식)
    vp: int = 0                                        # 지갑 VP
    kc: int = 0                                        # 지갑 KC
    night_reset: int = 0                               # 야시장 만료(unix) — 상점마다 다름
    bundle_reset: int = 0                              # 번들 만료(unix)
    accessory_reset: int = 0                           # 장식 만료(unix)


def render_qr_png(url: str) -> bytes:
    import qrcode
    buf = io.BytesIO()
    qrcode.make(url).save(buf, format="PNG")
    return buf.getvalue()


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
            skins.append(StoreSkin(name=meta.name, cost_vp=o.cost_vp, icon=meta.icon,
                                   tier_color=color))
        # 야시장(BonusStore) — 활성 시에만. 스킨이라 티어색도 적용.
        night, night_rem = [], 0
        nm_parsed = store.parse_night_market(raw)
        if nm_parsed:
            nm_offers, night_rem = nm_parsed
            for x in nm_offers:
                nm = valapi.resolve(s, x["skin_uuid"], lang="ko-KR")
                night.append(NightSkin(name=nm.name, disc=x["disc"], base=x["base"], pct=x["pct"],
                                       icon=nm.icon, tier_color=valapi.tier_color(s, x["skin_uuid"])))
        # 번들(FeaturedBundle)
        bundle, bundle_rem = None, 0
        b = store.parse_bundle(raw)
        if b:
            bname, bicon = valapi.resolve_bundle(s, b["data_asset_id"])
            bundle = BundleInfo(name=bname, disc=b["disc"], base=b["base"], pct=b["pct"],
                                count=b["count"], icon=bicon)
            bundle_rem = b["remaining"]
        # 장식(AccessoryStore) — 킹덤크레딧
        accessory = []
        acc_items, acc_rem = store.parse_accessory(raw)
        for x in acc_items:
            aname, aicon = valapi.resolve_item(s, x["type_id"], x["item_id"])
            accessory.append(Accessory(name=aname, kc=x["kc"], icon=aicon))
        # 지갑 잔액
        wallet = store.fetch_wallet(s, t, puuid, shard, ver)
    except Exception as e:
        raise StoreError(str(e))

    # 상점마다 만료시간이 다름 → 각각 분 올림해 정각으로 맞춤(API가 …:59:59로 주므로).
    def _reset(rem):
        return ((int(time.time()) + rem + 59) // 60) * 60 if rem else 0
    return StoreResult(skins=skins, reset_unix=_reset(remaining), riot_id=riot_id,
                       night_market=night, bundle=bundle, accessory=accessory,
                       vp=wallet["vp"], kc=wallet["kc"],
                       night_reset=_reset(night_rem), bundle_reset=_reset(bundle_rem),
                       accessory_reset=_reset(acc_rem))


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
