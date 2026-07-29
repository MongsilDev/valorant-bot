import asyncio
import concurrent.futures as cf
import io
import threading
import time
from dataclasses import dataclass, field

from src.http import new_session
from src import riot_auth, store, valapi
from src.models import TokenSet


class SessionExpired(Exception):
    """인증 쿠키 만료/무효: 재로그인 필요."""


class StoreError(Exception):
    """세션 만료가 아닌 실패. 상점과 계정 조회, 토큰 교환이 함께 쓴다."""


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
    items: list = field(default_factory=list)  # BundleItemView, 표시 상한까지만
    more: int = 0        # 표시 상한을 넘어 생략된 구성 수
    reset_unix: int = 0  # 번들별 만료(unix)


@dataclass
class Accessory:
    name: str
    kc: int
    icon: str = ""


@dataclass
class StoreResult:
    skins: list
    reset_unix: int  # 초기화 시각(unix)
    riot_id: str = ""
    night_market: list = field(default_factory=list)   # NightSkin (야시장)
    bundles: list = field(default_factory=list)        # BundleInfo (동시 운영 번들 목록)
    accessory: list = field(default_factory=list)      # Accessory (장식)
    vp: int = 0                                        # 지갑 VP
    kc: int = 0                                        # 지갑 KC
    card_icon: str = ""                                # 장착 플레이어 카드 아이콘
    night_reset: int = 0                               # 야시장 만료(unix)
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
    # httpx.Client는 스레드 동시사용이 안전하지 않아 호출마다 새 세션.
    s2 = new_session()
    try:
        return fn(s2, *args)
    finally:
        try:
            s2.close()
        except Exception:
            pass


def _safe(label: str, fn, default):
    try:
        return fn()
    except Exception as e:
        print(f"[valorant-bot] {label} 조회 실패(생략):", e, flush=True)
        return default


