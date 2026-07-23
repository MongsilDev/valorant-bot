import discord

from bot import views
from bot.session import StoreResult, StoreSkin


def test_store_view_is_layoutview_no_embed():
    res = StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/i.png"),
               StoreSkin("프라임 팬텀", 1775, "")],
        reset_unix=1000)
    v = views.build_store_view("몽실", res)
    assert isinstance(v, discord.ui.LayoutView)
    payload = str(v.to_components())
    assert "<t:1000:R>" in payload
    assert "리버 밴달" in payload
    assert "1,775 VP" in payload


def test_text_view_is_layoutview():
    v = views.build_text_view("## 안내\n먼저 /계정")
    assert isinstance(v, discord.ui.LayoutView)


def test_login_view_references_attachment():
    v = views.build_login_view(2000)
    payload = str(v.to_components())
    assert "attachment://qr.png" in payload
    assert "<t:2000:R>" in payload
