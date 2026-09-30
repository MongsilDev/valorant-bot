import base64
import json
import logging
import os
import re
import time
import uuid as _uuid

from src.models import TokenSet

log = logging.getLogger("valorant-bot.riot_auth")

# QR/Identity 플로우는 rso-authenticator, rso-auth UA를 기대한다
_UA_AUTHENTICATOR = "RiotGamesApi/24.9.1.4445 rso-authenticator (Windows;10;;Professional, x64) riot_client/0"
_UA_RSO_AUTH = "RiotGamesApi/24.9.1.4445 rso-auth (Windows;10;;Professional, x64) riot_client/0"
_UA_RSO_AUTH2 = "RiotGamesApi/24.10.1.4471 rso-auth (Windows;10;;Professional, x64) riot_client/0"


def _trace() -> str:
    return f"00-{_uuid.uuid4().hex}-{_uuid.uuid4().hex[:16]}-00"


def _token_from_uri(uri: str) -> str:
    m = re.search(r"access_token=([^&]+)", uri)
    if not m:
        raise ValueError(f"access_token 없음: {uri[:120]}")
    return m.group(1)


def _id_token_from_uri(uri: str) -> str:
    m = re.search(r"id_token=([^&]+)", uri)
    return m.group(1) if m else ""


_AUTH_DOMAIN = "auth.riotgames.com"


def legacy_cookies(ssid: str) -> list:
    """옛 저장 형식(ssid 문자열)을 쿠키 목록으로 승격."""
    return [{"name": "ssid", "value": ssid, "domain": _AUTH_DOMAIN}]


def load_cookies(session, cookies: list) -> None:
    for c in cookies:
        session.cookies.set(c["name"], c["value"], domain=c.get("domain") or _AUTH_DOMAIN)


def dump_cookies(session) -> list:
    """세션의 riotgames.com 인증 쿠키 전체를 저장용으로 직렬화.
    ssid 단독 재인증은 1주 안팎, 전체 쿠키는 3주까지 안정적이라 전부 보관한다."""
    return [{"name": c.name, "value": c.value, "domain": c.domain}
            for c in session.cookies.jar if "riotgames.com" in (c.domain or "")]


def _ssid_of(session) -> str:
    try:
        return session.cookies.get("ssid") or ""
    except Exception:  # 같은 이름이 여러 도메인에 있으면 httpx가 CookieConflict를 던진다
        return ""


def reauth(session, cookies) -> TokenSet:
    # Riot은 응답마다 쿠키를 회전 재발급하므로 반환 TokenSet에 갱신본을 실어 보낸다.
    load_cookies(session, cookies)
    params = {
        "client_id": "play-valorant-web-prod",
        "nonce": "1",
        "redirect_uri": "https://playvalorant.com/opt_in",
        "response_type": "token id_token",
        "scope": "account openid",
    }
    r = session.get("https://auth.riotgames.com/authorize", params=params, follow_redirects=False)
    loc = r.headers.get("location", "")
    if r.status_code >= 500 or r.status_code == 429:
        raise RuntimeError(f"reauth 서버 오류: status={r.status_code}")
    if "access_token" not in loc:
        raise ValueError(f"reauth 실패(쿠키 만료/무효?): status={r.status_code} loc={loc[:120]}")
    return TokenSet(access_token=_token_from_uri(loc), id_token=_id_token_from_uri(loc),
                    cookies=dump_cookies(session))


def fetch_entitlements(session, access_token: str) -> str:
    r = session.post("https://entitlements.auth.riotgames.com/api/token/v1",
                     headers={"Authorization": f"Bearer {access_token}"}, json={})
    return r.json()["entitlements_token"]


def fetch_userinfo(session, access_token: str) -> dict:
    # sub(puuid) + acct.game_name/tag_line(Riot ID) 한 번에.
    r = session.get("https://auth.riotgames.com/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"})
    return r.json()


def fetch_puuid(session, access_token: str) -> str:
    return fetch_userinfo(session, access_token)["sub"]


