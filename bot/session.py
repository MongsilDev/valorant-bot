import asyncio
import concurrent.futures as cf
import dataclasses
import io
import logging
import threading
import time
from dataclasses import dataclass, field

import httpx

from src.http import new_session
from src import profile, riot_auth, store, valapi
from src.models import TokenSet
from src.profile import ProfileResult

log = logging.getLogger("valorant-bot.session")


class SessionExpired(Exception):
    """인증 쿠키 만료/무효: 재로그인 필요."""


class StoreError(Exception):
    """세션 만료가 아닌 실패. 상점, 계정, 프로필 조회와 토큰 교환이 함께 쓴다.

    user_message: 사용자에게 그대로 보여줄 안내문. 비어 있으면 기술 오류.
    """

    def __init__(self, msg: str = "", *, user_message: str = "", cookies: list | None = None):
        super().__init__(msg or user_message)
        self.user_message = user_message
        self.cookies = cookies or []  # 재인증은 성공했을 때의 회전 쿠키(재저장용)


@dataclass
class StoreSkin:
    name: str
    cost_vp: int | None  # None=응답에 가격 없음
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
    puuid: str = ""                                    # identity 백필용
    shard: str = ""
    night_market: list = field(default_factory=list)   # NightSkin (야시장)
    bundles: list = field(default_factory=list)        # BundleInfo (동시 운영 번들 목록)
    accessory: list = field(default_factory=list)      # Accessory (장식)
    vp: int | None = None                              # 지갑 VP. None=조회 실패
    kc: int | None = None                              # 지갑 KC. None=조회 실패
    card_icon: str = ""                                # 장착 플레이어 카드 아이콘
    night_reset: int = 0                               # 야시장 만료(unix)
    accessory_reset: int = 0                           # 장식 만료(unix)
    failed: list = field(default_factory=list)         # 불러오지 못한 구역 이름
    cookies: list = field(default_factory=list, repr=False)  # 재인증으로 회전된 최신 인증 쿠키(재저장용)


@dataclass
class AccountInfo:
    riot_id: str = ""    # 게임네임#태그
    puuid: str = ""      # identity 백필용
    shard: str = ""      # 서버(kr/ap/na/eu)
    card_icon: str = ""  # 장착 플레이어 카드 아이콘
    cookies: list = field(default_factory=list, repr=False)  # 재인증으로 회전된 최신 인증 쿠키(재저장용)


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


def _safe(label: str, fn, default, failed: list | None = None):
    try:
        return fn()
    except Exception as e:
        log.warning("%s 조회 실패(생략): %s", label, e)
        if failed is not None:
            failed.append(label)
        return default


