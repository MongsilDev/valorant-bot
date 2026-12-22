"""/상점 파이프라인 단계별 실측: 실제 코드 경로를 타이머로 감싸 2회 실행."""
import json
import os
import sqlite3
import sys
import time
from collections import defaultdict

sys.path.insert(0, ".")
from cryptography.fernet import Fernet

from src import riot_auth, store, valapi
from bot import session as sess

T = defaultdict(float)
C = defaultdict(int)


def wrap(mod, name):
    orig = getattr(mod, name)

    def f(*a, **k):
        t0 = time.perf_counter()
        try:
            return orig(*a, **k)
        finally:
            d = time.perf_counter() - t0
            T[name] += d
            C[name] += 1
    setattr(mod, name, f)
    return orig


for m, names in ((riot_auth, ["reauth", "fetch_userinfo", "fetch_entitlements", "fetch_shard"]),
                 (store, ["fetch_storefront", "fetch_wallet", "fetch_loadout_identity"]),
                 (valapi, ["client_version", "resolve", "resolve_item", "resolve_bundle", "tier_color"])):
    for n in names:
        wrap(m, n)

for line in open(".env"):
    if "=" in line and not line.strip().startswith("#"):
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())

f = Fernet(os.environ["FERNET_KEY"].encode())
con = sqlite3.connect("data/accounts.db")
row = con.execute("SELECT ssid_enc FROM accounts LIMIT 1").fetchone()
con.close()
cookies = json.loads(f.decrypt(row[0]).decode())

for run in (1, 2):
    T.clear()
    C.clear()
    t0 = time.perf_counter()
    result = sess._fetch_store_sync(cookies)
    total = time.perf_counter() - t0
    cookies = result.cookies or cookies
    print(f"\n===== RUN {run}: 총 {total:.2f}s "
          f"(스킨 {len(result.skins)}, 번들 {len(result.bundles)}, 장식 {len(result.accessory)})")
    for n, v in sorted(T.items(), key=lambda x: -x[1]):
        print(f"  {n:<22} {v:6.2f}s  x{C[n]}")
