import asyncio
from datetime import timedelta
from types import SimpleNamespace

import discord
from cryptography.fernet import Fernet

from bot import client as bot_client


def _built_client(monkeypatch):
    built = []
    monkeypatch.setenv("DISCORD_TOKEN", "x")
    monkeypatch.setenv("FERNET_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(discord.Client, "run", lambda self, *a, **k: built.append(self))
    bot_client.run()
    return built[0]


def test_button_from_before_restart_gets_notice(monkeypatch):
    client = _built_client(monkeypatch)
    sent = []

    async def _send(**kw):
        sent.append(kw)

    def _press(created_at, kind=discord.InteractionType.component):
        asyncio.run(client.on_interaction(SimpleNamespace(
            type=kind, message=SimpleNamespace(created_at=created_at),
            response=SimpleNamespace(send_message=_send))))

    now = discord.utils.utcnow()
    _press(now + timedelta(seconds=1))
    _press(now - timedelta(hours=1), discord.InteractionType.application_command)
    assert sent == []  # 실행 중인 뷰의 버튼과 명령은 중복 응답 제외
    _press(now - timedelta(hours=1))
    assert "만료" in str(sent[0]["view"].to_components()) and sent[0]["ephemeral"]


def test_mentions_are_off_by_default(monkeypatch):
    allowed = _built_client(monkeypatch).allowed_mentions
    assert not (allowed.everyone or allowed.users or allowed.roles)


def test_tier_icons_use_fallback_source(monkeypatch):
    tiers = [{"tierName": "골드 1", "smallIcon": "http://i/g"},
             {"tierName": "골드 2", "smallIcon": "http://i/g2"}]
    monkeypatch.setattr(bot_client.valapi, "tier_sets", lambda s: [{"tiers": []}, {"tiers": tiers}])
    assert bot_client._tier_icon_urls() == {"tier_gold": "http://i/g"}