def _reset_ts(asked_at: float, rem: int) -> int:
    """남은초를 만료 unix로 변환. API가 HH:59:59 기준으로 반환하므로 분 올림해 정각으로.

    asked_at: 상점 요청 직전 시각. 응답 뒤 시각은 지연만큼 밀려 1분 늦게 올림
    """
    return ((int(asked_at) + rem + 59) // 60) * 60 if rem else 0


def _reauth(s, cookies):
    """쿠키 재인증 결과 TokenSet(access_token, id_token, 회전된 cookies). ValueError는 재로그인 필요(SessionExpired), 그 밖의 실패는 StoreError."""
    if not cookies:  # 조회 직전 로그아웃 또는 쿠키 복호화 실패
        raise SessionExpired("저장된 쿠키 없음")
    try:
        return riot_auth.reauth(s, cookies)
    except ValueError as e:
        raise SessionExpired(str(e)) from e
    except Exception as e:
        raise StoreError(f"재인증 실패: {e}") from e


def _riot_id(info: dict) -> str:
    acct = info.get("acct") or {}
    gn, tl = acct.get("game_name") or "", acct.get("tag_line") or ""
    return f"{gn}#{tl}" if gn and tl else ""


def _loadout_identity(s, t: TokenSet, puuid: str, shard: str, ver: str) -> dict:
    """로드아웃 {"card","title"}. 404면 다른 shard로 교차 확인하고 불일치를 로그로 남김."""
    try:
        return store.fetch_loadout_identity(s, t, puuid, shard, ver)
    except httpx.HTTPStatusError as e:
        if e.response.status_code != 404:
            raise
        first = e
    for sh in _SHARDS:
        if sh == shard:
            continue
        try:
            ident = store.fetch_loadout_identity(s, t, puuid, sh, ver)
        except Exception:
            continue
        log.warning("로드아웃이 %s가 아닌 %s shard에서 조회됨: puuid=%s", shard, sh, puuid)
        return ident
    raise first


def _card_icon(s, t: TokenSet, puuid: str, shard: str, ver: str) -> str:
    """장착 플레이어 카드(프로필 사진) 아이콘. resolve_item의 meta 파일캐시 재사용."""
    cid = _loadout_identity(s, t, puuid, shard, ver)["card"]
    if not cid:
        return ""
    return valapi.resolve_item(s, valapi.CARD_TYPE_ID, cid)[1]


_MAX_BUNDLE_ITEMS = 8  # views 번들 카드 표시 상한과 일치: 초과분은 렌더 안 되므로 해석 생략
_MAX_ACCESSORIES = 9   # 헤더 1 + 장식 9 = embed 10 한도
_POOL_WORKERS = 10     # 지갑/프로필 + 아이템 해석 fan-out 동시 실행 상한

# 짧은 재사용 창 안의 연속 조회는 재인증 왕복을 생략한다.
# access token 수명(약 1시간)보다 훨씬 짧게 잡아 만료 전에 항상 갱신되고,
# 쿠키 회전도 최소 이 주기로는 일어난다. 캐시 경로 실패 시엔 전체 재인증으로 폴백.
_TOKEN_TTL = 600
_SHARDS = ("kr", "ap", "na", "eu")
_TOKEN_CACHE = {}  # ssid 값: (_AuthCtx, 저장 시각)
_TOKEN_LOCK = threading.Lock()
_CACHE_MAX = 256


def _put_bounded(cache: dict, key, value, ttl: float) -> None:
    """만료 항목을 삭제하고 상한을 넘으면 오래된 것부터 삭제한 뒤 저장. 락은 호출부가 보유."""
    now = time.time()
    for k in [k for k, (_, t) in cache.items() if now - t >= ttl]:
        del cache[k]
    while len(cache) >= _CACHE_MAX:
        del cache[min(cache, key=lambda k: cache[k][1])]
    cache[key] = (value, now)


@dataclass
class _AuthCtx:
    tokens: TokenSet
    puuid: str
    shard: str
    ver: str
    riot_id: str = ""
    cookies: list = field(default_factory=list, repr=False)  # 이번 재인증으로 회전된 쿠키. 캐시 경로는 빈 리스트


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
    # 다음 조회는 회전된 쿠키를 사용하므로 회전 ssid를 키로 쓴다(회전이 없었으면 요청 ssid).
    key = _cookie_ssid(ctx.cookies) or _cookie_ssid(request_cookies)
    if not key:
        return
    entry = _AuthCtx(tokens=ctx.tokens, puuid=ctx.puuid, shard=ctx.shard,
                     ver=ctx.ver, riot_id=ctx.riot_id, cookies=[])
    with _TOKEN_LOCK:
        _put_bounded(_TOKEN_CACHE, key, entry, _TOKEN_TTL)


def _drop_auth(cookies) -> None:
    with _TOKEN_LOCK:
        _TOKEN_CACHE.pop(_cookie_ssid(cookies), None)


def _with_auth(cookies, body):
    """캐시 토큰으로 body(ctx)를 실행하고, 실패하면 전체 재인증 뒤 한 번 더 실행."""
    ctx = _cached_auth(cookies)
    if ctx is not None:
        try:
            return body(ctx)
        except Exception as e:
            if getattr(e, "user_message", ""):
                raise  # 조회는 끝났고 대상이 없다는 안내라 재인증해도 결과가 같다
            # 캐시 토큰의 만료/거절 여부는 전체 재인증 경로가 다시 판정한다.
            log.warning("캐시 토큰 경로 실패, 재인증으로 재시도: %s", e)
            _drop_auth(cookies)
    s = new_session()
    try:
        ctx = _authenticate(s, cookies)
    finally:
        s.close()
    _cache_auth(ctx, cookies)
    # 회전된 쿠키는 조회 실패 때도 저장 필요(다음 재인증에 사용)
    try:
        return body(ctx)
    except StoreError as e:
        e.cookies = ctx.cookies
        raise
    except Exception as e:
        raise StoreError(str(e), cookies=ctx.cookies) from e


def _fetch_store_sync(cookies) -> StoreResult:
    return _with_auth(cookies, _fetch_store_body)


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
            # userinfo/entitlements는 200이어도 필드 누락 시 = 토큰 사실상 만료, 재로그인 유도.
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
        raise StoreError(str(e), cookies=reauthed.cookies) from e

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
    # 아이템 하나의 메타 해석 실패로 번들 섹션 전체가 누락되지 않도록 개별 폴백.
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


def _bundle_section(ex, ts, raw, asked_at):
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
                              reset_unix=_reset_ts(asked_at, b.remaining)))
    return out


