import sys
import os
sys.path.insert(0, ".")
from src.http import new_session
from src import riot_auth, valapi, store
from src.models import TokenSet

# 부트스트랩 인증: SSID(권장) 또는 ACCESS_TOKEN 직접 주입
SSID = os.environ.get("SSID")
ACCESS_TOKEN = os.environ.get("ACCESS_TOKEN")

s = new_session()
if ACCESS_TOKEN:
    tokens = TokenSet(access_token=ACCESS_TOKEN)
elif SSID:
    tokens = riot_auth.reauth(s, riot_auth.legacy_cookies(SSID))
else:
    sys.exit("SSID 또는 ACCESS_TOKEN 환경변수 필요")

tokens.entitlements_token = riot_auth.fetch_entitlements(s, tokens.access_token)
puuid = riot_auth.fetch_userinfo(s, tokens.access_token)["sub"]
shard = riot_auth.fetch_shard(s, tokens.access_token, tokens.id_token)
ver = valapi.client_version(s)
print("puuid:", puuid, "shard:", shard, "ver:", ver)
raw = store.fetch_storefront(s, tokens, puuid, shard, ver)
offers, remaining = store.parse_storefront(raw)
for o in offers:
    print(valapi.resolve(s, o.skin_uuid).name, o.cost_vp, "VP")
print("갱신까지(초):", remaining)
