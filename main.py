import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from src.http import new_session
from src import riot_auth, valapi, store
from src.models import TokenSet

_SSID_CACHE = ".cache/ssid.txt"


def get_valorant_token(session) -> str:
    # 캐시된 ssid 있으면 무QR reauth, 없으면 QR 로그인 후 ssid 캐시
    if os.path.exists(_SSID_CACHE):
        ssid = open(_SSID_CACHE).read().strip()
        try:
            return riot_auth.reauth(session, ssid).access_token
        except Exception as e:
            print("reauth 실패, QR로 재로그인:", e)
    qr = riot_auth.login_via_qr(new_session())
    if qr.ssid:
        os.makedirs(".cache", exist_ok=True)
        with open(_SSID_CACHE, "w") as f:
            f.write(qr.ssid)
        return riot_auth.reauth(session, qr.ssid).access_token
    return qr.access_token


def main():
    s = new_session()
    access = get_valorant_token(s)
    t = TokenSet(access_token=access)
    t.entitlements_token = riot_auth.fetch_entitlements(s, access)
    puuid = riot_auth.fetch_puuid(s, access)
    shard = riot_auth.fetch_shard(s, access)
    ver = valapi.client_version(s)
    raw = store.fetch_storefront(s, t, puuid, shard, ver)
    offers, remaining = store.parse_storefront(raw)
    h, m = remaining // 3600, (remaining % 3600) // 60
    print(f"\n오늘의 상점 (갱신까지 {h}시간 {m}분)")
    for i, o in enumerate(offers, 1):
        print(f"{i}. {valapi.resolve(s, o.skin_uuid).name:<26} — {o.cost_vp:>5} VP")


if __name__ == "__main__":
    main()
