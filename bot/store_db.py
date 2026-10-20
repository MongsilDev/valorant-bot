import json
import os
import time

import aiosqlite
from cryptography.fernet import Fernet

from src import riot_auth


class StoreDB:
    """discord_user_id별 Fernet 암호화된 인증 쿠키 저장.

    값은 [{name,value,domain}] JSON. ssid 단독 문자열이 든 행도 읽히며,
    다음 저장 때 JSON으로 승격된다.
    """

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
            async with db.execute("PRAGMA table_info(accounts)") as cur:
                cols = {row[1] for row in await cur.fetchall()}
            for col in ("puuid", "riot_id", "shard"):
                if col not in cols:
                    await db.execute(f"ALTER TABLE accounts ADD COLUMN {col} TEXT")
            await db.commit()
        os.chmod(self._path, 0o600)

    def _enc(self, cookies: list) -> bytes:
        return self._fernet.encrypt(json.dumps(cookies).encode())

    async def save_cookies(self, uid: int, cookies: list):
        """새 로그인 저장. 다른 계정일 수 있어 identity 초기화."""
        enc = self._enc(cookies)
        ts = time.strftime("%Y-%m-%d")
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "INSERT INTO accounts(discord_user_id, ssid_enc, updated_at) "
                "VALUES(?,?,?) ON CONFLICT(discord_user_id) DO UPDATE SET "
                "ssid_enc=excluded.ssid_enc, updated_at=excluded.updated_at, "
                "puuid=NULL, riot_id=NULL, shard=NULL",
                (uid, enc, ts))
            await db.commit()

    async def refresh_cookies(self, uid: int, cookies: list, ref: bytes):
        """읽었을 때의 암호문(ref)과 아직 일치할 때만 갱신하는 CAS.

        조회가 수십 초 걸리는 사이 사용자가 로그아웃하거나 다른 계정으로
        재로그인할 수 있어, 무조건 UPDATE하면 그 결과를 덮어쓴다.
        """
        if not cookies:
            return
        enc = self._enc(cookies)
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "UPDATE accounts SET ssid_enc=? WHERE discord_user_id=? AND ssid_enc=?",
                (enc, uid, ref))
            await db.commit()

    async def load_cookies(self, uid: int) -> tuple:
        """(쿠키, 원본 암호문) 반환. 암호문은 refresh_cookies의 CAS 기준값. 미연동은 (None, None)."""
        async with aiosqlite.connect(self._path) as db:
            async with db.execute(
                    "SELECT ssid_enc FROM accounts WHERE discord_user_id=?", (uid,)) as cur:
                row = await cur.fetchone()
        if not row:
            return None, None
        raw = self._fernet.decrypt(row[0]).decode()
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, list):
            data = riot_auth.legacy_cookies(raw)
        return data, row[0]

    async def save_identity(self, uid: int, puuid: str, riot_id: str, shard: str):
        """본인 조회/로그인 성공 시 백필과 멘션 대상 shard 교정. puuid 없으면 무시(불완전 데이터로 덮어쓰지 않는다)."""
        if not puuid:
            return
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "UPDATE accounts SET puuid=?, riot_id=?, shard=? WHERE discord_user_id=?",
                (puuid, riot_id, shard, uid))
            await db.commit()

    async def identity(self, uid: int) -> tuple | None:
        """(puuid, riot_id, shard). 미연동이거나 백필 전(puuid 없음)이면 None."""
        async with aiosqlite.connect(self._path) as db:
            async with db.execute(
                    "SELECT puuid, riot_id, shard FROM accounts WHERE discord_user_id=?",
                    (uid,)) as cur:
                row = await cur.fetchone()
        if not row or not row[0]:
            return None
        return (row[0], row[1] or "", row[2] or "")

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
