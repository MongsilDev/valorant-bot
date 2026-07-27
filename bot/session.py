import asyncio
import concurrent.futures as cf
import io
import time
from dataclasses import dataclass, field

from src.http import new_session
from src import riot_auth, store, valapi
from src.models import TokenSet


class SessionExpired(Exception):
    """인증 쿠키 만료/무효 — 재로그인 필요."""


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
class BundleItemView:
    name: str
    base: int         # 개별 원가(VP)
    disc: int         # 개별 할인가(VP)
    pct: int = 0      # 개별 할인율(%)
    amount: int = 1
    icon: str = ""


@dataclass
class BundleInfo:
    name: str
    disc: int
    base: int
    pct: int
    icon: str = ""
    items: list = field(default_factory=list)  # BundleItemView (구성 상세, 표시 상한까지만)
    more: int = 0        # 표시 상한을 넘어 생략된 구성 수 (0이면 전부 표시됨)
    reset_unix: int = 0  # 번들별 만료(unix) — 동시 운영 번들마다 다를 수 있음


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
    bundles: list = field(default_factory=list)        # BundleInfo (동시 운영 번들 목록)
    accessory: list = field(default_factory=list)      # Accessory (장식)
    vp: int = 0                                        # 지갑 VP
    kc: int = 0                                        # 지갑 KC
    card_icon: str = ""                                # 장착 플레이어 카드 아이콘(프로필 사진)
    night_reset: int = 0                               # 야시장 만료(unix) — 상점마다 다름
    accessory_reset: int = 0                           # 장식 만료(unix)
    cookies: list = field(default_factory=list)        # 재인증으로 회전된 최신 인증 쿠키(재저장용)


@dataclass
class AccountInfo:
    riot_id: str = ""    # 게임네임#태그
    shard: str = ""      # 서버(kr/ap/na/eu)
    card_icon: str = ""  # 장착 플레이어 카드 아이콘
    cookies: list = field(default_factory=list)  # 재인증으로 회전된 최신 인증 쿠키(재저장용)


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


def _safe(label: str, fn, default):
    """선택 상점 조회를 best-effort로 — 실패해도 로그만 남기고 default 반환(핵심 상점은 유지)."""
    try:
        return fn()
    except Exception as e:
        print(f"[valorant-bot] {label} 조회 실패(생략):", e, flush=True)
        return default


