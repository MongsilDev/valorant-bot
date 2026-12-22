from pydantic import BaseModel, Field


class TokenSet(BaseModel):
    # repr 제외: 로그나 예외 메시지에 토큰과 쿠키가 남지 않게
    access_token: str = Field(repr=False)
    entitlements_token: str = Field("", repr=False)
    id_token: str = Field("", repr=False)     # reauth 시 발급, shard 도출용 PAS 조회에 필요
    cookies: list = Field([], repr=False)     # 인증 쿠키 전체({name,value,domain}), ssid 단독보다 재인증 수명이 길다


class Offer(BaseModel):
    skin_uuid: str   # weapon skin level UUID
    cost_vp: int | None  # None=응답에 가격 없음


class NightOffer(BaseModel):
    skin_uuid: str   # 야시장 스킨 레벨 UUID
    base: int        # 원가(VP)
    disc: int        # 할인가(VP)
    pct: int         # 할인율(%)


class BundleItem(BaseModel):
    type_id: str
    item_id: str
    amount: int      # 수량
    base: int        # 개별 원가(VP)
    disc: int        # 개별 할인가(VP)
    pct: int = 0     # 개별 할인율(%)


class BundleData(BaseModel):
    data_asset_id: str
    base: int        # 총 원가(VP)
    disc: int        # 총 할인가(VP)
    pct: int         # 할인율(%)
    remaining: int   # 만료까지 남은 초
    items: list[BundleItem] = []


class AccessoryItem(BaseModel):
    type_id: str
    item_id: str
    kc: int          # 가격(킹덤 크레딧)


class SkinMeta(BaseModel):
    uuid: str
    name: str
    icon: str
