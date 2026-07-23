import discord
from discord import ui

VALORANT_RED = 0xFF4655


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_store_embeds(display_name: str, result) -> list:
    # 상점 카드는 embed로 렌더한다. embed 썸네일은 Components V2 Section Thumbnail(정사각 크롭)과
    # 달리 이미지 가로 비율을 유지해 컴팩트한 가로 스트립으로 보인다(JETTBOT과 동일 방식).
    who = result.riot_id or display_name
    total = sum(sk.cost_vp for sk in result.skins)
    header = discord.Embed(
        title=f"🛒 {who}님의 오늘 상점",
        description=f"갱신 <t:{result.reset_unix}:R> · 합계 **{total:,}** VP",
        colour=VALORANT_RED,
    )
    embeds = [header]
    for sk in result.skins:
        e = discord.Embed(title=sk.name, description=f"{sk.cost_vp:,} VP")
        if sk.tier_color is not None:
            e.colour = sk.tier_color
        if sk.tier_name:
            e.set_author(name=sk.tier_name, icon_url=sk.tier_icon or None)
        if sk.icon:
            e.set_thumbnail(url=sk.icon)
        embeds.append(e)
    return embeds


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔·승인하세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view