def _accessory_section(ex, ts, raw):
    acc_items, rem = store.parse_accessory(raw)
    futures = [ex.submit(ts.call, _accessory_item, x) for x in acc_items[:_MAX_ACCESSORIES]]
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
            asked_at = time.time()
            try:
                raw = ts.call(store.fetch_storefront, t, puuid, shard, ver)
                offers, remaining = store.parse_storefront(raw)
                futures = [ex.submit(ts.call, _daily_skin, o) for o in offers]
                skins = [f.result() for f in futures]
            except Exception as e:
                raise StoreError(str(e)) from e

            # 선택 상점은 각각 독립 best-effort. 항목 해석은 위 풀에서 병렬 실행.
            failed = []
            w = _safe("잔액", f_wallet.result, {"vp": None, "kc": None}, failed)
            night, night_rem = _safe("야시장", lambda: _night_section(ex, ts, raw),
                                     ([], 0), failed)
            bundles = _safe("번들", lambda: _bundle_section(ex, ts, raw, asked_at), [], failed)
            accessory, acc_rem = _safe("장식", lambda: _accessory_section(ex, ts, raw),
                                       ([], 0), failed)
            card_icon = _safe("프로필", f_profile.result, "")
    finally:
        ts.close()

    return StoreResult(skins=skins, reset_unix=_reset_ts(asked_at, remaining), riot_id=ctx.riot_id,
                       puuid=puuid, shard=shard,
                       night_market=night, bundles=bundles, accessory=accessory,
                       vp=w["vp"], kc=w["kc"], card_icon=card_icon,
                       night_reset=_reset_ts(asked_at, night_rem),
                       accessory_reset=_reset_ts(asked_at, acc_rem),
                       failed=failed, cookies=ctx.cookies)


async def fetch_store(cookies) -> StoreResult:
    return await asyncio.to_thread(_fetch_store_sync, cookies)


def _fetch_account_sync(cookies) -> AccountInfo:
    """계정 요약: Riot ID(필수) + 서버, 프로필 카드(best-effort).

    필수는 userinfo 하나뿐. 서버와 카드 조회 실패 때도 Riot ID 표시
    """
    s = new_session()
    try:
        reauthed = _reauth(s, cookies)
        access = reauthed.access_token
        try:
            info = riot_auth.fetch_userinfo(s, access)
            puuid = info["sub"]
        except KeyError as e:
            # 200이어도 sub 누락 = 토큰 사실상 만료, 재로그인 유도(상점 플로우와 동일 판정).
            raise SessionExpired(f"인증 응답 필드 없음(만료 추정): {e}")
        except Exception as e:
            raise StoreError(str(e), cookies=reauthed.cookies) from e
        shard = _safe("서버", lambda: riot_auth.fetch_shard(s, access, reauthed.id_token), "")

        def _card():
            ent = riot_auth.fetch_entitlements(s, access)
            ver = valapi.client_version(s)
            t = TokenSet(access_token=access, entitlements_token=ent)
            return _card_icon(s, t, puuid, shard, ver)

        return AccountInfo(riot_id=_riot_id(info), puuid=puuid, shard=shard,
                           card_icon=_safe("프로필", _card, ""),
                           cookies=reauthed.cookies)
    finally:
        s.close()


async def fetch_account(cookies) -> AccountInfo:
    return await asyncio.to_thread(_fetch_account_sync, cookies)


# ---- 프로필 (/랭크) ----
# 타인 조회도 명령자 토큰으로 수행한다(태그조회). 대상 쿠키는 절대 쓰지 않는다.

