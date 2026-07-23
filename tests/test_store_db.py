import asyncio
import sqlite3

from cryptography.fernet import Fernet

from bot.store_db import StoreDB


def _db(tmp_path):
    return StoreDB(str(tmp_path / "acc.db"), Fernet.generate_key().decode())


def test_roundtrip_and_delete(tmp_path):
    db = _db(tmp_path)

    async def go():
        await db.init()
        assert await db.exists(1) is False
        await db.save_ssid(1, "SECRET_SSID")
        assert await db.exists(1) is True
        assert await db.load_ssid(1) == "SECRET_SSID"
        assert await db.updated_at(1) is not None
        await db.delete(1)
        assert await db.exists(1) is False
        assert await db.load_ssid(1) is None

    asyncio.run(go())


def test_ssid_stored_encrypted(tmp_path):
    path = str(tmp_path / "acc.db")
    db = StoreDB(path, Fernet.generate_key().decode())

    async def go():
        await db.init()
        await db.save_ssid(7, "PLAINTEXT_SSID")

    asyncio.run(go())
    raw = sqlite3.connect(path).execute(
        "SELECT ssid_enc FROM accounts WHERE discord_user_id=7").fetchone()[0]
    assert b"PLAINTEXT_SSID" not in raw


def test_save_overwrites(tmp_path):
    db = _db(tmp_path)

    async def go():
        await db.init()
        await db.save_ssid(1, "A")
        await db.save_ssid(1, "B")
        assert await db.load_ssid(1) == "B"

    asyncio.run(go())
