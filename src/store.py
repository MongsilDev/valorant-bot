import base64
import json

from src.models import Offer, NightOffer, BundleData, BundleItem, AccessoryItem, TokenSet

VP_UUID = "85ad13f7-3d1b-5128-9eb2-7cd8ee0b5741"  # 발로란트 포인트
KC_UUID = "85ca954a-41f2-ce94-9b45-8ca3dd39a00d"  # 킹덤 크레딧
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


def parse_night_market(data: dict):
    """야시장(BonusStore). 활성 시 (list[NightOffer], 남은초), 비활성 시 None.
    Rewards가 비어있는 이상 offer는 건너뛴다(전체 파싱 실패 방지)."""
    bs = data.get("BonusStore")
    if not bs or not bs.get("BonusStoreOffers"):
        return None
    out = []
    for o in bs["BonusStoreOffers"]:
        rewards = (o.get("Offer") or {}).get("Rewards") or []
        if not rewards:
            continue
        out.append(NightOffer(
            skin_uuid=rewards[0]["ItemID"],
            base=o["Offer"]["Cost"].get(VP_UUID, 0),
            disc=o["DiscountCosts"].get(VP_UUID, 0),
            pct=o.get("DiscountPercent", 0),
        ))
    return out, bs.get("BonusStoreRemainingDurationInSeconds", 0)


def parse_bundles(data: dict) -> list[BundleData]:
    """번들(FeaturedBundle) 목록. 동시 운영 번들 여러 개(Bundles[]) 지원, 레거시 단수 Bundle 폴백."""
    fb = data.get("FeaturedBundle")
    if not fb:
        return []
    raw_bundles = fb.get("Bundles") or ([fb["Bundle"]] if fb.get("Bundle") else [])
    return [b for b in (_parse_one_bundle(rb) for rb in raw_bundles if rb) if b]


def _parse_one_bundle(b: dict) -> BundleData | None:
    """번들 하나. 데이터에셋ID + 총 원가/할인가/할인율/구성수 + 구성 아이템 상세."""
    if not b.get("DataAssetID"):
        return None
    # 구성 아이템 상세: Items[].Item.{ItemTypeID,ItemID,Amount} + 개별 원가/할인가.
    items = []
    for it in (b.get("Items") or []):
        ref = (it.get("Item") or {}) if isinstance(it, dict) else {}
        if not ref.get("ItemID"):
            continue
        items.append(BundleItem(
            type_id=ref.get("ItemTypeID") or "",
            item_id=ref["ItemID"],
            amount=ref.get("Amount") or 1,
            base=int(it.get("BasePrice") or 0),
            disc=int(it.get("DiscountedPrice") or 0),
            pct=int((it.get("DiscountPercent") or 0) * 100),
        ))
    # 필드가 JSON null로 올 수 있음(레거시 단수 Bundle) → `or` 로 None·부재 모두 방어.
    return BundleData(
        data_asset_id=b["DataAssetID"],
        base=int((b.get("TotalBaseCost") or {}).get(VP_UUID, 0)),
        disc=int((b.get("TotalDiscountedCost") or {}).get(VP_UUID, 0)),
        pct=int((b.get("TotalDiscountPercent") or 0) * 100),
        count=len(b.get("Items") or []),
        remaining=b.get("DurationRemainingInSeconds") or 0,
        items=items,
    )


def parse_accessory(data: dict):
    """장식(AccessoryStore). (list[AccessoryItem], 남은초).
    Rewards가 비어있는 이상 offer는 건너뛴다."""
    ac = data.get("AccessoryStore")
    if not ac:
        return [], 0
    out = []
    for o in ac.get("AccessoryStoreOffers", []):
        rewards = (o.get("Offer") or {}).get("Rewards") or []
        if not rewards:
            continue
        rw = rewards[0]
        cost = list(o["Offer"].get("Cost", {}).values())
        out.append(AccessoryItem(
            type_id=rw["ItemTypeID"],
            item_id=rw["ItemID"],
            kc=cost[0] if cost else 0,
        ))
    return out, ac.get("AccessoryStoreRemainingDurationInSeconds", 0)


def fetch_player_card_id(session, tokens: TokenSet, puuid: str, shard: str,
                         client_version: str) -> str:
    """장착 플레이어 카드 UUID (발로란트 프로필 사진). 없으면 ""."""
    headers = {
        "Authorization": f"Bearer {tokens.access_token}",
        "X-Riot-Entitlements-JWT": tokens.entitlements_token,
        "X-Riot-ClientPlatform": _PLATFORM,
        "X-Riot-ClientVersion": client_version,
    }
    r = session.get(
        f"https://pd.{shard}.a.pvp.net/personalization/v2/players/{puuid}/playerloadout",
        headers=headers)
    r.raise_for_status()
    return (r.json().get("Identity") or {}).get("PlayerCardID") or ""


def fetch_wallet(session, tokens: TokenSet, puuid: str, shard: str, client_version: str) -> dict:
    """지갑 잔액: VP / KC."""
    headers = {
        "Authorization": f"Bearer {tokens.access_token}",
        "X-Riot-Entitlements-JWT": tokens.entitlements_token,
        "X-Riot-ClientPlatform": _PLATFORM,
        "X-Riot-ClientVersion": client_version,
    }
    r = session.get(f"https://pd.{shard}.a.pvp.net/store/v1/wallet/{puuid}", headers=headers)
    r.raise_for_status()
    bal = r.json().get("Balances", {})
    return {"vp": bal.get(VP_UUID, 0), "kc": bal.get(KC_UUID, 0)}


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
