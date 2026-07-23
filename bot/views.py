import discord
from discord import ui

VALORANT_RED = 0xFF4655


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_store_view(display_name: str, result) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    who = result.riot_id or display_name
    # 헤더: 누구의 상점 + 갱신 시각(상대 타임스탬프)
    view.add_item(ui.Container(
        ui.TextDisplay(f"## 🛒 {who}님의 오늘 상점\n갱신 <t:{result.reset_unix}:R>"),
        accent_colour=VALORANT_RED,
    ))
    # 스킨마다 자체 컨테이너 — 티어 대표색 accent + 작은 아이콘(Section Thumbnail)
    # 정사각 패딩 PNG는 첨부(attachment://)로 참조(크롭 방지), 없으면 원본 URL 폴백.
    for i, sk in enumerate(result.skins):
        label = f"### {sk.name}\n**{sk.cost_vp:,}** VP"
        thumb = None
        if sk.icon_png:
            thumb = ui.Thumbnail(f"attachment://skin_{i}.png")
        elif sk.icon:
            thumb = ui.Thumbnail(sk.icon)
        body = ui.Section(ui.TextDisplay(label), accessory=thumb) if thumb else ui.TextDisplay(label)
        view.add_item(ui.Container(body, accent_colour=sk.tier_color))
    return view


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔·승인하세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view