def _reset_ts(rem: int) -> int:
    """남은초 → 만료 unix. API가 …:59:59로 주므로 분 올림해 정각으로."""
    return ((int(time.time()) + rem + 59) // 60) * 60 if rem else 0


def _reauth(s, cookies):
    """쿠키 재인증 → TokenSet(access_token, id_token, 회전된 cookies). 실패는 곧 재로그인 필요."""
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


_MAX_BUNDLE_ITEMS = 8  # views 번들 카드 표시 상한과 일치: 초과분은 렌더 안 되므로 해석 생략
_POOL_WORKERS = 10     # 지갑/프로필 + 아이템 해석 fan-out 동시 실행 상한

# 짧은 재사용 창 안의 연속 조회는 재인증 왕복을 생략한다.
# access token 수명(약 1시간)보다 훨씬 짧게 잡아 만료 전에 항상 갱신되고,
# 쿠키 회전도 최소 이 주기로는 일어난다. 캐시 경로 실패 시엔 전체 재인증으로 폴백.
_TOKEN_TTL = 600
_TOKEN_CACHE = {}  # ssid 값 → (_AuthCtx, 저장 시각)
_TOKEN_LOCK = threading.Lock()


@dataclass
class _AuthCtx:
    tokens: TokenSet
    puuid: str
    shard: str
    ver: str
    riot_id: str = ""
    cookies: list = field(default_factory=list)  # 이번 재인증으로 회전된 쿠키. 캐시 경로는 빈 리스트


class _ThreadSessions:
    """풀 워커별 httpx 세션 재사용. Client는 스레드 간 공유가 안 돼 스레드마다 하나씩 만든다."""

    def __init__(self):
        self._local = threading.local()
        self._all = []
        self._lock = threading.Lock()

    def call(self, fn, *args):
        s = getattr(self._local, "s", None)
        if s is None:
            s = self._local.s = new_session()
            with self._lock:
                self._all.append(s)
        return fn(s, *args)

    def close(self):
        for s in self._all:
            try:
                s.close()
            except Exception:
                pass


def _cookie_ssid(cookies) -> str:
    if isinstance(cookies, list):
        for c in cookies:
            if isinstance(c, dict) and c.get("name") == "ssid":
                return c.get("value") or ""
    return ""


def _cached_auth(cookies):
    key = _cookie_ssid(cookies)
    if not key:
        return None
    with _TOKEN_LOCK:
        hit = _TOKEN_CACHE.get(key)
    if not hit or time.time() - hit[1] >= _TOKEN_TTL:
        return None
    return hit[0]


def _cache_auth(ctx: _AuthCtx, request_cookies) -> None:
    # 다음 조회는 회전된 쿠키로 오므로 회전 ssid를 키로 쓴다(회전이 없었으면 요청 ssid).
    key = _cookie_ssid(ctx.cookies) or _cookie_ssid(request_cookies)
    if not key:
        return
    entry = _AuthCtx(tokens=ctx.tokens, puuid=ctx.puuid, shard=ctx.shard,
                     ver=ctx.ver, riot_id=ctx.riot_id, cookies=[])
    with _TOKEN_LOCK:
        _TOKEN_CACHE[key] = (entry, time.time())


def _drop_auth(cookies) -> None:
    with _TOKEN_LOCK:
        _TOKEN_CACHE.pop(_cookie_ssid(cookies), None)


def _fetch_store_sync(cookies) -> StoreResult:
    ctx = _cached_auth(cookies)
    if ctx is not None:
        try:
            return _fetch_store_body(ctx)
        except Exception as e:
            # 캐시 토큰의 만료/거절 여부는 전체 재인증 경로가 다시 판정한다.
            print(f"[valorant-bot] 캐시 토큰 경로 실패, 재인증으로 재시도: {e}", flush=True)
            _drop_auth(cookies)
    s = new_session()
    try:
        ctx = _authenticate(s, cookies)
    finally:
        s.close()
    _cache_auth(ctx, cookies)
    return _fetch_store_body(ctx)


def _authenticate(s, cookies) -> _AuthCtx:
    reauthed = _reauth(s, cookies)
    access = reauthed.access_token
    jwt_puuid = riot_auth.puuid_from_token(access)

    try:
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            f_info = ex.submit(_call, riot_auth.fetch_userinfo, access)
            f_ent = ex.submit(_call, riot_auth.fetch_entitlements, access)
            f_ver = ex.submit(_call, valapi.client_version)
            f_shard = ex.submit(_call, riot_auth.fetch_shard, access, reauthed.id_token)
            # userinfo/entitlements는 200이어도 필드 누락 시 = 토큰 사실상 만료 → 재로그인 유도.
            try:
                info = f_info.result()
                ent = f_ent.result()
                puuid = jwt_puuid or info["sub"]
            except KeyError as e:
                raise SessionExpired(f"인증 응답 필드 없음(만료 추정): {e}")
            # client_version과 shard 실패는 ssid 만료가 아니므로 StoreError.
            ver = f_ver.result()
            shard = f_shard.result()
    except SessionExpired:
        raise
    except Exception as e:
        raise StoreError(str(e))

    return _AuthCtx(tokens=TokenSet(access_token=access, entitlements_token=ent),
                    puuid=puuid, shard=shard, ver=ver,
                    riot_id=_riot_id(info), cookies=reauthed.cookies)


def _daily_skin(s, o) -> StoreSkin:
    m = valapi.resolve(s, o.skin_uuid, lang="ko-KR")
    return StoreSkin(name=m.name, cost_vp=o.cost_vp, icon=m.icon,
                     tier_color=valapi.tier_color(s, o.skin_uuid))


def _night_skin(s, x) -> NightSkin:
    m = valapi.resolve(s, x.skin_uuid, lang="ko-KR")
    return NightSkin(name=m.name, disc=x.disc, base=x.base, pct=x.pct, icon=m.icon,
                     tier_color=valapi.tier_color(s, x.skin_uuid))


def _bundle_item(s, x) -> BundleItemView:
    # 아이템 하나의 메타 해석 실패가 번들 섹션 전체를 드랍시키지 않도록 개별 폴백.
    try:
        name, icon = valapi.resolve_item(s, x.type_id, x.item_id)
    except Exception:
        name, icon = x.item_id[:8], ""
    return BundleItemView(name=name, base=x.base, disc=x.disc, pct=x.pct,
                          amount=x.amount, icon=icon)


def _accessory_item(s, x) -> Accessory:
    name, icon = valapi.resolve_item(s, x.type_id, x.item_id)
    return Accessory(name=name, kc=x.kc, icon=icon)


def _night_section(ex, ts, raw):
    parsed = store.parse_night_market(raw)
    if not parsed:
        return [], 0
    nm_offers, rem = parsed
    futures = [ex.submit(ts.call, _night_skin, x) for x in nm_offers]
    return [f.result() for f in futures], rem


def _bundle_section(ex, ts, raw):
    jobs = []
    for b in store.parse_bundles(raw):
        f_name = ex.submit(ts.call, valapi.resolve_bundle, b.data_asset_id)
        f_items = [ex.submit(ts.call, _bundle_item, x) for x in b.items[:_MAX_BUNDLE_ITEMS]]
        jobs.append((b, f_name, f_items))
    out = []
    for b, f_name, f_items in jobs:
        try:
            bname, bicon = f_name.result()
        except Exception:
            bname, bicon = "번들", ""
        out.append(BundleInfo(name=bname, disc=b.disc, base=b.base, pct=b.pct,
                              icon=bicon, items=[f.result() for f in f_items],
                              more=max(0, len(b.items) - _MAX_BUNDLE_ITEMS),
                              reset_unix=_reset_ts(b.remaining)))
    return out


def _accessory_section(ex, ts, raw):
    acc_items, rem = store.parse_accessory(raw)
    futures = [ex.submit(ts.call, _accessory_item, x) for x in acc_items]
    return [f.result() for f in futures], rem


def _fetch_store_body(ctx: _AuthCtx) -> StoreResult:
    t, puuid, shard, ver = ctx.tokens, ctx.puuid, ctx.shard, ctx.ver
    ts = _ThreadSessions()
    try:
        with cf.ThreadPoolExecutor(max_workers=_POOL_WORKERS) as ex:
            # 지갑, 프로필은 storefront와 독립이라 겹쳐 실행한다.
            f_wallet = ex.submit(ts.call, store.fetch_wallet, t, puuid, shard, ver)
            f_profile = ex.submit(ts.call, _card_icon, t, puuid, shard, ver)

            # 핵심: 오늘의 상점(daily). 여기 실패는 표시할 게 없으므로 전체 실패.
            try:
                raw = ts.call(store.fetch_storefront, t, puuid, shard, ver)
                offers, remaining = store.parse_storefront(raw)
                futures = [ex.submit(ts.call, _daily_skin, o) for o in offers]
                skins = [f.result() for f in futures]
            except Exception as e:
                raise StoreError(str(e))

            # 선택 상점은 각각 독립 best-effort. 항목 해석은 위 풀에서 병렬로 돈다.
            night, night_rem = _safe("야시장", lambda: _night_section(ex, ts, raw), ([], 0))
            bundles = _safe("번들", lambda: _bundle_section(ex, ts, raw), [])
            accessory, acc_rem = _safe("장식", lambda: _accessory_section(ex, ts, raw), ([], 0))

            w = _safe("지갑", f_wallet.result, {"vp": 0, "kc": 0})
            vp, kc = w["vp"], w["kc"]
            card_icon = _safe("프로필", f_profile.result, "")
    finally:
        ts.close()

    return StoreResult(skins=skins, reset_unix=_reset_ts(remaining), riot_id=ctx.riot_id,
                       night_market=night, bundles=bundles, accessory=accessory,
                       vp=vp, kc=kc, card_icon=card_icon,
                       night_reset=_reset_ts(night_rem),
                       accessory_reset=_reset_ts(acc_rem),
                       cookies=ctx.cookies)


async def fetch_store(cookies) -> StoreResult:
    return await asyncio.to_thread(_fetch_store_sync, cookies)


def _fetch_account_sync(cookies) -> AccountInfo:
    """계정 요약: Riot ID + 서버(필수) + 프로필 카드(best-effort).

    필수는 userinfo 하나뿐: 카드에만 필요한 entitlements/버전/로드아웃 실패로
    이미 확보 가능한 Riot ID, 서버까지 버리지 않는다.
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
        return cached
    s = new_session()
    try:
        return valapi.standard_maps(s)
    except Exception as e:
        # 전송계층 예외(접속 불가 등)도 빈 리스트로: commands의 안내 문구 경로를 태운다.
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
    if not any(c["name"] == "ssid" for c in ts.cookies):
        raise StoreError("ssid 획득 실패")
    return ts.cookies


async def exchange(login_token: str) -> list:
    return await asyncio.to_thread(_exchange_sync, login_token)
