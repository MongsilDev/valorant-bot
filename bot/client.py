import os

import discord
from discord import app_commands

from bot.commands import setup_commands
from bot.store_db import StoreDB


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
        if guild_id:
            g = discord.Object(id=int(guild_id))
            tree.copy_global_to(guild=g)
            await tree.sync(guild=g)
        else:
            await tree.sync()
        print(f"[valorant-bot] 로그인: {client.user} (명령 동기화 완료)", flush=True)

    client.run(token)