def _reset_ts(rem: int) -> int:
    """남은초 → 만료 unix. API가 …:59:59로 주므로 분 올림해 정각으로."""
    return ((int(time.time()) + rem + 59) // 60) * 60 if rem else 0


def _reauth(s, cookies):
    """쿠키 재인증 → TokenSet(access_token·id_token·회전된 cookies). 실패는 곧 재로그인 필요."""
    try:
        return riot_auth.reauth(s, cookies)
    except Exception as e:
        raise SessionExpired(str(e))


def _riot_id(info: dict) -> str:
    acct = info.get("acct") or {}
    gn, tl = acct.get("game_name") or "", acct.get("tag_line") or ""
    return f"{gn}#{tl}" if gn and tl else ""


def _card_icon(s, t: TokenSet, puuid: str, shard: str, ver: str) -> str:
    """장착 플레이어 카드(프로필 사진) 아이콘. resolve_item의 meta 파일캐시 재사용."""
    cid = store.fetch_player_card_id(s, t, puuid, shard, ver)
    if not cid:
        return ""
    return valapi.resolve_item(s, valapi.CARD_TYPE_ID, cid)[1]


_MAX_BUNDLE_ITEMS = 8  # views 번들 카드 표시 상한과 일치 — 초과분은 렌더 안 되므로 해석 생략


def _fetch_store_sync(cookies) -> StoreResult:
    s = new_session()
    try:
        return _fetch_store_with(s, cookies)
    finally:
        s.close()


def _fetch_store_with(s, cookies) -> StoreResult:
    reauthed = _reauth(s, cookies)
    access = reauthed.access_token

    # 인증 3종 병렬(userinfo/entitlements/client_version).
    try:
        with cf.ThreadPoolExecutor(max_workers=3) as ex:
            f_info = ex.submit(_call, riot_auth.fetch_userinfo, access)
            f_ent = ex.submit(_call, riot_auth.fetch_entitlements, access)
            f_ver = ex.submit(_call, valapi.client_version)
            # userinfo/entitlements는 200이어도 필드 누락 시 = 토큰 사실상 만료 → 재로그인 유도.
            try:
                info = f_info.result()
                ent = f_ent.result()
                puuid = info["sub"]
            except KeyError as e:
                raise SessionExpired(f"인증 응답 필드 없음(만료 추정): {e}")
            # client_version은 서드파티(valorant-api) 조회 — 실패는 ssid 만료와 무관(StoreError).
            ver = f_ver.result()
    except SessionExpired:
        raise
    except Exception as e:
        raise StoreError(str(e))

    riot_id = _riot_id(info)
    t = TokenSet(access_token=access, entitlements_token=ent)

    # 핵심: 오늘의 상점(daily). 여기 실패는 표시할 게 없으므로 전체 실패.
    try:
        shard = riot_auth.fetch_shard(s, access, reauthed.id_token)
        raw = store.fetch_storefront(s, t, puuid, shard, ver)
        offers, remaining = store.parse_storefront(raw)
        skins = [
            StoreSkin(name=(m := valapi.resolve(s, o.skin_uuid, lang="ko-KR")).name,
                      cost_vp=o.cost_vp, icon=m.icon,
                      tier_color=valapi.tier_color(s, o.skin_uuid))
            for o in offers
        ]
    except Exception as e:
        raise StoreError(str(e))

    # 선택 상점 — 각각 독립 best-effort (하나 실패해도 핵심·나머지 유지).
    def _night():
        parsed = store.parse_night_market(raw)
        if not parsed:
            return [], 0
        nm_offers, rem = parsed
        items = [NightSkin(name=(m := valapi.resolve(s, x.skin_uuid, lang="ko-KR")).name,
                           disc=x.disc, base=x.base, pct=x.pct, icon=m.icon,
                           tier_color=valapi.tier_color(s, x.skin_uuid))
                 for x in nm_offers]
        return items, rem

    def _bundle_item(x):
        # 아이템 하나의 메타 해석 실패가 번들 섹션 전체를 드랍시키지 않도록 개별 폴백.
        try:
            name, icon = valapi.resolve_item(s, x.type_id, x.item_id)
        except Exception:
            name, icon = x.item_id[:8], ""
        return BundleItemView(name=name, base=x.base, disc=x.disc, pct=x.pct,
                              amount=x.amount, icon=icon)

    def _bundles():
        out = []
        for b in store.parse_bundles(raw):
            try:
                bname, bicon = valapi.resolve_bundle(s, b.data_asset_id)
            except Exception:
                bname, bicon = "번들", ""
            items = [_bundle_item(x) for x in b.items[:_MAX_BUNDLE_ITEMS]]
            out.append(BundleInfo(name=bname, disc=b.disc, base=b.base, pct=b.pct,
                                  icon=bicon, items=items,
                                  more=max(0, len(b.items) - _MAX_BUNDLE_ITEMS),
                                  reset_unix=_reset_ts(b.remaining)))
        return out

    def _accessory():
        acc_items, rem = store.parse_accessory(raw)
        items = [Accessory(name=(nm := valapi.resolve_item(s, x.type_id, x.item_id))[0],
                           kc=x.kc, icon=nm[1])
                 for x in acc_items]
        return items, rem

    # 지갑·프로필은 파싱(raw)과 무관한 독립 호출 → 병렬로 던져두고 파싱 뒤 회수.
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        f_wallet = ex.submit(_call, store.fetch_wallet, t, puuid, shard, ver)
        f_profile = ex.submit(_call, _card_icon, t, puuid, shard, ver)

        night, night_rem = _safe("야시장", _night, ([], 0))
        bundles = _safe("번들", _bundles, [])
        accessory, acc_rem = _safe("장식", _accessory, ([], 0))

        w = _safe("지갑", f_wallet.result, {"vp": 0, "kc": 0})
        vp, kc = w["vp"], w["kc"]
        card_icon = _safe("프로필", f_profile.result, "")

    return StoreResult(skins=skins, reset_unix=_reset_ts(remaining), riot_id=riot_id,
                       night_market=night, bundles=bundles, accessory=accessory,
                       vp=vp, kc=kc, card_icon=card_icon,
                       night_reset=_reset_ts(night_rem),
                       accessory_reset=_reset_ts(acc_rem),
                       cookies=reauthed.cookies)


async def fetch_store(cookies) -> StoreResult:
    return await asyncio.to_thread(_fetch_store_sync, cookies)


def _fetch_account_sync(cookies) -> AccountInfo:
    """계정 요약: Riot ID + 서버(필수) + 프로필 카드(best-effort).

    필수는 userinfo 하나뿐 — 카드에만 필요한 entitlements/버전/로드아웃 실패로
    이미 확보 가능한 Riot ID·서버까지 버리지 않는다.
    """
    s = new_session()
    try:
        reauthed = _reauth(s, cookies)
        access = reauthed.access_token
        try:
            info = riot_auth.fetch_userinfo(s, access)
            puuid = info["sub"]
        except KeyError as e:
            # 200이어도 sub 누락 = 토큰 사실상 만료 → 재로그인 유도(상점 플로우와 동일 판정).
            raise SessionExpired(f"인증 응답 필드 없음(만료 추정): {e}")
        except SessionExpired:
            raise
        except Exception as e:
            raise StoreError(str(e))
        shard = riot_auth.fetch_shard(s, access, reauthed.id_token)

        def _card():
            ent = riot_auth.fetch_entitlements(s, access)
            ver = valapi.client_version(s)
            t = TokenSet(access_token=access, entitlements_token=ent)
            return _card_icon(s, t, puuid, shard, ver)

        return AccountInfo(riot_id=_riot_id(info), shard=shard,
                           card_icon=_safe("프로필", _card, ""),
                           cookies=reauthed.cookies)
    finally:
        s.close()


async def fetch_account(cookies) -> AccountInfo:
    return await asyncio.to_thread(_fetch_account_sync, cookies)


def _fetch_maps_sync() -> list:
    cached = valapi.cached_maps()
    if cached is not None:
        return cached  # 캐시 히트면 세션 생성 없이 즉시
    s = new_session()
    try:
        return valapi.standard_maps(s)
    except Exception as e:
        # 전송계층 예외(접속 불가 등)도 빈 리스트로 — commands의 안내 문구 경로를 태운다.
        print("[valorant-bot] 맵 목록 조회 실패:", e, flush=True)
        return []
    finally:
        s.close()


async def fetch_maps() -> list:
    """스탠다드 맵 목록 (맵 추첨용). 인증 불필요한 공개 메타데이터."""
    return await asyncio.to_thread(_fetch_maps_sync)


def _start_login_sync():
    s = new_session()
    info = riot_auth.create_qr_login(s)
    info["qr_png"] = render_qr_png(info["qr_url"])
    return s, info


async def start_login():
    return await asyncio.to_thread(_start_login_sync)


async def poll_login(session_obj, sdk_sid: str):
    return await asyncio.to_thread(riot_auth.poll_once, session_obj, sdk_sid)


def _riot_logout_sync(cookies) -> None:
    """Riot 서버측 세션 종료(best-effort). persist 세션은 자연 만료가 없어
    로컬 행 삭제만으로는 자격증명이 서버에 살아남는다. 실패는 무해라 삼킨다."""
    s = new_session()
    try:
        riot_auth.load_cookies(s, cookies)
        s.get("https://auth.riotgames.com/logout")
    except Exception as e:
        print("[valorant-bot] Riot 세션 종료 실패(무시):", e, flush=True)
    finally:
        s.close()


async def riot_logout(cookies) -> None:
    await asyncio.to_thread(_riot_logout_sync, cookies)


def _exchange_sync(login_token: str) -> list:
    ts = riot_auth.exchange_login_token(login_token)
    if not ts.ssid:
        raise StoreError("ssid 획득 실패")
    return ts.cookies


async def exchange(login_token: str) -> list:
    return await asyncio.to_thread(_exchange_sync, login_token)
