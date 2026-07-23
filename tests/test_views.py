import discord

from bot import views
from bot.session import StoreResult, StoreSkin


def test_store_embeds_have_riot_id_tier_and_thumbnail():
    res = StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/gun.png", tier_color=0x5A9FE2),
               StoreSkin("프라임 팬텀", 1775, "")],
        reset_unix=1000, riot_id="몽실#KR1")
    embeds = views.build_store_embeds("몽실", res)
    assert all(isinstance(e, discord.Embed) for e in embeds)
    assert len(embeds) == 3  # 헤더 + 스킨 2
    assert embeds[0].title == "몽실#KR1"           # 닉네임을 제목으로(강조)
    assert "🛒" not in embeds[0].title             # 카트 이모지 제거
    assert "오늘의 상점" in embeds[0].description
    assert "<t:1000:R>" in embeds[0].description
    assert "합계" not in embeds[0].description       # 합계 제거
    assert embeds[1].title is None                 # title 없이 description만(컴팩트)
    assert "리버 밴달" in embeds[1].description
    assert "1,775 VP" in embeds[1].description      # VP 이모지 없으면 텍스트 폴백
    assert embeds[1].colour.value == 0x5A9FE2      # 티어는 색 바로만
    assert embeds[1].thumbnail.url == "http://x/gun.png"  # 가로 비율 유지 썸네일
    assert embeds[2].thumbnail.url is None          # 아이콘 없으면 썸네일 없음


def test_store_embeds_fall_back_to_display_name():
    res = StoreResult(skins=[], reset_unix=1, riot_id="")
    embeds = views.build_store_embeds("몽실", res)
    assert "몽실" in embeds[0].title


def test_text_view_is_layoutview():
    v = views.build_text_view("## 안내\n먼저 /계정")
    assert isinstance(v, discord.ui.LayoutView)


def test_login_view_references_attachment():
    v = views.build_login_view(2000)
    payload = str(v.to_components())
    assert "attachment://qr.png" in payload
    assert "<t:2000:R>" in payload
