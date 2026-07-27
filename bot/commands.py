import asyncio
import io
import time

import discord
import sentry_sdk
from discord import app_commands

from bot import session, teams, views


def setup_commands(tree: app_commands.CommandTree, db):

    @tree.error
    async def on_command_error(interaction: discord.Interaction,
                               error: app_commands.AppCommandError):
        # 미처리 명령 예외의 최종 방어선 — defer 후 조용히 죽어 '응답 없음'으로 끝나지 않게.
        print(f"[valorant-bot] 명령 오류({interaction.command and interaction.command.name}):",
              error, flush=True)
        sentry_sdk.capture_exception(error)
        msg = views.build_text_view("오류가 발생했어요. 잠시 후 다시 시도해주세요.")
        try:
            if interaction.response.is_done():
                await interaction.followup.send(view=msg, ephemeral=True)
            else:
                await interaction.response.send_message(view=msg, ephemeral=True)
        except Exception:
            pass

    @tree.command(name="계정", description="Riot 계정 연동 관리")
    async def account(interaction: discord.Interaction):
        await _send_account(interaction, db)

    @tree.command(name="상점", description="오늘의 VALORANT 상점 조회")
    async def shop(interaction: discord.Interaction):
        uid = interaction.user.id
        if not await db.exists(uid):
            await interaction.response.send_message(
                view=views.build_text_view("먼저 `/계정`에서 로그인해주세요."), ephemeral=True)
            return
        await interaction.response.defer()  # 공개 응답 준비
        cookies, ref = await db.load_cookies(uid)
        try:
            result = await session.fetch_store(cookies)
        except session.SessionExpired:
            await interaction.delete_original_response()
            await interaction.followup.send(
                view=views.build_text_view("세션이 만료됐어요. `/계정`에서 다시 로그인해주세요."),
                ephemeral=True)
            return
        except session.StoreError as e:
            await interaction.delete_original_response()
            await interaction.followup.send(
                view=views.build_text_view(f"상점 조회에 실패했어요: {e}"), ephemeral=True)
            return
        if result.cookies:
            await db.refresh_cookies(uid, result.cookies, ref)  # 회전된 쿠키 재저장 — 세션 수명 연장
        view = views.StoreView(interaction.user.display_name, result, interaction.user.id)
        view.message = await interaction.followup.send(embeds=view.embeds(), view=view)

    @tree.command(name="맵추첨", description="발로란트 맵 랜덤 추첨")
    async def map_roulette(interaction: discord.Interaction):
        await interaction.response.defer()  # 맵 목록 조회(캐시 미스 시 API 1회) 시간 확보
        maps = await session.fetch_maps()
        if not maps:
            await interaction.followup.send(
                view=views.build_text_view("맵 목록을 불러오지 못했어요. 잠시 후 다시 시도해주세요."))
            return
        view = views.MapRouletteView(maps)
        view.message = await interaction.followup.send(embed=views.map_spin_embed(), wait=True)
        await view.spin()

    @tree.command(name="팀추첨", description="음성채널 인원으로 5대5 내전 팀 밸런스 배정")
    async def team_draft(interaction: discord.Interaction):
        if interaction.guild is None:
            await interaction.response.send_message(
                view=views.build_text_view("서버 음성채널에서 사용해주세요."), ephemeral=True)
            return
        voice = interaction.user.voice
        if not voice or not voice.channel:
            await interaction.response.send_message(
                view=views.build_text_view("음성채널에 들어가서 사용해주세요."), ephemeral=True)
            return
        members = [m for m in voice.channel.members if not m.bot]  # 봇 계정 제외
        if len(members) < teams.ROSTER:
            await interaction.response.send_message(
                view=views.build_text_view(
                    f"5대5 내전은 {teams.ROSTER}명이 필요해요. 지금 {len(members)}명이에요."),
                ephemeral=True)
            return
        if len(members) > teams.ROSTER:
            if len(members) > views.SELECT_MAX:  # 제외 UI가 감당 못 하는 규모
                await interaction.response.send_message(
                    view=views.build_text_view(
                        f"음성채널 인원이 너무 많아요({views.SELECT_MAX}명 초과)."
                        " 인원을 줄이고 다시 시도해주세요."),
                    ephemeral=True)
                return
            # 초과 인원은 제외 선택 UI로 10명을 맞춘 뒤 배정.
            await interaction.response.send_message(
                view=views.TeamPickView(members), ephemeral=True)
            return
        # 정확히 10명 — 티어 검증(1회) 후 바로 배정.
        players, meta, missing = views.resolve_roster(members)
        if missing:
            await interaction.response.send_message(
                view=views.build_text_view(views.missing_tier_message(missing)),
                ephemeral=True)
            return
        await interaction.response.defer()
        message = await interaction.followup.send(embed=views.team_spin_embed(), wait=True)
        await views.launch_draft(message, players, meta, interaction.guild)


