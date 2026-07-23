import discord

from bot import views
from bot.session import StoreResult, StoreSkin


def test_store_view_is_layoutview_no_embed():
    res = StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/gun.png", tier_color=0x5A9FE2),
               StoreSkin("프라임 팬텀", 1775, "")],
        reset_unix=1000, riot_id="몽실#KR1")
    v = views.build_store_view("몽실", res)
    assert isinstance(v, discord.ui.LayoutView)
    payload = str(v.to_components())
    assert "<t:1000:R>" in payload
    assert "몽실#KR1" in payload          # Riot ID 우선 표기
    assert "리버 밴달" in payload
    assert "http://x/gun.png" in payload  # 전폭 건 이미지 URL(MediaGallery)
    assert "1,775" in payload


def test_store_view_falls_back_to_display_name():
    res = StoreResult(skins=[], reset_unix=1, riot_id="")
    payload = str(views.build_store_view("몽실", res).to_components())
    assert "몽실" in payload


def test_store_view_uses_attachment_when_icon_png():
    res = StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/gun.png", tier_color=0x5A9FE2, icon_png=b"PNG")],
        reset_unix=1000, riot_id="몽실#KR1")
    payload = str(views.build_store_view("몽실", res).to_components())
    assert "attachment://skin_0.png" in payload  # 정사각 첨부 우선
    assert "http://x/gun.png" not in payload


def test_text_view_is_layoutview():
    v = views.build_text_view("## 안내\n먼저 /계정")
    assert isinstance(v, discord.ui.LayoutView)


def test_login_view_references_attachment():
    v = views.build_login_view(2000)
    payload = str(v.to_components())
    assert "attachment://qr.png" in payload
    assert "<t:2000:R>" in payload
