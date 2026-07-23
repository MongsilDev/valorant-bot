import discord
from discord import ui

VALORANT_RED = 0xFF4655
# 시작 시 client가 VP/KC 애플리케이션 이모지 마크업(`<:vp:id>`)을 채운다. 없으면 텍스트 폴백.
VP_EMOJI = ""
KC_EMOJI = ""


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_store_embeds(display_name: str, result) -> list:
    # 상점 카드는 embed로 렌더한다. embed 썸네일은 Components V2 Section Thumbnail(정사각 크롭)과
    # 달리 이미지 가로 비율을 유지해 컴팩트한 가로 스트립으로 보인다(JETTBOT과 동일 방식).
    who = result.riot_id or display_name
    vp = VP_EMOJI or "VP"  # 공식 아이콘(이모지) 있으면 대체, 없으면 텍스트
    kc = KC_EMOJI or "KC"
    r = result.reset_unix  # 09:00 정각으로 맞춤. <t:t>=초기화 시각, <t:R>=남은시간(실시간)
    # 헤더: 닉네임 + 타임스탬프 + 잔액(VP·KC)
    header = discord.Embed(
        title=who,
        description=f"<t:{r}:t> | <t:{r}:R>\n{vp} {result.vp:,}   {kc} {result.kc:,}",
        colour=VALORANT_RED,
    )
    embeds = [header]
    # 오늘의 상점 (스킨별 썸네일)
    for sk in result.skins:
        price = f"{vp} {sk.cost_vp:,}" if VP_EMOJI else f"{sk.cost_vp:,} VP"
        e = discord.Embed(description=f"**{sk.name}**\n{price}")
        if sk.tier_color is not None:
            e.colour = sk.tier_color  # 등급은 좌측 색 바로만 표기
        if sk.icon:
            e.set_thumbnail(url=sk.icon)
        embeds.append(e)
    # 야시장 (할인 스킨, 활성 시에만)
    if result.night_market:
        lines = [f"**{n.name}** {vp} {n.disc:,} ~~{n.base:,}~~ (-{n.pct}%)"
                 for n in result.night_market]
        embeds.append(discord.Embed(title="야시장", description="\n".join(lines), colour=0x8B5CF6))
    # 번들
    if result.bundle:
        b = result.bundle
        embeds.append(discord.Embed(
            title=f"번들 {b.name}",
            description=f"{vp} {b.disc:,} ~~{b.base:,}~~ (-{b.pct}%)\n{b.count}종 구성",
            colour=0xF59E0B))
    # 장식 (킹덤 크레딧)
    if result.accessory:
        lines = [f"**{a.name}** {kc} {a.kc:,}" for a in result.accessory]
        embeds.append(discord.Embed(title="장식", description="\n".join(lines), colour=0x14B8A6))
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