_REGION_TO_SHARD = {
    "na": "na", "latam": "na", "br": "na",
    "eu": "eu", "ap": "ap", "kr": "kr",
}
# PAS까지 실패했을 때의 최후 폴백. region 자리에 온 jp1 같은 cluster 값도 이 표로 정규화
_CLUSTER_TO_REGION = {"ap1": "ap", "jp1": "ap", "kr1": "kr", "na1": "na", "na2": "na",
                      "eu1": "eu", "eu2": "eu", "br1": "br", "latam1": "latam", "pbe1": "na"}
SHARDS = ("na", "eu", "ap", "kr")


def _decode_jwt_payload(token: str) -> dict:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def puuid_from_token(access_token: str) -> str:
    """access_token의 sub 클레임에서 puuid. 디코드 실패 시 ""(호출부가 userinfo로 폴백)."""
    try:
        return _decode_jwt_payload(access_token).get("sub") or ""
    except Exception:
        return ""


def _pas_region(session, access_token: str, id_token: str) -> str:
    """PAS(riot-geo)로 계정의 실제 라이브 지역 조회. 실패 시 ""."""
    r = session.put("https://riot-geo.pas.si.riotgames.com/pas/v1/product/valorant",
                    headers={"Authorization": f"Bearer {access_token}"},
                    json={"id_token": id_token})
    if r.status_code != 200 or r.text.count(".") != 2:
        return ""
    return str((_decode_jwt_payload(r.text).get("affinities") or {}).get("live", "")).lower()


def to_shard(value: str) -> str:
    """region 또는 cluster 값을 pd 호스트 shard로. 알 수 없는 값은 ""."""
    v = (value or "").lower()
    return _REGION_TO_SHARD.get(v) or _REGION_TO_SHARD.get(_CLUSTER_TO_REGION.get(v, ""), "")


def fetch_shard(session, access_token: str, id_token: str = "") -> str:
    """storefront shard 도출. 토큰 dat.r, PAS affinity, cluster 추론 순으로 유효한 첫 값.

    일부 계정은 access_token의 dat에 region('r')이 없고 cluster('c')만 있다.
    그런 계정은 PAS로 실제 지역을 확정해야 엉뚱한 지역의 빈 상점을 조회하지 않는다.
    """
    dat = _decode_jwt_payload(access_token).get("dat", {})
    shard = to_shard(str(dat.get("r", "")))
    if not shard and id_token:
        try:
            shard = to_shard(_pas_region(session, access_token, id_token))
        except Exception as e:
            log.warning("PAS 지역 조회 실패: %s", e)
    if not shard:
        shard = to_shard(str(dat.get("c", "")))
    return shard or "na"


# ---- QR (Riot Mobile) 로그인 ----
# 출처: Riot Client의 login-with-QR 플로우 (riot-auth-manager 리버싱).

def create_qr_login(session, country_code: str = "ko-KR") -> dict:
    """QR 로그인 세션 생성. 이후 poll은 반드시 같은 session(쿠키 공유)으로."""
    sdk_sid = str(_uuid.uuid4())
    language = country_code.replace("-", "_")
    base = {
        "Accept": "application/json",
        "baggage": f"sdksid={sdk_sid}",
        "traceparent": _trace(),
        "country-code": country_code,
    }
    # warmup: auth 컨텍스트 확립
    session.get("https://auth.riotgames.com/.well-known/openid-configuration",
                headers={**base, "User-Agent": _UA_RSO_AUTH})
    r = session.post(
        "https://authenticate.riotgames.com/api/v1/login",
        headers={**base, "User-Agent": _UA_AUTHENTICATOR, "Content-Type": "application/json"},
        json={"client_id": "riot-client", "language": language, "platform": "windows",
              "remember": True, "type": "auth", "qrcode": {}},  # remember 없으면 세션이 24시간에 끊긴다
    )
    d = r.json()
    cluster, suuid, ts = d.get("cluster"), d.get("suuid"), d.get("timestamp")
    if not (cluster and suuid and ts):
        raise RuntimeError(f"QR 세션 생성 실패({r.status_code}): {str(d)[:200]}")
    qr_url = (f"https://qrlogin.riotgames.com/riotmobile?cluster={cluster}"
              f"&suuid={suuid}&timestamp={ts}"
              f"&utm_source=riotclient&utm_medium=client&utm_campaign=qrlogin-riotmobile")
    return {"suuid": suuid, "cluster": cluster, "timestamp": ts,
            "qr_url": qr_url, "sdk_sid": sdk_sid, "country_code": country_code}


