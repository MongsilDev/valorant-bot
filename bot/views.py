import discord
from discord import ui

VALORANT_RED = 0xFF4655
KC_GOLD = 0xE6C34C  # 장식은 킹덤 크레딧(KC=금색 통화)으로 사므로 금색으로 통화 힌트
# 시작 시 client가 VP/KC 애플리케이션 이모지 마크업(`<:vp:id>`)을 채운다. 없으면 텍스트 폴백.
VP_EMOJI = ""
KC_EMOJI = ""


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


def build_header_embed(display_name: str, result, reset_unix: int) -> discord.Embed:
    # 상단 고정: 닉네임 + 잔액. 시각은 보고 있는 상점(구역)의 만료(<t:t>=시각, <t:R>=남음).
    who = result.riot_id or display_name
    vp = VP_EMOJI or "VP"
    kc = KC_EMOJI or "KC"
    time_line = f"<t:{reset_unix}:R> | <t:{reset_unix}:t>\n" if reset_unix else ""  # 남은시간 | 시각
    return discord.Embed(
        title=who,
        description=f"{time_line}{vp} {result.vp:,}   {kc} {result.kc:,}",
        colour=VALORANT_RED,
    )


def _daily_embeds(result) -> list:
    vp = VP_EMOJI or "VP"
    out = []
    for sk in result.skins:
        price = f"{vp} {sk.cost_vp:,}" if VP_EMOJI else f"{sk.cost_vp:,} VP"
        e = discord.Embed(description=f"**{sk.name}**\n{price}")
        if sk.tier_color is not None:
            e.colour = sk.tier_color
        if sk.icon:
            e.set_thumbnail(url=sk.icon)
        out.append(e)
    return out


def _night_embeds(result) -> list:
    vp = VP_EMOJI or "VP"
    out = []
    for n in result.night_market:
        e = discord.Embed(
            description=f"**{n.name}**\n{vp} {n.disc:,} ~~{n.base:,}~~ (-{n.pct}%)")
        if n.tier_color is not None:
            e.colour = n.tier_color   # 야시장도 스킨이라 티어 대표색 적용
        if n.icon:
            e.set_thumbnail(url=n.icon)
        out.append(e)
    return out


def _bundle_embeds(result) -> list:
    b = result.bundle
    vp = VP_EMOJI or "VP"
    e = discord.Embed(
        title=f"번들 {b.name}",
        description=f"{vp} {b.disc:,} ~~{b.base:,}~~ (-{b.pct}%)\n{b.count}종 구성",
        colour=VALORANT_RED)  # 티어 없는 상점은 브랜드색 통일
    if b.icon:
        e.set_thumbnail(url=b.icon)
    return [e]


def _accessory_embeds(result) -> list:
    kc = KC_EMOJI or "KC"
    out = []
    for a in result.accessory:
        e = discord.Embed(description=f"**{a.name}**\n{kc} {a.kc:,}", colour=KC_GOLD)
        if a.icon:
            e.set_thumbnail(url=a.icon)
        out.append(e)
    return out


class StoreView(discord.ui.View):
    """버튼으로 상점 구역을 전환. 잔액 헤더는 항상 상단 고정."""

    def __init__(self, display_name: str, result, owner_id: int):
        super().__init__(timeout=600)  # 10분 무동작 시 버튼 만료(재시작 시에도 만료)
        self.display_name = display_name
        self.result = result
        self.owner_id = owner_id  # 명령 실행자만 전환 가능
        self.section = "daily"
        self.message = None  # commands가 전송 후 채움 → on_timeout에서 버튼 비활성화용
        sections = [("오늘의 상점", "daily")]
        if result.night_market:
            sections.append(("야시장", "night"))
        if result.accessory:
            sections.append(("장식", "accessory"))
        if result.bundle:
            sections.append(("번들", "bundle"))
        for label, sec in sections:
            btn = discord.ui.Button(
                label=label, custom_id=sec,
                style=discord.ButtonStyle.primary if sec == "daily" else discord.ButtonStyle.secondary)
            btn.callback = self._make_cb(sec)
            self.add_item(btn)

    def _reset_for(self, sec: str) -> int:
        return {"night": self.result.night_reset, "bundle": self.result.bundle_reset,
                "accessory": self.result.accessory_reset}.get(sec, self.result.reset_unix)

    def embeds(self) -> list:
        header = build_header_embed(self.display_name, self.result, self._reset_for(self.section))
        if self.section == "night":
            return [header] + _night_embeds(self.result)
        if self.section == "bundle":
            return [header] + _bundle_embeds(self.result)
        if self.section == "accessory":
            return [header] + _accessory_embeds(self.result)
        return [header] + _daily_embeds(self.result)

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
                item.style = (discord.ButtonStyle.primary if item.custom_id == sec
                              else discord.ButtonStyle.secondary)
            await interaction.response.edit_message(embeds=self.embeds(), view=self)
        return cb


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔한 뒤 승인하세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view
