import asyncio
import os
import sqlite3
import stat

from cryptography.fernet import Fernet

from bot.store_db import StoreDB

_CK = [{"name": "ssid", "value": "SECRET_SSID", "domain": "auth.riotgames.com"},
       {"name": "tdid", "value": "TD", "domain": "auth.riotgames.com"}]


def _db(tmp_path):
    return StoreDB(str(tmp_path / "acc.db"), Fernet.generate_key().decode())


def test_roundtrip_and_delete(tmp_path):
    db = _db(tmp_path)

    async def go():
        await db.init()
        assert await db.exists(1) is False
        await db.save_cookies(1, _CK)
        assert await db.exists(1) is True
        cookies, ref = await db.load_cookies(1)
        assert cookies == _CK and ref is not None
        assert await db.updated_at(1) is not None
        await db.delete(1)
        assert await db.exists(1) is False
        assert await db.load_cookies(1) == (None, None)

    asyncio.run(go())


def test_cookies_stored_encrypted(tmp_path):
    path = str(tmp_path / "acc.db")
    db = StoreDB(path, Fernet.generate_key().decode())

    async def go():
        await db.init()
        await db.save_cookies(7, _CK)

    asyncio.run(go())
    raw = sqlite3.connect(path).execute(
        "SELECT ssid_enc FROM accounts WHERE discord_user_id=7").fetchone()[0]
    assert b"SECRET_SSID" not in raw


def test_init_restricts_file_mode(tmp_path):
    path = str(tmp_path / "acc.db")
    db = StoreDB(path, Fernet.generate_key().decode())
    asyncio.run(db.init())
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_save_overwrites(tmp_path):
    db = _db(tmp_path)

    async def go():
        await db.init()
        await db.save_cookies(1, [{"name": "ssid", "value": "A", "domain": "d"}])
        await db.save_cookies(1, [{"name": "ssid", "value": "B", "domain": "d"}])
        cookies, _ = await db.load_cookies(1)
        assert cookies[0]["value"] == "B"

    asyncio.run(go())


def test_legacy_ssid_row_is_promoted_on_read(tmp_path):
    # 과거 형식(ssid 단독 문자열) 행은 읽는 즉시 쿠키 목록으로 승격된다.
    path = str(tmp_path / "acc.db")
    key = Fernet.generate_key().decode()
    db = StoreDB(path, key)

    async def go():
        await db.init()

    asyncio.run(go())
    legacy = Fernet(key.encode()).encrypt(b"LEGACY_SSID")
    conn = sqlite3.connect(path)
    conn.execute("INSERT INTO accounts(discord_user_id, ssid_enc, updated_at) "
                 "VALUES(?,?,?)", (5, legacy, "2026-07-24"))
    conn.commit()

    async def check():
        cookies, ref = await db.load_cookies(5)
        assert cookies == [{"name": "ssid", "value": "LEGACY_SSID",
                            "domain": "auth.riotgames.com"}]
        assert ref == legacy

    asyncio.run(check())


def test_identity_roundtrip(tmp_path):
    db = _db(tmp_path)

    async def go():
        await db.init()
        await db.save_cookies(1, _CK)
        assert await db.identity(1) is None  # 백필 전
        await db.save_identity(1, "puuid-1", "몽실#KR1", "kr")
        assert await db.identity(1) == ("puuid-1", "몽실#KR1", "kr")
        assert await db.identity(2) is None  # 미연동
        await db.save_identity(1, "", "x", "x")  # puuid 없는 저장은 무시
        assert await db.identity(1) == ("puuid-1", "몽실#KR1", "kr")
        await db.save_cookies(1, _CK)  # 재로그인은 다른 계정일 수 있어 identity 초기화
        assert await db.identity(1) is None

    asyncio.run(go())


def test_identity_migration_old_schema(tmp_path):
    # 구 스키마 DB에 init()을 다시 실행해도 컬럼이 추가되고 기존 행이 유지된다.
    path = str(tmp_path / "old.db")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE accounts(discord_user_id INTEGER PRIMARY KEY, "
                 "ssid_enc BLOB NOT NULL, updated_at TEXT NOT NULL)")
    conn.execute("INSERT INTO accounts VALUES(7, x'00', '2026-01-01')")
    conn.commit()
    conn.close()
    db = StoreDB(path, Fernet.generate_key().decode())

    async def go():
        await db.init()
        assert await db.identity(7) is None
        await db.save_identity(7, "p", "n#t", "ap")
        assert await db.identity(7) == ("p", "n#t", "ap")
        assert await db.updated_at(7) == "2026-01-01"

    asyncio.run(go())


def test_refresh_cas_keeps_updated_at_and_never_resurrects(tmp_path):
    # refresh는 (1) 연동일 보존 (2) 읽은 뒤 바뀐 행(재로그인) 미덮어씀 (3) 없는 행(로그아웃) 재생성 없음.
    path = str(tmp_path / "acc.db")
    db = StoreDB(path, Fernet.generate_key().decode())

    async def go():
        await db.init()
        await db.save_cookies(1, _CK)

    asyncio.run(go())
    conn = sqlite3.connect(path)
    conn.execute("UPDATE accounts SET updated_at='2020-01-01' WHERE discord_user_id=1")
    conn.commit()

    async def check():
        _, ref = await db.load_cookies(1)
        new = [{"name": "ssid", "value": "ROT", "domain": "d"}]
        await db.refresh_cookies(1, new, ref)
        cookies, ref2 = await db.load_cookies(1)
        assert cookies[0]["value"] == "ROT"
        assert await db.updated_at(1) == "2020-01-01"  # 연동일 보존
        await db.save_cookies(1, _CK)  # 조회 도중 재로그인이 먼저 저장된 상황
        await db.refresh_cookies(1, new, ref2)  # ref2는 이제 낡은 기준값이라 no-op
        assert (await db.load_cookies(1))[0] == _CK
        await db.refresh_cookies(99, new, ref2)  # 미연동 uid는 행 재생성 없음
        assert await db.exists(99) is False

    asyncio.run(check())


def test_identity_not_saved_over_another_account(tmp_path):
    # 조회 도중 재로그인 시 먼저 시작한 조회 결과를 새 계정에 저장 금지
    db = _db(tmp_path)

    async def go():
        await db.init()
        await db.save_cookies(1, _CK)
        _, old = await db.load_cookies(1)
        await db.save_cookies(1, _CK)
        await db.save_identity(1, "old", "옛#KR1", "kr", old)
        assert await db.identity(1) is None
        _, ref = await db.load_cookies(1)
        await db.save_identity(1, "new", "새#KR1", "kr", ref)
        await db.fix_shard(1, "old", "ap")
        assert await db.identity(1) == ("new", "새#KR1", "kr")
        await db.fix_shard(1, "new", "ap")
        assert await db.identity(1) == ("new", "새#KR1", "ap")

    asyncio.run(go())


def test_undecryptable_row_reads_as_no_cookies(tmp_path):
    async def go():
        await _db(tmp_path).init()
        await _db(tmp_path).save_cookies(1, _CK)
        other = _db(tmp_path)  # 다른 키
        cookies, ref = await other.load_cookies(1)
        assert cookies == [] and ref
        await other.save_cookies(1, _CK)
        assert (await other.load_cookies(1))[0] == _CK

    asyncio.run(go())
