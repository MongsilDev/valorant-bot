import asyncio

import pytest

from bot import session


class _Offer:
    def __init__(self, uuid, vp):
        self.skin_uuid = uuid
        self.cost_vp = vp


def test_fetch_store_maps_offers_to_result(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: object())

    class _RA:
        def reauth(self, s, ssid):
            from src.models import TokenSet
            return TokenSet(access_token="AT")

        fetch_userinfo = staticmethod(
            lambda s, a: {"sub": "PU", "acct": {"game_name": "몽실", "tag_line": "KR1"}})
        fetch_entitlements = staticmethod(lambda s, a: "ENT")
        fetch_shard = staticmethod(lambda s, a: "kr")

    monkeypatch.setattr(session, "riot_auth", _RA())

    class _ST:
        fetch_storefront = staticmethod(lambda s, t, p, sh, v: {"raw": 1})
        parse_storefront = staticmethod(
            lambda raw: ([_Offer("U1", 1775), _Offer("U2", 875)], 3600))

    monkeypatch.setattr(session, "store", _ST())

    class _VA:
        client_version = staticmethod(lambda s: "1.0")

        @staticmethod
        def resolve(s, uuid, lang="ko-KR"):
            from src.models import SkinMeta
            return SkinMeta(uuid=uuid, name=f"스킨-{uuid}", icon=f"ic-{uuid}")

        tier_info = staticmethod(
            lambda s, uuid: {"c": 0x112233, "n": "디럭스", "i": "tic"} if uuid == "U1" else None)

    monkeypatch.setattr(session, "valapi", _VA())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)

    res = asyncio.run(session.fetch_store("SSID"))
    assert [sk.name for sk in res.skins] == ["스킨-U1", "스킨-U2"]
    assert res.skins[0].cost_vp == 1775
    assert res.skins[1].icon == "ic-U2"
    assert res.skins[0].tier_color == 0x112233
    assert res.skins[0].tier_name == "디럭스"
    assert res.skins[1].tier_color is None
    assert res.skins[1].tier_name == ""
    assert res.riot_id == "몽실#KR1"
    assert res.reset_unix == 1000 + 3600


def test_fetch_store_reauth_fail_raises(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: object())

    class _RA:
        def reauth(self, s, ssid):
            raise ValueError("expired")

    monkeypatch.setattr(session, "riot_auth", _RA())
    with pytest.raises(session.SessionExpired):
        asyncio.run(session.fetch_store("SSID"))
