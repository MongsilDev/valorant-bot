import discord

from bot import views
from bot.session import StoreResult, StoreSkin


def test_store_embeds_have_riot_id_tier_and_thumbnail():
    res = StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/gun.png", tier_color=0x5A9FE2,
                         tier_name="디럭스", tier_icon="http://ti"),
               StoreSkin("프라임 팬텀", 1775, "")],
        reset_unix=1000, riot_id="몽실#KR1")
    embeds = views.build_store_embeds("몽실", res)
    assert all(isinstance(e, discord.Embed) for e in embeds)
    assert len(embeds) == 3  # 헤더 + 스킨 2
    assert "몽실#KR1" in embeds[0].title          # Riot ID 우선
    assert "<t:1000:R>" in embeds[0].description
    assert "3,550" in embeds[0].description        # 합계 VP
    assert embeds[1].title == "리버 밴달"
    assert embeds[1].description == "1,775 VP"
    assert embeds[1].colour.value == 0x5A9FE2      # 티어 대표색
    assert embeds[1].author.name == "디럭스"        # 티어명 표기
    assert embeds[1].thumbnail.url == "http://x/gun.png"  # 가로 비율 유지 썸네일
    assert embeds[2].thumbnail.url is None          # 아이콘 없으면 썸네일 없음
    assert embeds[2].author.name is None            # 티어 없으면 author 없음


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
