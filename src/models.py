from pydantic import BaseModel


class TokenSet(BaseModel):
    access_token: str
    entitlements_token: str = ""
    ssid: str = ""


class Offer(BaseModel):
    skin_uuid: str   # weapon skin level UUID
    cost_vp: int


class SkinMeta(BaseModel):
    uuid: str
    name: str
    icon: str
