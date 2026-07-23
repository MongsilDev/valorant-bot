import asyncio
import io
import time

import discord
from discord import app_commands

from bot import session, views


def setup_commands(tree: app_commands.CommandTree, db):

    @tree.command(name="계정", description="Riot 계정 연동 관리 (로그인/로그아웃)")
    async def account(interaction: discord.Interaction):
        await _send_account(interaction, db)

    @tree.command(name="상점", description="오늘의 VALORANT 상점 조회")
    async def shop(interaction: discord.Interaction):
        uid = interaction.user.id
        if not await db.exists(uid):
            await interaction.response.send_message(
                view=views.build_text_view("먼저 `/계정`에서 로그인하세요."), ephemeral=True)
            return
        await interaction.response.defer()  # 공개 응답 준비
        ssid = await db.load_ssid(uid)
        try:
            result = await session.fetch_store(ssid)
        except session.SessionExpired:
            await interaction.delete_original_response()
            await interaction.followup.send(
                view=views.build_text_view("세션이 만료됐어요. `/계정`에서 다시 로그인하세요."),
                ephemeral=True)
            return
        except session.StoreError as e:
            await interaction.delete_original_response()
            await interaction.followup.send(
                view=views.build_text_view(f"상점 조회 실패: {e}"), ephemeral=True)
            return
        files = [discord.File(io.BytesIO(sk.icon_png), filename=f"skin_{i}.png")
                 for i, sk in enumerate(result.skins) if sk.icon_png]
        await interaction.followup.send(
            view=views.build_store_view(interaction.user.display_name, result),
            files=files)


async def _send_account(interaction: discord.Interaction, db):
    uid = interaction.user.id
    if await db.exists(uid):
        view = _account_logged_in_view(db, await db.updated_at(uid))
    else:
        view = _account_logged_out_view(db)
    await interaction.response.send_message(view=view, ephemeral=True)


def _account_logged_out_view(db) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=180)
    btn = discord.ui.Button(label="로그인", emoji="🔑", style=discord.ButtonStyle.primary)

    async def on_login(interaction: discord.Interaction):
        await _do_login(interaction, db)

    btn.callback = on_login
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(
            "## 👤 계정\n상태: **미연동**\n\n로그인하면 `/상점`으로 오늘 상점을 조회할 수 있어요.\n"
            "⚠️ 비공식 툴입니다. 본인 계정만 사용하고 자기 책임하에 이용하세요."),
        discord.ui.ActionRow(btn),
        accent_colour=views.VALORANT_RED,
    ))
    return view


def _account_logged_in_view(db, updated: str) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=180)
    btn = discord.ui.Button(label="로그아웃", emoji="🚪", style=discord.ButtonStyle.danger)

    async def on_logout(interaction: discord.Interaction):
        await db.delete(interaction.user.id)
        await interaction.response.edit_message(
            view=views.build_text_view("로그아웃됐어요. `/계정`으로 다시 로그인할 수 있어요."))

    btn.callback = on_logout
    view.add_item(discord.ui.Container(
        discord.ui.TextDisplay(f"## 👤 계정\n상태: **연동됨** ({updated} 연동)"),
        discord.ui.ActionRow(btn),
        accent_colour=views.VALORANT_RED,
    ))
    return view


async def _do_login(interaction: discord.Interaction, db):
    await interaction.response.defer()
    sess, info = await session.start_login()
    deadline = int(time.time()) + 180
    qr_file = discord.File(io.BytesIO(info["qr_png"]), filename="qr.png")
    await interaction.edit_original_response(
        view=views.build_login_view(deadline), attachments=[qr_file])

    # 상대 타임스탬프가 클라이언트에서 카운트다운되므로 폴링 중 메시지 편집 불필요.
    token = None
    while time.time() < deadline:
        await asyncio.sleep(2)
        try:
            token = await session.poll_login(sess, info["sdk_sid"])
        except Exception:
            token = None
            break
        if token:
            break

    if not token:
        await interaction.edit_original_response(
            view=views.build_text_view("❌ 만료됐어요. `/계정`에서 다시 시도하세요."), attachments=[])
        return

    ssid = await session.exchange(token)
    await db.save_ssid(interaction.user.id, ssid)
    await interaction.edit_original_response(
        view=views.build_text_view("✅ 로그인 완료! `/상점`으로 오늘 상점을 확인하세요."), attachments=[])