async def _send_account(interaction: discord.Interaction, db):
    uid = interaction.user.id
    if not await db.exists(uid):
        await interaction.response.send_message(view=_account_logged_out_view(db), ephemeral=True)
        return
    # 연동 계정 요약(Riot ID·서버·프로필)은 재인증이 필요해 defer 후 조회.
    await interaction.response.defer(ephemeral=True)
    cookies, ref = await db.load_cookies(uid)
    try:
        info = await session.fetch_account(cookies)
    except session.SessionExpired:
        await interaction.followup.send(view=_account_logged_out_view(db, expired=True),
                                        ephemeral=True)
        return
    except session.StoreError:
        info = session.AccountInfo()  # 일시 오류면 요약 없이 기본 연동 화면
    if info.cookies:
        await db.refresh_cookies(uid, info.cookies, ref)  # 회전된 쿠키 재저장 — 세션 수명 연장
    view = _account_logged_in_view(db, await db.updated_at(uid), info)
    await interaction.followup.send(view=view, ephemeral=True)


def _account_view(body, btn: discord.ui.Button) -> discord.ui.LayoutView:
    # 계정 카드 공통 틀: 본문 컴포넌트 + 액션 버튼 하나.
    view = discord.ui.LayoutView(timeout=180)
    view.add_item(discord.ui.Container(
        body,
        discord.ui.ActionRow(btn),
        accent_colour=views.VALORANT_RED,
    ))
    return view


def _account_logged_out_view(db, expired: bool = False) -> discord.ui.LayoutView:
    btn = discord.ui.Button(label="로그인", emoji="🔑", style=discord.ButtonStyle.primary)

    async def on_login(interaction: discord.Interaction):
        await _do_login(interaction, db)

    btn.callback = on_login
    status = ("상태: **세션 만료**\n다시 로그인해주세요." if expired
              else "상태: **미연동**\n\n로그인하면 `/상점`으로 오늘 상점을 조회할 수 있어요.")
    return _account_view(discord.ui.TextDisplay(
        f"## 👤 계정\n{status}\n"
        "⚠️ 비공식 툴이에요. 본인 계정만 자기 책임하에 사용해주세요."), btn)


def _account_logged_in_view(db, updated: str, info) -> discord.ui.LayoutView:
    btn = discord.ui.Button(label="로그아웃", emoji="🚪", style=discord.ButtonStyle.danger)

    async def on_logout(interaction: discord.Interaction):
        cookies, _ = await db.load_cookies(interaction.user.id)
        await db.delete(interaction.user.id)
        await interaction.response.edit_message(
            view=views.build_text_view("로그아웃됐어요. `/계정`으로 다시 로그인할 수 있어요."))
        if cookies:
            await session.riot_logout(cookies)  # 응답 후라 지연 무해 — 서버측 세션도 종료

    btn.callback = on_logout
    who = info.riot_id or "연동됨"
    lines = ["## 👤 계정", f"**{who}**"]
    if info.shard:
        lines.append(f"서버 {info.shard.upper()}")
    if updated:
        lines.append(f"연동일 {updated}")
    body = discord.ui.TextDisplay("\n".join(lines))
    if info.card_icon:
        # 프로필 카드는 정사각이라 Section Thumbnail 크롭 무해.
        body = discord.ui.Section(body, accessory=discord.ui.Thumbnail(media=info.card_icon))
    return _account_view(body, btn)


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
        except RuntimeError:
            break  # QR 세션 만료/무효 = 진짜 종료
        except Exception as e:
            print("[valorant-bot] 폴링 일시 오류(재시도):", e, flush=True)
            continue  # 일시 네트워크 오류는 다음 틱에 재시도(만료로 오인 금지)
        if token:
            break

    if not token:
        await interaction.edit_original_response(
            view=views.build_text_view("❌ 만료됐어요. `/계정`에서 다시 시도해주세요."), attachments=[])
        return

    cookies = await session.exchange(token)
    await db.save_cookies(interaction.user.id, cookies)
    await interaction.edit_original_response(
        view=views.build_text_view("✅ 로그인 완료! `/상점`으로 오늘 상점을 확인해보세요."), attachments=[])
