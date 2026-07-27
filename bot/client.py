import asyncio
import os

import discord
import httpx
import sentry_sdk
from discord import app_commands

from bot import views
from bot.commands import setup_commands
from bot.store_db import StoreDB
from src import store

# 장애 추적(Sentry). DSN이 비면 transport 없이 no-op — 로컬/미설정 무해.
# discord.py가 client.run()에서 로깅을 세팅하므로 LoggingIntegration이 미처리 명령/이벤트
# 예외(ERROR)를 자동 수집한다. 일시적 네트워크 예외는 재시도되므로 노이즈로 보내지 않는다.
_NOISE_EXC_NAMES = (
    "TimeoutException", "ConnectTimeout", "ReadTimeout", "PoolTimeout",
    "ConnectError", "ReadError", "RemoteProtocolError",
    "ConnectionClosed", "ConnectionResetError", "GatewayNotFound",
)


def _sentry_before_send(event, hint):
    exc_info = hint.get("exc_info")
    if exc_info and getattr(exc_info[0], "__name__", "") in _NOISE_EXC_NAMES:
        return None
    return event

# 통화 공식 아이콘(valorant-api). UUID는 src.store의 단일 출처를 재사용.
_CURRENCY_ICONS = {
    "vp": f"https://media.valorant-api.com/currencies/{store.VP_UUID}/displayicon.png",
    "kc": f"https://media.valorant-api.com/currencies/{store.KC_UUID}/displayicon.png",
}


async def _load_currency_emojis(client) -> dict:
    """vp/kc 통화 이모지 마크업 맵. 기존 이모지는 재사용, 없으면 생성, 실패 시 "" 폴백.

    애플리케이션 이모지 목록을 한 번만 조회하고, 다운로드는 스레드로 돌려 이벤트루프 블록 방지.
    """
    try:
        existing = {em.name: str(em) for em in await client.fetch_application_emojis()}
    except Exception as e:
        print("[valorant-bot] 이모지 목록 조회 실패(텍스트 폴백):", e, flush=True)
        existing = {}
    out = {}
    for name in ("vp", "kc"):
        if name in existing:
            out[name] = existing[name]
            continue
        try:
            img = await asyncio.to_thread(
                lambda n=name: httpx.get(_CURRENCY_ICONS[n], timeout=20).content)
            em = await client.create_application_emoji(name=name, image=img)
            out[name] = str(em)
        except Exception as e:
            print(f"[valorant-bot] {name} 이모지 준비 실패(텍스트 폴백):", e, flush=True)
            out[name] = ""
    return out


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
    sentry_sdk.init(
        dsn=os.environ.get("SENTRY_DSN", ""),
        traces_sample_rate=0.1,
        environment="production",
        before_send=_sentry_before_send,
        # 스택 로컬변수 수집 금지 — 명령 핸들러 로컬에 복호화된 인증 쿠키가 살아 있어
        # 미처리 예외 한 번이면 Sentry로 평문 유출된다(기본 스크러버는 'cookies'를 안 지움).
        include_local_variables=False,
    )
    token = os.environ["DISCORD_TOKEN"]
    key = os.environ["FERNET_KEY"]
    guild_id = os.environ.get("GUILD_ID")

    intents = discord.Intents.default()
    intents.members = True  # /팀추첨: 음성채널 멤버 목록·역할 조회(Server Members Intent 필요)
    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client)
    db = StoreDB("data/accounts.db", key)
    setup_commands(tree, db)

    @client.event
    async def on_ready():
        await db.init()
        emojis = await _load_currency_emojis(client)
        views.VP_EMOJI = emojis["vp"]
        views.KC_EMOJI = emojis["kc"]
        if guild_id:
            g = discord.Object(id=int(guild_id))
            tree.copy_global_to(guild=g)
            await tree.sync(guild=g)
        else:
            await tree.sync()
        print(f"[valorant-bot] 로그인: {client.user} (명령 동기화 완료)", flush=True)

    client.run(token)