_PROFILE_TTL = 1800          # 연타 방지: 같은 대상 재조회는 30분 캐시
_PROFILE_CACHE = {}          # puuid → (ProfileResult, t)
_PROFILE_LOCK = threading.Lock()
_DETAIL_WORKERS = 4          # match-details는 응답이 커서 fan-out 상한을 따로 좁힌다
_RESULT_DOTS = 10            # 승패 도트 표시 판수


def _cache_profile(r: ProfileResult) -> None:
    with _PROFILE_LOCK:
        _put_bounded(_PROFILE_CACHE, r.puuid, dataclasses.replace(r, cookies=[]), _PROFILE_TTL)


def _cached_profile(puuid: str):
    with _PROFILE_LOCK:
        hit = _PROFILE_CACHE.get(puuid)
    if hit and time.time() - hit[1] < _PROFILE_TTL:
        return hit[0]
    return None


def _resolve_target(ctx, puuid, shard, riot_name):
    """(대상 puuid, 대상 shard, 본인 여부). riot_name은 aliases로 puuid 해석."""
    if riot_name:
        name, _, tag = riot_name.rpartition("#")
        target = _call(profile.resolve_alias, ctx.tokens.access_token,
                       name.strip(), tag.strip())
        if not target:
            raise StoreError(user_message="계정을 찾지 못했습니다.\n`이름#태그` 형식을 확인해주세요.")
        return target, "", target == ctx.puuid
    if puuid:
        return puuid, shard, puuid == ctx.puuid
    return ctx.puuid, ctx.shard, True


def _probe_mmr(ts, ctx, target, shard_hint):
    """shard 후보를 순서대로 시도해 MMR 확보. (mmr, 확정 shard).

    함정: 오답 shard도 MMR은 200 + 빈 응답을 반환한다(2026-07 상점 shard 버그와 동일).
    경쟁 기록이 비면 match-history(오답 shard에서 404)로 교차 확인해야 한다.
    """
    seen, fallback, last_err = [], None, None
    for sh in (shard_hint, ctx.shard, *_SHARDS):
        # 저장된 hint가 jp1처럼 pd 호스트가 없는 값일 수 있음
        if sh not in _SHARDS or sh in seen:
            continue
        seen.append(sh)
        try:
            mmr = ts.call(profile.fetch_mmr, ctx.tokens, target, sh, ctx.ver)
        except LookupError:
            continue
        except Exception as e:
            log.warning("MMR 조회 실패(shard %s, 다음 shard 시도): %s", sh, e)
            last_err = e
            continue
        if profile.has_competitive(mmr):
            return mmr, sh
        try:
            ts.call(profile.fetch_match_ids, ctx.tokens, target, sh, ctx.ver)
            return mmr, sh  # 매치 기록이 조회되는 shard = 소속 확정(경쟁전만 안 한 계정)
        except LookupError:
            fallback = fallback or (mmr, sh)
        except Exception as e:
            log.warning("매치 기록 조회 실패(shard %s, 다음 shard 시도): %s", sh, e)
            last_err = e
    if last_err is not None:
        # 실패한 shard가 소속일 수 있어 랭크 없음으로 단정 금지
        raise StoreError(str(last_err)) from last_err
    if fallback:
        return fallback  # 모든 shard가 비었으면 첫 200 응답으로 랭크 없음 표시
    raise StoreError(user_message="전적을 찾지 못했습니다.\n발로란트를 플레이한 계정인지 확인해주세요.")


def _collect_matches(ts, ctx, target, shard, failed: list) -> list:
    """최근 경쟁전 20경기의 매치 요약, 최신순. 직전 조회분은 캐시하고 신규 경기만 조회"""
    ids = ts.call(profile.fetch_match_ids, ctx.tokens, target, shard, ctx.ver,
                  "competitive")
    cache = profile.load_match_cache(target)
    new = [m for m in ids if m not in cache]
    if new:
        with cf.ThreadPoolExecutor(max_workers=_DETAIL_WORKERS) as dex:
            futs = {m: dex.submit(ts.call, profile.fetch_match_player,
                                  ctx.tokens, m, target, shard, ctx.ver)
                    for m in new}
        for m, f in futs.items():
            try:
                got = f.result()
            except Exception as e:
                log.warning("매치 조회 실패(생략) %s: %s", m, e)
                failed.append("매치")
                continue
            if got:
                cache[m] = got
        cache = {m: cache[m] for m in ids if m in cache}
        profile.save_match_cache(target, cache)
    return [cache[m] for m in ids if m in cache]