def poll_once(session, sdk_sid: str, country_code: str = "ko-KR") -> str | None:
    """단발 폴링: 승인 시 login_token, 대기중 None. 세션 만료/무효는 RuntimeError."""
    headers = {"Accept": "application/json", "User-Agent": _UA_AUTHENTICATOR,
               "Content-Type": "application/json", "country-code": country_code,
               "baggage": f"sdksid={sdk_sid}", "traceparent": _trace()}
    r = session.get("https://authenticate.riotgames.com/api/v1/login", headers=headers)
    if r.status_code == 200:
        d = r.json()
        if d.get("type") == "success":
            return d["success"]["login_token"]
        return None
    if r.status_code in (400, 401, 403, 404):
        raise RuntimeError(f"QR 세션 만료/무효: {r.status_code} {r.text[:80]}")
    return None


def poll_qr_login(session, sdk_sid: str, country_code: str = "ko-KR",
                  timeout: int = 180, interval: int = 2) -> str:
    """폰 승인까지 폴링하는 CLI용 블로킹 래퍼. login_token 반환."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        token = poll_once(session, sdk_sid, country_code)
        if token:
            return token
        time.sleep(interval)
    raise TimeoutError("QR 승인 타임아웃")


def exchange_login_token(login_token: str) -> TokenSet:
    """login_token → access_token + 인증 쿠키 전체 (fresh 세션)."""
    from src.http import new_session
    s = new_session()
    sdk_sid = str(_uuid.uuid4())
    base = {"Accept": "application/json", "Content-Type": "application/json",
            "User-Agent": _UA_RSO_AUTH2, "baggage": f"sdksid={sdk_sid}",
            "traceparent": _trace()}
    r1 = s.post("https://auth.riotgames.com/api/v1/login-token", headers=base,
                json={"authentication_type": None, "code_verifier": "",
                      "login_token": login_token, "persist_login": True})
    if r1.status_code != 204:
        raise RuntimeError(f"login-token 제출 실패: {r1.status_code} {r1.text[:120]}")
    r2 = s.post("https://auth.riotgames.com/api/v1/authorization", headers=base,
                json={"acr_values": "", "claims": "", "client_id": "riot-client",
                      "code_challenge": "", "code_challenge_method": "",
                      "nonce": str(_uuid.uuid4()), "redirect_uri": "http://localhost/redirect",
                      "response_type": "token id_token",
                      "scope": "openid link ban lol_region account"})
    if r2.status_code != 200:
        raise RuntimeError(f"authorization 실패: {r2.status_code} {r2.text[:120]}")
    uri = r2.json()["response"]["parameters"]["uri"]
    return TokenSet(access_token=_token_from_uri(uri), id_token=_id_token_from_uri(uri),
                    ssid=_ssid_of(s), cookies=dump_cookies(s))


def login_via_qr(session, country_code: str = "ko-KR", qr_url_file: str = None,
                 timeout: int = 180) -> TokenSet:
    import qrcode
    info = create_qr_login(session, country_code)
    if qr_url_file:
        with open(qr_url_file, "w") as f:
            f.write(info["qr_url"])
    qr = qrcode.QRCode()
    qr.add_data(info["qr_url"])
    qr.print_ascii()
    os.makedirs(".cache", exist_ok=True)
    qr.make_image().save(".cache/login_qr.png")
    print("Riot Mobile 앱으로 위 QR 스캔(또는 폰에서 아래 URL 열기) 후 승인:")
    print(info["qr_url"], flush=True)
    login_token = poll_qr_login(session, info["sdk_sid"], country_code, timeout=timeout)
    return exchange_login_token(login_token)
