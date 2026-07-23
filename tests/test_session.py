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
        parse_night_market = staticmethod(
            lambda raw: ([{"skin_uuid": "N1", "base": 875, "disc": 517, "pct": 41}], 7200))
        parse_bundle = staticmethod(
            lambda raw: {"data_asset_id": "B1", "base": 2375, "disc": 1425, "pct": 40, "count": 3, "remaining": 10800})
        parse_accessory = staticmethod(
            lambda raw: ([{"type_id": "T1", "item_id": "A1", "kc": 4000}], 14400))
        fetch_wallet = staticmethod(lambda s, t, p, sh, v: {"vp": 100, "kc": 200})

    monkeypatch.setattr(session, "store", _ST())

    class _VA:
        client_version = staticmethod(lambda s: "1.0")

        @staticmethod
        def resolve(s, uuid, lang="ko-KR"):
            from src.models import SkinMeta
            return SkinMeta(uuid=uuid, name=f"스킨-{uuid}", icon=f"ic-{uuid}")

        tier_color = staticmethod(lambda s, uuid: 0x112233 if uuid in ("U1", "N1") else None)
        resolve_bundle = staticmethod(lambda s, aid: ("매치데이", "bicon"))
        resolve_item = staticmethod(lambda s, t, i: ("스프레이", "aicon"))

    monkeypatch.setattr(session, "valapi", _VA())
    monkeypatch.setattr(session.time, "time", lambda: 1000.0)

    res = asyncio.run(session.fetch_store("SSID"))
    assert [sk.name for sk in res.skins] == ["스킨-U1", "스킨-U2"]
    assert res.skins[0].cost_vp == 1775
    assert res.skins[1].icon == "ic-U2"
    assert res.skins[0].tier_color == 0x112233
    assert res.skins[1].tier_color is None
    assert res.riot_id == "몽실#KR1"
    assert res.vp == 100 and res.kc == 200  # 지갑 잔액
    # 야시장 — 이름·할인·티어색(스킨이므로 적용)
    assert res.night_market[0].name == "스킨-N1" and res.night_market[0].disc == 517
    assert res.night_market[0].tier_color == 0x112233
    # 번들 / 장식
    assert res.bundle.name == "매치데이" and res.bundle.count == 3
    assert res.accessory[0].name == "스프레이"
    # 상점별 만료시간이 전부 다름 (각각 분 올림)
    assert res.reset_unix == 4620      # daily 1000+3600
    assert res.night_reset == 8220     # 1000+7200
    assert res.bundle_reset == 11820   # 1000+10800
    assert res.accessory_reset == 15420  # 1000+14400
    assert len({res.reset_unix, res.night_reset, res.bundle_reset, res.accessory_reset}) == 4


def test_fetch_store_reauth_fail_raises(monkeypatch):
    monkeypatch.setattr(session, "new_session", lambda: object())

    class _RA:
        def reauth(self, s, ssid):
            raise ValueError("expired")

    monkeypatch.setattr(session, "riot_auth", _RA())
    with pytest.raises(session.SessionExpired):
        asyncio.run(session.fetch_store("SSID"))
