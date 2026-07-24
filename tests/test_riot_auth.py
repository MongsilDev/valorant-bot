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
    # dat.r 없음(cluster만) → PAS affinity.live 사용. (Kadabra 계정 재현: c=ap1, PAS live=ap)
    access = _jwt({"dat": {"c": "ap1"}})
    assert fetch_shard(_ShardSess(pas_region="ap"), access, "idtok") == "ap"


def test_fetch_shard_cluster_fallback_when_pas_fails():
    # dat.r 없고 PAS 실패(500) → cluster 접미사로 추론 (ap1 → ap). na 무조건 폴백 회귀 방지.
    access = _jwt({"dat": {"c": "ap1"}})
    assert fetch_shard(_ShardSess(pas_region=None), access, "idtok") == "ap"
