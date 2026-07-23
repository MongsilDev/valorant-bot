import sys
import os
sys.path.insert(0, ".")
from src.http import new_session
from src import riot_auth, valapi, store

COUNTRY = os.environ.get("COUNTRY", "ko-KR")
POLL_TIMEOUT = int(os.environ.get("POLL_TIMEOUT", "180"))

# 1) QR 로그인 (qr_url을 .cache/qr_url.txt에 먼저 기록 후 폴링)
s = new_session()
print("QR 로그인 세션 생성 중...", flush=True)
tokens = riot_auth.login_via_qr(s, COUNTRY, qr_url_file=".cache/qr_url.txt", timeout=POLL_TIMEOUT)
print("승인 완료. ssid:", "있음" if tokens.ssid else "없음", flush=True)

# 2) storefront용 valorant 토큰: ssid 있으면 검증된 reauth, 없으면 riot-client 토큰 직접
ss = new_session()
if tokens.ssid:
    val = riot_auth.reauth(ss, tokens.ssid)
    access = val.access_token
    with open(".cache/ssid.txt", "w") as f:
        f.write(tokens.ssid)
    print("ssid 캐시 저장(.cache/ssid.txt) — 다음부턴 무QR 재인증", flush=True)
else:
    access = tokens.access_token

# 3) 다운스트림
from src.models import TokenSet
t = TokenSet(access_token=access)
t.entitlements_token = riot_auth.fetch_entitlements(ss, access)
puuid = riot_auth.fetch_puuid(ss, access)
shard = riot_auth.fetch_shard(ss, access)
ver = valapi.client_version(ss)
print("puuid:", puuid, "shard:", shard, "ver:", ver, flush=True)
raw = store.fetch_storefront(ss, t, puuid, shard, ver)
offers, remaining = store.parse_storefront(raw)
h, m = remaining // 3600, (remaining % 3600) // 60
print(f"\n오늘의 상점 (갱신까지 {h}시간 {m}분)")
for i, o in enumerate(offers, 1):
    print(f"{i}. {valapi.resolve(ss, o.skin_uuid).name:<26} — {o.cost_vp:>5} VP")
