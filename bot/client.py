import asyncio
import logging
import os
import sys

import discord
import httpx
from discord import app_commands

from bot import views
from bot.commands import setup_commands
from bot.store_db import StoreDB
from src import store, valapi
from src.http import new_session

log = logging.getLogger("valorant-bot.client")

# 음성 기능을 쓰지 않아 PyNaCl, davey 미설치 경고를 끔
discord.VoiceClient.warn_nacl = False
discord.VoiceClient.warn_dave = False

_CURRENCY_ICONS = {
    "vp": f"https://media.valorant-api.com/currencies/{store.VP_UUID}/displayicon.png",
    "kc": f"https://media.valorant-api.com/currencies/{store.KC_UUID}/displayicon.png",
}

# 티어 역할명(한국어)이 단일 출처라 이모지명 매핑도 한국어 키로 둔다.
_TIER_EMOJI_NAMES = {
    "아이언": "tier_iron",
    "브론즈": "tier_bronze",
    "실버": "tier_silver",
    "골드": "tier_gold",
    "플래티넘": "tier_platinum",
    "다이아몬드": "tier_diamond",
    "초월자": "tier_ascendant",
    "불멸": "tier_immortal",
    "레디언트": "tier_radiant",
}


def _tier_icon_urls() -> dict:
    """이모지명별 티어 smallIcon URL. 최신 티어 세트 기준.

    역할명 매칭 때문에 언어는 ko-KR 고정. 서브티어 아이콘은 모양이 같아 첫 항목만 쓴다.
    """
    s = new_session()
    try:
        tiers = valapi.tier_sets(s)[-1]["tiers"]
    finally:
        s.close()
    out = {}
    for t in tiers:
        name = _TIER_EMOJI_NAMES.get(t["tierName"].split()[0])
        if name and t.get("smallIcon"):
            out.setdefault(name, t["smallIcon"])
    return out


async def _load_app_emojis(client, icons: dict) -> dict:
    """이름과 아이콘 URL 스펙대로 앱 이모지 마크업 맵을 만든다 (준비 실패 시 "" 폴백)."""
    try:
        existing = {em.name: str(em) for em in await client.fetch_application_emojis()}
    except Exception as e:
        log.warning("이모지 목록 조회 실패(텍스트 폴백): %s", e)
        existing = {}
    out = {}
    for name, url in icons.items():
        if name in existing:
            out[name] = existing[name]
            continue
        if not url:  # URL 조회 실패분: 기존 이모지 재사용만 시도하고 생성은 건너뜀
            out[name] = ""
            continue
        try:
            img = await asyncio.to_thread(lambda u=url: httpx.get(u, timeout=20).content)
            em = await client.create_application_emoji(name=name, image=img)
            out[name] = str(em)
        except Exception as e:
            log.warning("%s 이모지 준비 실패(텍스트 폴백): %s", name, e)
            out[name] = ""
    return out


def run():
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("valorant-bot").setLevel(logging.INFO)
    logging.getLogger("discord").setLevel(logging.INFO)
    token = os.environ["DISCORD_TOKEN"]
    key = os.environ["FERNET_KEY"]
    guild_id = os.environ.get("GUILD_ID")

    intents = discord.Intents.default()
    intents.members = True  # /팀추첨: 음성채널 멤버 목록, 역할 조회(Server Members Intent 필요)
    client = discord.Client(intents=intents, allowed_mentions=discord.AllowedMentions.none())
    tree = app_commands.CommandTree(client)
    db = StoreDB("data/accounts.db", key)
    setup_commands(tree, db)

    started_at = discord.utils.utcnow()
    ready = {"done": False}

    @client.event
    async def on_interaction(interaction: discord.Interaction):
        # 재시작 전에 보낸 메시지의 버튼은 메모리에 뷰가 없어 별도 안내
        if (interaction.type is discord.InteractionType.component
                and interaction.message and interaction.message.created_at < started_at):
            await interaction.response.send_message(
                view=views.build_text_view("버튼이 만료됐습니다.\n명령을 다시 실행해주세요."),
                ephemeral=True)

    @client.event
    async def on_ready():
        # on_ready는 재연결 때마다 재발화. 준비는 성공할 때까지 한 번만
        if ready["done"]:
            return
        await db.init()
        tier_urls = {}
        try:
            tier_urls = await asyncio.to_thread(_tier_icon_urls)
        except Exception as e:
            log.warning("티어 아이콘 목록 조회 실패(기존 이모지만 재사용): %s", e)
        icons = dict(_CURRENCY_ICONS)
        icons |= {name: tier_urls.get(name, "") for name in _TIER_EMOJI_NAMES.values()}
        emojis = await _load_app_emojis(client, icons)
        # 앞선 시도에서 확보한 마크업은 일시 오류로 비우지 않음
        views.VP_EMOJI = emojis["vp"] or views.VP_EMOJI
        views.KC_EMOJI = emojis["kc"] or views.KC_EMOJI
        views.TIER_EMOJIS = {
            tier: emojis.get(name, "") or views.TIER_EMOJIS.get(tier, "")
            for tier, name in _TIER_EMOJI_NAMES.items()}
        if guild_id:
            g = discord.Object(id=int(guild_id))
            tree.copy_global_to(guild=g)
            await tree.sync(guild=g)
        else:
            await tree.sync()
        ready["done"] = True
        log.info("로그인: %s (명령 동기화 완료)", client.user)

    client.run(token, log_handler=None)
