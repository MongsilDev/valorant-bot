import json
import os
import time

import aiosqlite
from cryptography.fernet import Fernet


class StoreDB:
    """discord_user_id → Fernet 암호화된 인증 쿠키 저장.

    값은 [{name,value,domain}] JSON. 과거 형식(ssid 단독 문자열) 행도 읽을 수 있고,
    다음 저장 때 새 형식으로 자연 승격된다. (컬럼명 ssid_enc는 마이그레이션 회피용 유지)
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
            await db.commit()

    async def save_cookies(self, uid: int, cookies: list):
        enc = self._fernet.encrypt(json.dumps(cookies).encode())
        ts = time.strftime("%Y-%m-%d")
        async with aiosqlite.connect(self._path) as db:
            await db.execute(
                "INSERT INTO accounts(discord_user_id, ssid_enc, updated_at) "
                "VALUES(?,?,?) ON CONFLICT(discord_user_id) DO UPDATE SET "
                "ssid_enc=excluded.ssid_enc, updated_at=excluded.updated_at",
                (uid, enc, ts))
            await db.commit()

    async def refresh_cookies(self, uid: int, cookies: list, ref: bytes):
        """회전된 쿠키 재저장. 읽었을 때의 암호문(ref)과 아직 일치할 때만 갱신(CAS) —
        연동일(updated_at)을 보존하고, 조회 도중의 로그아웃·재로그인 결과를 덮어쓰지 않는다."""
        enc = self._fernet.encrypt(json.dumps(cookies).encode())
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
            return raw, row[0]  # 레거시: ssid 단독 문자열
        return (data if isinstance(data, list) else raw), row[0]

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