def _fetch_profile_sync(cookies, puuid="", shard="", riot_name="") -> ProfileResult:
    return _with_auth(cookies, lambda ctx: _fetch_profile_body(ctx, puuid, shard, riot_name))


def _fetch_profile_body(ctx: _AuthCtx, puuid, shard, riot_name) -> ProfileResult:
    target, target_shard, is_self = _resolve_target(ctx, puuid, shard, riot_name)
    hit = _cached_profile(target)
    if hit is not None:
        # 캐시 히트여도 인증은 이미 거쳤으므로 회전 쿠키는 결과에 포함한다.
        return dataclasses.replace(hit, cookies=ctx.cookies)

    ts = _ThreadSessions()
    try:
        with cf.ThreadPoolExecutor(max_workers=_POOL_WORKERS) as ex:
            f_meta = ex.submit(ts.call, valapi.seasons)
            f_comp = ex.submit(ts.call, valapi.competitive_seasons)
            f_sets = ex.submit(ts.call, valapi.tier_sets)

            mmr, target_shard = _probe_mmr(ts, ctx, target,
                                           ctx.shard if is_self else target_shard)

            # shard 확정 후에만 의미 있는 조회들
            if is_self:
                f_level = ex.submit(ts.call, profile.fetch_level,
                                    ctx.tokens, target, target_shard, ctx.ver)
                f_loadout = ex.submit(ts.call, _loadout_identity,
                                      ctx.tokens, target, target_shard, ctx.ver)

            # 시즌이나 티어셋 누락 시 랭크 없음으로 오표시되어 필수 처리
            seasons_l, sets_l = f_meta.result(), f_sets.result()
            failed = []  # 빈 목록일 때만 결과 캐시
            comp_l = _safe("경쟁 시즌 메타", f_comp.result, [], failed)

            act = profile.current_act(seasons_l, time.time())
            info = profile.seasonal_of(mmr, act) or {}
            # 시즌별 티어셋 누락 시 옛 시즌 티어가 다른 등급으로 환산되어 피크 생략
            peak_t, peak_sid = profile.peak_of(mmr, comp_l, sets_l) if comp_l else (0, "")
            cur_tiers = {t["tier"]: t for t in sets_l[-1].get("tiers") or []}
            tier = info.get("CompetitiveTier") or 0
            tv = cur_tiers.get(tier) or cur_tiers.get(0) or {}
            pv = cur_tiers.get(peak_t) or {}

            entries = _safe("매치", lambda: _collect_matches(ts, ctx, target,
                                                            target_shard, failed), [], failed)
            stats = profile.aggregate_stats(entries)

            # 카드, 타이틀, 레벨: 본인은 전용 API(실시간), 타인은 최근 매치에서
            card_id, title_id, level = "", "", 0
            if is_self:
                level = _safe("레벨", f_level.result, 0)
                lo = _safe("로드아웃", f_loadout.result, {"card": "", "title": ""})
                card_id, title_id = lo["card"], lo["title"]
            else:
                li = profile.latest_identity(entries)
                if li is None:
                    # 최근 경쟁전이 없는 계정은 큐 무관 최근 1판에서 확보(best-effort).
                    def _fallback_identity():
                        ids = ts.call(profile.fetch_match_ids, ctx.tokens, target,
                                      target_shard, ctx.ver)
                        if not ids:
                            return None
                        return ts.call(profile.fetch_match_player, ctx.tokens,
                                       ids[0], target, target_shard, ctx.ver)
                    li = _safe("최근 매치", _fallback_identity, None)
                if li:
                    card_id = li.get("card") or ""
                    title_id = li.get("title") or ""
                    level = li.get("lvl") or 0

            f_card = ex.submit(ts.call, valapi.card_arts, card_id)
            f_title = ex.submit(ts.call, valapi.title_text, title_id)

            riot_id = ctx.riot_id if is_self else ""
            if not riot_id:
                names = _safe("이름", lambda: ts.call(
                    profile.fetch_names, ctx.tokens, [target], target_shard,
                    ctx.ver), {})
                riot_id = names.get(target) or riot_name or target[:8]

            arts = _safe("카드 아트", f_card.result, {"icon": "", "wide": ""})
            title = _safe("타이틀", f_title.result, "")
    finally:
        ts.close()

    result = ProfileResult(
        riot_id=riot_id, puuid=target, shard=target_shard,
        tier=tier, tier_name=tv.get("tierName") or "랭크 없음",
        tier_icon=tv.get("largeIcon") or "",
        tier_color=valapi._hex_color(tv.get("color") or ""),
        rr=info.get("RankedRating") or 0,
        leaderboard=info.get("LeaderboardRank") or 0,
        peak_name=pv.get("tierName") or "",
        peak_season=profile.season_label(seasons_l, peak_sid),
        games=info.get("NumberOfGames") or 0, wins=info.get("NumberOfWins") or 0,
        level=level, title=title,
        card_icon=arts["icon"], card_wide=arts["wide"],
        act_label=profile.season_label(seasons_l, act),
        stats=stats,
        results=[e["res"] for e in entries if e.get("res")][:_RESULT_DOTS],
        cookies=ctx.cookies)
    if not failed:
        _cache_profile(result)
    return result


