import base64
import json

import pytest
from src.riot_auth import poll_once, fetch_shard


class _Resp:
    def __init__(self, status, data):
        self.status_code = status
        self._d = data
        self.text = str(data)

    def json(self):
        return self._d


class _Sess:
    def __init__(self, resp):
        self._r = resp

    def get(self, *a, **k):
        return self._r


def test_poll_once_pending():
    assert poll_once(_Sess(_Resp(200, {"type": "auth"})), "sid") is None


def test_poll_once_success():
    tok = {"type": "success", "success": {"login_token": "TOK"}}
    assert poll_once(_Sess(_Resp(200, tok)), "sid") == "TOK"


def test_poll_once_expired_raises():
    with pytest.raises(RuntimeError):
        poll_once(_Sess(_Resp(403, {})), "sid")


def _jwt(payload: dict) -> str:
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"header.{body}.sig"


class _ShardSess:
    """PAS PUT 응답만 흉내내는 세션."""
    def __init__(self, pas_region=None):
        self._pas = pas_region

    def put(self, url, headers=None, json=None):
        if self._pas is None:
            return _Resp(500, "")
        tok = _jwt({"affinities": {"live": self._pas}})
        return _Resp(200, tok)


def test_fetch_shard_from_token_region():
    # dat.r 있으면 그대로 매핑 (PAS 불필요).
    access = _jwt({"dat": {"r": "kr"}})
    assert fetch_shard(_ShardSess(), access, "idtok") == "kr"


def test_fetch_shard_falls_back_to_pas_when_region_missing():
    # dat.r 없음(cluster만): PAS affinity.live 사용. (Kadabra 계정 재현: c=ap1, PAS live=ap)
    access = _jwt({"dat": {"c": "ap1"}})
    assert fetch_shard(_ShardSess(pas_region="ap"), access, "idtok") == "ap"


def test_fetch_shard_cluster_fallback_when_pas_fails():
    # dat.r 없고 PAS 실패(500): cluster 접미사로 추론 (ap1에서 ap). na 무조건 폴백 회귀 방지.
    access = _jwt({"dat": {"c": "ap1"}})
    assert fetch_shard(_ShardSess(pas_region=None), access, "idtok") == "ap"


def test_fetch_shard_maps_jp1_to_ap():
    # pd.jp1 호스트 없음. region 값으로 받은 cluster도 유효 shard로 정규화
    assert fetch_shard(_ShardSess(), _jwt({"dat": {"r": "jp1"}}), "idtok") == "ap"
    access = _jwt({"dat": {"c": "jp1"}})
    assert fetch_shard(_ShardSess(pas_region="jp1"), access, "idtok") == "ap"


def test_fetch_shard_unknown_region_falls_through():
    # 알 수 없는 region은 무시하고 PAS, cluster 순으로 폴백
    access = _jwt({"dat": {"r": "zz9", "c": "kr1"}})
    assert fetch_shard(_ShardSess(pas_region="zz"), access, "idtok") == "kr"


def test_cookie_roundtrip():
    import httpx
    from src.riot_auth import load_cookies, dump_cookies

    s = httpx.Client()
    load_cookies(s, [{"name": "ssid", "value": "SSID", "domain": "auth.riotgames.com"}])
    s.cookies.set("tdid", "TD", domain="auth.riotgames.com")
    s.cookies.set("other", "X", domain="example.com")  # riot 외 도메인은 저장 제외
    out = dump_cookies(s)
    assert {c["name"] for c in out} == {"ssid", "tdid"}
    assert [c["value"] for c in out if c["name"] == "ssid"] == ["SSID"]

    s2 = httpx.Client()
    load_cookies(s2, out)  # dict 목록 재복원
    assert s2.cookies.get("ssid", domain="auth.riotgames.com") == "SSID"


def test_reauth_returns_rotated_cookies():
    import httpx
    from src.riot_auth import reauth

    class _S:
        def __init__(self):
            self.cookies = httpx.Cookies()

        def get(self, url, params=None, follow_redirects=True):
            # Riot이 응답에서 ssid를 회전 재발급하는 상황 재현
            self.cookies.set("ssid", "NEW", domain="auth.riotgames.com")

            class R:
                status_code = 303
                headers = {"location":
                           "https://playvalorant.com/opt_in#access_token=AT&id_token=IDT"}
            return R()

    t = reauth(_S(), [{"name": "ssid", "value": "OLD", "domain": "auth.riotgames.com"}])
    assert t.access_token == "AT" and t.id_token == "IDT"
    # 옛 값이 아니라 회전된 값이 포함된다
    assert [c["value"] for c in t.cookies if c["name"] == "ssid"] == ["NEW"]


@pytest.mark.parametrize("status", [403, 429, 503])
def test_unavailable_is_not_reported_as_expired(status):
    # ValueError와 KeyError는 재로그인 안내로 이어져 차단과 장애는 RuntimeError 필요
    import httpx
    from src import riot_auth
    s = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status, json={})))
    with pytest.raises(RuntimeError):
        riot_auth.reauth(s, [])
    with pytest.raises(RuntimeError):
        riot_auth.fetch_entitlements(s, "AT")
    with pytest.raises(RuntimeError):
        riot_auth.fetch_userinfo(s, "AT")


def test_reauth_error_hides_query():
    import httpx
    from src import riot_auth
    s = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(
        303, headers={"location": "https://authenticate.riotgames.com/?login_hint=SECRET"})))
    with pytest.raises(ValueError) as ei:
        riot_auth.reauth(s, [])
    assert "SECRET" not in str(ei.value) and "authenticate.riotgames.com" in str(ei.value)
