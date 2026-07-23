import discord
from discord import ui

VALORANT_RED = 0xFF4655


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_store_view(display_name: str, result) -> ui.LayoutView:
    children = [
        ui.TextDisplay(f"## 🛒 {display_name}님의 오늘 상점\n갱신 <t:{result.reset_unix}:R>"),
        ui.Separator(),
    ]
    for sk in result.skins:
        label = f"**{sk.name}** · {sk.cost_vp:,} VP"
        if sk.icon:
            children.append(ui.Section(ui.TextDisplay(label), accessory=ui.Thumbnail(sk.icon)))
        else:
            children.append(ui.TextDisplay(label))
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(*children, accent_colour=VALORANT_RED))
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
