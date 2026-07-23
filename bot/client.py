import os

import discord
from discord import app_commands

from bot import views
from bot.commands import setup_commands
from bot.store_db import StoreDB

# 통화 공식 아이콘(valorant-api). VP=발로란트 포인트, KC=킹덤 크레딧
_CURRENCY_ICONS = {
    "vp": "https://media.valorant-api.com/currencies/85ad13f7-3d1b-5128-9eb2-7cd8ee0b5741/displayicon.png",
    "kc": "https://media.valorant-api.com/currencies/85ca954a-41f2-ce94-9b45-8ca3dd39a00d/displayicon.png",
}


async def _ensure_currency_emoji(client, name: str) -> str:
    """통화 아이콘을 애플리케이션 이모지로 등록(있으면 재사용). 마크업 반환, 실패 시 ""."""
    try:
        for em in await client.fetch_application_emojis():
            if em.name == name:
                return str(em)
        import httpx
        img = httpx.get(_CURRENCY_ICONS[name], timeout=20).content
        em = await client.create_application_emoji(name=name, image=img)
        return str(em)
    except Exception as e:
        print(f"[valorant-bot] {name} 이모지 준비 실패(텍스트 폴백):", e, flush=True)
        return ""


def _load_env():
    # .env 최소 파서 (python-dotenv 불필요)
    if os.path.exists(".env"):
        for line in open(".env"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def run():
    _load_env()
    token = os.environ["DISCORD_TOKEN"]
    key = os.environ["FERNET_KEY"]
    guild_id = os.environ.get("GUILD_ID")

    intents = discord.Intents.default()
    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client)
    db = StoreDB("data/accounts.db", key)
    setup_commands(tree, db)

    @client.event
    async def on_ready():
        await db.init()
        views.VP_EMOJI = await _ensure_currency_emoji(client, "vp")
        views.KC_EMOJI = await _ensure_currency_emoji(client, "kc")
        if guild_id:
            g = discord.Object(id=int(guild_id))
            tree.copy_global_to(guild=g)
            await tree.sync(guild=g)
        else:
            await tree.sync()
        print(f"[valorant-bot] 로그인: {client.user} (명령 동기화 완료)", flush=True)

    client.run(token)