async def fetch_profile(cookies, *, puuid: str = "", shard: str = "",
                        riot_name: str = "") -> ProfileResult:
    """프로필 조회. 인자 없음=본인, puuid와 shard=멘션 대상, riot_name=닉#태그."""
    return await asyncio.to_thread(_fetch_profile_sync, cookies, puuid, shard, riot_name)


def _fetch_maps_sync() -> list:
    s = new_session()
    try:
        return valapi.standard_maps(s)
    except Exception as e:
        # 조회 실패도 빈 리스트로 반환해 commands의 안내 문구 경로 사용
        log.warning("맵 목록 조회 실패: %s", e)
        return []
    finally:
        s.close()


async def fetch_maps() -> list:
    """스탠다드 맵 목록 (맵 추첨용). 인증 불필요한 공개 메타데이터."""
    return await asyncio.to_thread(_fetch_maps_sync)


def _start_login_sync():
    s = new_session()
    try:
        info = riot_auth.create_qr_login(s)
        info["qr_png"] = render_qr_png(info["qr_url"])
    except Exception:
        s.close()
        raise
    return s, info


async def start_login():
    return await asyncio.to_thread(_start_login_sync)


async def poll_login(session_obj, sdk_sid: str):
    return await asyncio.to_thread(riot_auth.poll_once, session_obj, sdk_sid)


def _riot_logout_sync(cookies) -> None:
    """Riot 서버측 세션 종료(best-effort). persist 세션은 자연 만료가 없어
    로컬 행 삭제만으로는 자격증명이 서버에 유효하게 남는다. 실패는 무해라 무시한다."""
    _drop_auth(cookies)
    s = new_session()
    try:
        riot_auth.load_cookies(s, cookies)
        r = s.get("https://auth.riotgames.com/logout")
        if r.status_code >= 400:
            log.warning("Riot 세션 종료 실패(무시): status=%s", r.status_code)
    except Exception as e:
        log.warning("Riot 세션 종료 실패(무시): %s", e)
    finally:
        s.close()


async def riot_logout(cookies) -> None:
    await asyncio.to_thread(_riot_logout_sync, cookies)


def _exchange_sync(login_token: str):
    ts = riot_auth.exchange_login_token(login_token)
    if not any(c["name"] == "ssid" for c in ts.cookies):
        raise StoreError("ssid 획득 실패")
    # identity는 백필 경로가 따로 있어 best-effort: 실패해도 로그인은 성공시킨다.
    ident = {}
    try:
        s = new_session()
        try:
            info = riot_auth.fetch_userinfo(s, ts.access_token)
            ident = {"puuid": info.get("sub") or riot_auth.puuid_from_token(ts.access_token),
                     "riot_id": _riot_id(info),
                     "shard": riot_auth.fetch_shard(s, ts.access_token, ts.id_token)}
        finally:
            s.close()
    except Exception as e:
        log.warning("로그인 identity 조회 실패(백필로 대체): %s", e)
        ident = {}
    if not ident.get("puuid"):
        ident = {}
    return ts.cookies, ident


async def exchange(login_token: str):
    """login_token으로 (인증 쿠키, identity dict) 획득. identity는 실패 시 빈 dict."""
    return await asyncio.to_thread(_exchange_sync, login_token)
