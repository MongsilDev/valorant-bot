import asyncio
import random

import discord
from discord import ui

VALORANT_RED = 0xFF4655
KC_GOLD = 0xE6C34C  # 장식은 킹덤 크레딧(KC=금색 통화)으로 사므로 금색으로 통화 힌트
# 시작 시 client가 VP/KC 애플리케이션 이모지 마크업(`<:vp:id>`)을 채운다. 없으면 텍스트 폴백.
VP_EMOJI = ""
KC_EMOJI = ""


def vp_label() -> str:
    # 런타임에 주입되는 VP_EMOJI를 매 호출 시 참조(없으면 텍스트 폴백).
    return VP_EMOJI or "VP"


def kc_label() -> str:
    return KC_EMOJI or "KC"


def _card(description: str, *, title: str | None = None,
          colour: int | None = None, icon: str = "") -> discord.Embed:
    # 상점 카드 공통 틀: 설명 + (선택)제목/색/썸네일.
    e = discord.Embed(title=title, description=description, colour=colour)
    if icon:
        e.set_thumbnail(url=icon)
    return e


def _compact_card(name: str, icon: str, desc: str, colour: int | None = None) -> discord.Embed:
    # 정사각 아이콘 아이템용 압축 카드: author(작은 원형 아이콘+이름) + 가격 한 줄.
    # 정사각을 우측 썸네일로 두면 이미지가 카드 높이를 지배(실측 108px→78px 절감).
    e = discord.Embed(description=desc, colour=colour)
    e.set_author(name=name, icon_url=icon or None)
    return e


def _discount_line(cur: str, disc: int, base: int, pct: int) -> str:
    return f"{cur} {disc:,} ~~{base:,}~~ (-{pct}%)"


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_header_embed(display_name: str, result, reset_unix: int) -> discord.Embed:
    # 상단 고정: 닉네임 + 잔액. 시각은 보고 있는 상점(구역)의 만료(<t:t>=시각, <t:R>=남음).
    who = result.riot_id or display_name
    time_line = f"<t:{reset_unix}:R> | <t:{reset_unix}:t>\n" if reset_unix else ""  # 남은시간 | 시각
    e = discord.Embed(
        title=who,
        description=f"{time_line}{vp_label()} {result.vp:,}   {kc_label()} {result.kc:,}",
        colour=VALORANT_RED,
    )
    if getattr(result, "card_icon", ""):
        e.set_thumbnail(url=result.card_icon)  # 장착 플레이어 카드 = 발로란트 프로필 사진
    return e


def _daily_embeds(result) -> list:
    out = []
    for sk in result.skins:
        price = f"{vp_label()} {sk.cost_vp:,}" if VP_EMOJI else f"{sk.cost_vp:,} VP"
        out.append(_card(f"**{sk.name}**\n{price}", colour=sk.tier_color, icon=sk.icon))
    return out


def _night_embeds(result) -> list:
    vp = vp_label()  # 야시장도 스킨이라 티어 대표색 적용
    return [_card(f"**{n.name}**\n{_discount_line(vp, n.disc, n.base, n.pct)}",
                  colour=n.tier_color, icon=n.icon) for n in result.night_market]


def _bundle_embeds(b) -> list:
    # 번들 하나(BundleInfo)의 요약 + 구성 아이템 카드.
    vp = vp_label()
    # 티어 없는 상점은 브랜드색 통일. 구성 수는 아이템 카드가 나열되므로 별도 표기 안 함.
    out = [_card(_discount_line(vp, b.disc, b.base, b.pct),
                 title=f"번들 {b.name}", colour=VALORANT_RED, icon=b.icon)]
    # 구성 아이템 상세 — 헤더(1)+요약(1) 포함 embed 10개 한도라 최대 8종 표시.
    for it in b.items[:8]:
        name = it.name + (f" x{it.amount}" if it.amount > 1 else "")  # x2는 묶음 가격
        if it.disc and it.disc < it.base:
            price = _discount_line(vp, it.disc, it.base, it.pct)  # 야시장·요약과 동일 포맷
        else:
            price = f"{vp} {it.base:,}"
        out.append(_compact_card(name, it.icon, price, colour=VALORANT_RED))
    return out


def _accessory_embeds(result) -> list:
    kc = kc_label()
    return [_compact_card(a.name, a.icon, f"{kc} {a.kc:,}", colour=KC_GOLD)
            for a in result.accessory]


# 상점 구역 정의(표 주도): (key, 라벨, result의 아이템 속성, result의 만료 속성, embed 빌더, 항상 노출).
# daily는 아이템이 비어도 항상 버튼 노출, 나머지는 해당 아이템이 있을 때만 추가.
# 번들은 동시 운영 개수가 가변이라 표가 아닌 StoreView에서 동적 섹션("bundle:i")으로 처리.
_SECTIONS = [
    ("daily",     "오늘의 상점", "skins",        "reset_unix",      _daily_embeds,     True),
    ("night",     "야시장",      "night_market", "night_reset",     _night_embeds,     False),
    ("accessory", "장식",        "accessory",    "accessory_reset", _accessory_embeds, False),
]
_SECTION_BY_KEY = {s[0]: s for s in _SECTIONS}


