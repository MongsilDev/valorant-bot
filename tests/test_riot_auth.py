import pytest
from src.riot_auth import poll_once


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
