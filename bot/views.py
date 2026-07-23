import discord
from discord import ui

VALORANT_RED = 0xFF4655
# 시작 시 client가 VP 애플리케이션 이모지 마크업(`<:vp:id>`)을 채운다. 없으면 "VP" 텍스트 폴백.
VP_EMOJI = ""


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_store_embeds(display_name: str, result) -> list:
    # 상점 카드는 embed로 렌더한다. embed 썸네일은 Components V2 Section Thumbnail(정사각 크롭)과
    # 달리 이미지 가로 비율을 유지해 컴팩트한 가로 스트립으로 보인다(JETTBOT과 동일 방식).
    who = result.riot_id or display_name
    vp = VP_EMOJI or "VP"  # 공식 VP 아이콘(이모지) 있으면 대체, 없으면 텍스트
    r = result.reset_unix  # 09:00 정각으로 맞춤. <t:t>=초기화 시각, <t:R>=남은시간(실시간)
    # 닉네임 + 타임스탬프만 (제목/라벨 없음)
    header = discord.Embed(
        title=who,
        description=f"<t:{r}:t> | <t:{r}:R>",
        colour=VALORANT_RED,
    )
    embeds = [header]
    for sk in result.skins:
        price = f"{vp} {sk.cost_vp:,}" if VP_EMOJI else f"{sk.cost_vp:,} VP"
        # title 대신 description에 이름+가격을 넣어야 폰트가 작아지고(컴팩트) 높이가 줄며
        # 썸네일이 세로 중앙에 온다(JETTBOT과 동일 구조).
        e = discord.Embed(description=f"**{sk.name}**\n{price}")
        if sk.tier_color is not None:
            e.colour = sk.tier_color  # 등급은 좌측 색 바로만 표기
        if sk.icon:
            e.set_thumbnail(url=sk.icon)
        embeds.append(e)
    return embeds


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔한 뒤 승인하세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view