class StoreView(discord.ui.View):
    """버튼으로 상점 구역을 전환. 잔액 헤더는 항상 상단 고정."""

    def __init__(self, display_name: str, result, owner_id: int):
        super().__init__(timeout=600)  # 10분 무동작 시 버튼 만료(재시작 시에도 만료)
        self.display_name = display_name
        self.result = result
        self.owner_id = owner_id  # 명령 실행자만 전환 가능
        self.section = "daily"
        self.message = None  # commands가 전송 후 채움 → on_timeout에서 버튼 비활성화용
        for key, label, items_attr, _reset_attr, _builder, always in _SECTIONS:
            if not (always or getattr(result, items_attr)):
                continue
            btn = discord.ui.Button(label=label, custom_id=key, style=self._style(key))
            btn.callback = self._make_cb(key)
            self.add_item(btn)
        # 번들 버튼(동적): 항상 번들 이름을 라벨로 노출(개수 무관).
        for i, b in enumerate(result.bundles):
            key = f"bundle:{i}"
            btn = discord.ui.Button(label=b.name, custom_id=key, style=self._style(key))
            btn.callback = self._make_cb(key)
            self.add_item(btn)

    def _style(self, key: str) -> discord.ButtonStyle:
        return (discord.ButtonStyle.primary if key == self.section
                else discord.ButtonStyle.secondary)

    def _bundle_at(self, sec: str):
        return self.result.bundles[int(sec.split(":", 1)[1])]

    def _reset_for(self, sec: str) -> int:
        if sec.startswith("bundle:"):
            return self._bundle_at(sec).reset_unix
        return getattr(self.result, _SECTION_BY_KEY[sec][3])

    def embeds(self) -> list:
        header = build_header_embed(self.display_name, self.result, self._reset_for(self.section))
        if self.section.startswith("bundle:"):
            return [header, *_bundle_embeds(self._bundle_at(self.section))]
        builder = _SECTION_BY_KEY[self.section][4]
        return [header, *builder(self.result)]

    async def on_timeout(self):
        # 10분 무동작 만료 시 버튼을 비활성화해 '상호작용 실패' 대신 회색 버튼으로 보이게.
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message(
                "이 상점은 명령을 실행한 사람만 전환할 수 있어요. `/상점`으로 직접 열어보세요.",
                ephemeral=True)
            return False
        return True

    def _make_cb(self, sec: str):
        async def cb(interaction: discord.Interaction):
            self.section = sec
            for item in self.children:
                item.style = self._style(item.custom_id)
            await interaction.response.edit_message(embeds=self.embeds(), view=self)
        return cb


def map_spin_embed(m: dict | None = None) -> discord.Embed:
    # 룰렛 프레임: 제목은 "추첨 중" 고정(연출 인지), 이름과 이미지가 슬롯처럼 돌아감.
    # 무채색으로 돌아가는 느낌, 결과 공개 때 브랜드색 전환.
    e = discord.Embed(title="🎰 추첨 중", colour=0x2F3136)
    if m:
        e.description = f"**{m['name']}**"
        if m.get("icon"):
            e.set_image(url=m["icon"])
    return e


def map_result_embed(m: dict) -> discord.Embed:
    e = discord.Embed(title=f"🎲 {m['name']}", colour=VALORANT_RED)
    if m.get("icon"):
        e.set_image(url=m["icon"])
    return e


class MapRouletteView(discord.ui.View):
    """맵 랜덤 추첨 — 룰렛 연출 후 결과 공개, 다시 뽑기는 누구나 가능."""

    def __init__(self, maps: list):
        super().__init__(timeout=600)
        self.maps = maps
        self.last = None     # 직전 결과 맵 이름 — 재추첨 시 제외
        self.message = None  # commands가 전송 후 채움

    async def spin(self, message):
        # 룰렛: 이름과 이미지를 슬롯처럼 돌리다 결과 공개. 편집 5회/5초 한도 내(4프레임+결과=5회, 0.55s 간격).
        # 재추첨이면 직전 결과는 후보에서 제외(연속 중복 방지).
        pool = [m for m in self.maps if m["name"] != self.last] or self.maps
        for m in random.sample(pool, k=min(4, len(pool))):
            await message.edit(embed=map_spin_embed(m), view=None)  # 연출 중 버튼 숨김(연타 방지)
            await asyncio.sleep(0.55)
        pick = random.choice(pool)
        self.last = pick["name"]
        await message.edit(embed=map_result_embed(pick), view=self)

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass

    @discord.ui.button(label="다시 뽑기", emoji="🎲", style=discord.ButtonStyle.secondary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        await self.spin(interaction.message)


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔한 뒤 승인하세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view
