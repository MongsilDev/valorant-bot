import base64
import json

from src.models import Offer, TokenSet

VP_UUID = "85ad13f7-3d1b-5128-9eb2-7cd8ee0b5741"
_PLATFORM = base64.b64encode(json.dumps({
    "platformType": "PC", "platformOS": "Windows",
    "platformOSVersion": "10.0.19042.1.256.64bit", "platformChipset": "Unknown",
}).encode()).decode()


def parse_storefront(data: dict) -> tuple[list[Offer], int]:
    layout = data["SkinsPanelLayout"]
    ids = layout["SingleItemOffers"]
    cost_by_id = {}
    for so in layout.get("SingleItemStoreOffers", []):
        cost_by_id[so["OfferID"]] = so["Cost"].get(VP_UUID, 0)
    offers = [Offer(skin_uuid=i, cost_vp=cost_by_id.get(i, 0)) for i in ids]
    remaining = layout["SingleItemOffersRemainingDurationInSeconds"]
    return offers, remaining


def fetch_storefront(session, tokens: TokenSet, puuid: str, shard: str, client_version: str) -> dict:
    url = f"https://pd.{shard}.a.pvp.net/store/v2/storefront/{puuid}"
    headers = {
        "Authorization": f"Bearer {tokens.access_token}",
        "X-Riot-Entitlements-JWT": tokens.entitlements_token,
        "X-Riot-ClientPlatform": _PLATFORM,
        "X-Riot-ClientVersion": client_version,
    }
    r = session.get(url, headers=headers)
    if r.status_code == 404:  # v2 미지원 shard → v3 POST 폴백
        url3 = f"https://pd.{shard}.a.pvp.net/store/v3/storefront/{puuid}"
        r = session.post(url3, headers=headers, json={})
    r.raise_for_status()
    return r.json()
