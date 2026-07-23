import os
import time

import aiosqlite
from cryptography.fernet import Fernet


class StoreDB:
    """discord_user_id → Fernet 암호화된 ssid 저장."""

    def __init__(self, path: str, key: str):
        self._path = path
        self._fernet = Fernet(key.encode() if isinstance(key, str) else key)

    async def init(self):
        os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "CREATE TABLE IF NOT EXISTS accounts("
                "discord_user_id INTEGER PRIMARY KEY, "
                "ssid_enc BLOB NOT NULL, updated_at TEXT NOT NULL)")
            await db.commit()

    async def save_ssid(self, uid: int, ssid: str):
        enc = self._fernet.encrypt(ssid.encode())
        ts = time.strftime("%Y-%m-%d")
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "INSERT INTO accounts(discord_user_id, ssid_enc, updated_at) "
                "VALUES(?,?,?) ON CONFLICT(discord_user_id) DO UPDATE SET "
                "ssid_enc=excluded.ssid_enc, updated_at=excluded.updated_at",
                (uid, enc, ts))
            await db.commit()

    async def load_ssid(self, uid: int) -> str | None:
        async with aiosqlite.connect(self._path) as db:
            async with db.execute(
                    "SELECT ssid_enc FROM accounts WHERE discord_user_id=?", (uid,)) as cur:
                row = await cur.fetchone()
        return self._fernet.decrypt(row[0]).decode() if row else None

    async def delete(self, uid: int):
        async with aiosqlite.connect(self._path) as db:
            await db.execute("DELETE FROM accounts WHERE discord_user_id=?", (uid,))
            await db.commit()

    async def exists(self, uid: int) -> bool:
        async with aiosqlite.connect(self._path) as db:
            async with db.execute(
                    "SELECT 1 FROM accounts WHERE discord_user_id=?", (uid,)) as cur:
                return await cur.fetchone() is not None

    async def updated_at(self, uid: int) -> str | None:
        async with aiosqlite.connect(self._path) as db:
            async with db.execute(
                    "SELECT updated_at FROM accounts WHERE discord_user_id=?", (uid,)) as cur:
                row = await cur.fetchone()
        return row[0] if row else None
