"""실계정으로 fetch_profile을 돌려 테스트 채널에 프로필 embed를 전송한다.

사용: .venv/bin/python scripts/preview_profile.py [닉네임#태그]
쿠키: .cache/preview_cookies.json. 없으면 QR 로그인(.cache/preview_qr.png 스캔) 후 저장.
"""
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import discord

from bot import session, views
from src import riot_auth
from src.http import new_session

CHANNEL_ID = 1359323674410221641
COOKIE_PATH = ".cache/preview_cookies.json"
QR_PATH = ".cache/preview_qr.png"


def _load_env():
    for line in open(".env"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def _qr_login() -> list:
    import qrcode
    s = new_session()
    info = riot_auth.create_qr_login(s)
    os.makedirs(".cache", exist_ok=True)
    qrcode.make(info["qr_url"]).save(QR_PATH)
    print(f"QR 저장: {QR_PATH} — Riot Mobile로 스캔 후 승인 (180초)", flush=True)
    token = riot_auth.poll_qr_login(s, info["sdk_sid"], timeout=180)
    ts = riot_auth.exchange_login_token(token)
    return ts.cookies


def _cookies() -> list:
    try:
        return json.load(open(COOKIE_PATH))
    except Exception:
        cookies = _qr_login()
        json.dump(cookies, open(COOKIE_PATH, "w"))
        os.chmod(COOKIE_PATH, 0o600)
        return cookies


async def main():
    _load_env()
    cookies = _cookies()
    kwargs = {"riot_name": sys.argv[1]} if len(sys.argv) > 1 else {}
    t0 = time.time()
    result = await session.fetch_profile(cookies, **kwargs)
    print(f"조회 {time.time() - t0:.1f}s", flush=True)
    print("결과:", result, flush=True)
    if result.cookies:
        json.dump(result.cookies, open(COOKIE_PATH, "w"))
        os.chmod(COOKIE_PATH, 0o600)

    client = discord.Client(intents=discord.Intents.default())

    @client.event
    async def on_ready():
        try:
            ch = await client.fetch_channel(CHANNEL_ID)
            await ch.send(embeds=views.profile_embeds(result))
            print("채널 전송 완료", flush=True)
        finally:
            await client.close()

    await client.start(os.environ["DISCORD_TOKEN"])


if __name__ == "__main__":
    asyncio.run(main())
