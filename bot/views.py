import asyncio
import random

import discord
from discord import ui

from bot import teams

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
    if result.card_icon:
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
    summary = _discount_line(vp, b.disc, b.base, b.pct)
    if b.more:
        summary += f"\n외 {b.more}종"  # 표시 상한 초과분이 있음을 알림
    out = [_card(summary, title=f"번들 {b.name}", colour=VALORANT_RED, icon=b.icon)]
    # 구성 아이템 상세 — session이 표시 상한(8종)까지만 담아줌. 헤더(1)+요약(1)+8 = embed 10 한도.
    for it in b.items:
        name = it.name + (f" x{it.amount}" if it.amount > 1 else "")  # x2는 묶음 가격
        if it.disc < it.base:
            # disc=0(100% 할인·증정)도 할인 라인으로 — falsy 취급 금지.
            price = _discount_line(vp, it.disc, it.base, it.pct)  # 야시장·요약과 동일 포맷
        else:
            price = f"{vp} {(it.base or it.disc):,}"  # base 누락 데이터는 disc라도 표시
        out.append(_compact_card(name, it.icon, price, colour=VALORANT_RED))
    return out


def _accessory_embeds(result) -> list:
    kc = kc_label()
    return [_compact_card(a.name, a.icon, f"{kc} {a.kc:,}", colour=KC_GOLD)
            for a in result.accessory]


# 상점 구역 정의(표 주도): (key, 라벨, result의 아이템 속성, result의 만료 속성, embed 빌더, 항상 노출).
# daily는 아이템이 비어도 항상 버튼 노출, 나머지는 해당 아이템이 있을 때만 추가.
# 번들은 동시 운영 개수가 가변이라 StoreView.__init__에서 같은 형태의 섹션으로 동적 등록된다.
_SECTIONS = [
    ("daily",     "오늘의 상점", "skins",        "reset_unix",      _daily_embeds,     True),
    ("night",     "야시장",      "night_market", "night_reset",     _night_embeds,     False),
    ("accessory", "장식",        "accessory",    "accessory_reset", _accessory_embeds, False),
]

_VIEW_TIMEOUT = 600  # 10분 무동작 시 버튼 만료(재시작 시에도 만료)


class _ExpiringView(discord.ui.View):
    """만료 시 버튼을 비활성화하는 공통 베이스. message는 전송 후 호출부가 채운다."""

    def __init__(self):
        super().__init__(timeout=_VIEW_TIMEOUT)
        self.message = None

    async def on_timeout(self):
        # 만료 후 클릭 시 '상호작용 실패' 대신 회색 버튼으로 보이게.
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except Exception:
                pass


class StoreView(_ExpiringView):
    """버튼으로 상점 구역을 전환. 잔액 헤더는 항상 상단 고정."""

    def __init__(self, display_name: str, result, owner_id: int):
        super().__init__()
        self.display_name = display_name
        self.result = result
        self.owner_id = owner_id  # 명령 실행자만 전환 가능
        self.section = "daily"
        # 섹션 = (만료 unix 게터, embed 빌더 썽크). 정적·번들 모두 같은 형태로 등록해 분기 없앰.
        self._sections = {}

        def _add(key, label, reset_fn, builder):
            self._sections[key] = (reset_fn, builder)
            btn = discord.ui.Button(label=label, custom_id=key, style=self._style(key))
            btn.callback = self._make_cb(key)
            self.add_item(btn)

        for key, label, items_attr, reset_attr, builder, always in _SECTIONS:
            if not (always or getattr(result, items_attr)):
                continue
            _add(key, label,
                 lambda ra=reset_attr: getattr(self.result, ra),
                 lambda bd=builder: bd(self.result))
        for i, b in enumerate(result.bundles):
            # 번들 버튼은 항상 번들 이름을 라벨로 노출(개수 무관).
            _add(f"bundle:{i}", b.name,
                 lambda b=b: b.reset_unix,
                 lambda b=b: _bundle_embeds(b))

    def _style(self, key: str) -> discord.ButtonStyle:
        return (discord.ButtonStyle.primary if key == self.section
                else discord.ButtonStyle.secondary)

    def _reset_for(self, sec: str) -> int:
        return self._sections[sec][0]()

    def embeds(self) -> list:
        header = build_header_embed(self.display_name, self.result, self._reset_for(self.section))
        return [header, *self._sections[self.section][1]()]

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


# 룰렛 연출 예산: 프레임 수 + 결과 1회 = 편집 5회가 채널 편집 한도(5회/5초) 안이어야 함.
_SPIN_FRAMES = 4
_SPIN_INTERVAL = 0.55
_SPIN_GREY = 0x2F3136  # 연출 중 무채색 — 결과 공개 때 브랜드색 전환


def map_spin_embed(m: dict | None = None) -> discord.Embed:
    # 룰렛 프레임: 제목은 "추첨 중" 고정(연출 인지), 이름과 이미지가 슬롯처럼 돌아감.
    e = discord.Embed(title="🎰 추첨 중", colour=_SPIN_GREY)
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


class _RouletteView(_ExpiringView):
    """룰렛 연출 공통 베이스 — 재진입 가드 + 프레임 편집 루프 + 웹훅 재앵커.

    서브클래스는 _choreograph()에서 (프레임 embed들, 결과 embed)만 만든다.
    편집 예산(프레임 + 결과 = 5회/5초 이내)과 self.message 편집은 여기서 관리한다.
    """

    def __init__(self):
        super().__init__()
        self.last = None        # 직전 결과 — 재추첨 시 제외(의미는 서브클래스가 정의)
        self._spinning = False  # 재진입 가드 — 동시 클릭 시 편집 교차·편집 예산 초과 방지

    async def spin(self):
        if self._spinning:
            return
        self._spinning = True
        try:
            frames, result = self._choreograph()
            for embed in frames:
                await self.message.edit(embed=embed, view=None)   # 연출 중 버튼 숨김
                await asyncio.sleep(_SPIN_INTERVAL)
            await self.message.edit(embed=result, view=self)      # 결과 공개 + 버튼 복원
        finally:
            self._spinning = False

    async def _respin(self, interaction: discord.Interaction):
        # 최초 followup(웹훅) 메시지는 토큰이 15분 만료 → 인터랙션의 정규 Message로 재앵커
        # (오래 살아있는 뷰에서 편집이 401로 실패하는 것 방지).
        await interaction.response.defer()
        self.message = interaction.message
        await self.spin()

    def _choreograph(self):
        """(프레임 embed 리스트, 결과 embed)를 반환. self.last 갱신도 여기서."""
        raise NotImplementedError


class MapRouletteView(_RouletteView):
    """맵 랜덤 추첨 — 룰렛 연출 후 결과 공개, 다시 뽑기는 누구나 가능."""

    def __init__(self, maps: list):
        super().__init__()
        self.maps = maps

    def _choreograph(self):
        # 재추첨이면 직전 결과 맵은 후보에서 제외(연속 중복 방지).
        pool = [m for m in self.maps if m["name"] != self.last] or self.maps
        frames = [map_spin_embed(m)
                  for m in random.sample(pool, k=min(_SPIN_FRAMES, len(pool)))]
        pick = random.choice(pool)
        self.last = pick["name"]
        return frames, map_result_embed(pick)

    @discord.ui.button(label="다시 뽑기", emoji="🎲", style=discord.ButtonStyle.secondary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._respin(interaction)


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 🔑 로그인\nRiot Mobile 앱으로 아래 QR을 스캔한 뒤 승인해주세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"⏳ <t:{deadline_unix}:R> 만료 전 승인"),
        accent_colour=VALORANT_RED,
    ))
    return view


# ── 5대5 내전 팀 추첨 ─────────────────────────────────────────────

SELECT_MAX = 25  # discord.ui.Select 옵션 상한(초과 인원은 제외 UI로 못 다룸)


def team_spin_embed() -> discord.Embed:
    # 셔플 연출 프레임 기본틀(제목·무채색). 필드는 _spin_embed가 덧붙인다.
    return discord.Embed(title="🎲 팀 짜는 중", colour=_SPIN_GREY)


def resolve_roster(members: list):
    """멤버별 티어를 한 번만 계산해 (players, meta, missing)을 만든다.

    players=[(id, weight)], meta={id:(표시이름, 티어명)}, missing=[티어 없는 표시이름].
    missing이 비어야 배정 가능 — 검증과 players/meta 생성을 한 번의 순회로 묶어,
    호출부가 티어를 다시 계산하지 않게 한다.
    """
    players, meta, missing = [], {}, []
    for m in members:
        tier = teams.tier_of([r.name for r in m.roles])
        if tier is None:
            missing.append(m.display_name)
            continue
        tier_name, weight = tier
        players.append((m.id, weight))
        meta[m.id] = (m.display_name, tier_name)
    return players, meta, missing


def missing_tier_message(missing: list) -> str:
    return ("티어 역할이 없어서 배정할 수 없어요: " + ", ".join(missing)
            + "\n티어 역할을 받고 다시 시도해주세요.")


async def launch_draft(message, players: list, meta: dict, guild):
    """검증된 players/meta로 공개 message에 팀 배정 연출을 시작한다."""
    view = TeamDraftView(players, meta, guild)
    view.message = message
    await view.spin()


class TeamDraftView(_RouletteView):
    """음성채널 인원 5:5 밸런스 배정 — 셔플 연출 후 공개, 재배정·통화방 이동은 누구나."""

    def __init__(self, players: list, meta: dict, guild):
        super().__init__()
        self.players = players       # [(id, weight)] — 정확히 10명
        self.meta = meta             # id -> (표시이름, 티어명)
        self.guild = guild
        self.attack = []             # 배정된 공격팀 id
        self.defense = []

    def _team_lines(self, ids: list) -> str:
        return "\n".join(f"{self.meta[i][0]} ({self.meta[i][1]})" for i in ids)

    def _spin_embed(self, side_a: list, side_b: list) -> discord.Embed:
        # 연출 프레임: 기본틀(무채색) + 이름만 슬롯처럼 뒤섞임(티어 미표기).
        e = team_spin_embed()
        e.add_field(name="🔴", value="\n".join(self.meta[i][0] for i in side_a), inline=True)
        e.add_field(name="🔵", value="\n".join(self.meta[i][0] for i in side_b), inline=True)
        return e

    def _result_embed(self) -> discord.Embed:
        e = discord.Embed(title="⚔️ 내전 팀 배정", colour=VALORANT_RED)
        e.add_field(name="🔴 공격팀", value=self._team_lines(self.attack), inline=True)
        e.add_field(name="🔵 수비팀", value=self._team_lines(self.defense), inline=True)
        return e

    def _choreograph(self):
        a, b = teams.balance(self.players, exclude=self.last)  # a는 players[0] 포함(canonical)
        self.last = frozenset(a)
        # 공/수는 코인플립(밸런스와 무관, canonical 정체성은 self.last로 유지).
        self.attack, self.defense = (a, b) if random.random() < 0.5 else (b, a)
        ids = [p[0] for p in self.players]
        frames = []
        for _ in range(_SPIN_FRAMES):
            random.shuffle(ids)
            frames.append(self._spin_embed(ids[:teams.TEAM_SIZE], ids[teams.TEAM_SIZE:]))
        return frames, self._result_embed()

    @discord.ui.button(label="다시 배정", emoji="🎲", style=discord.ButtonStyle.secondary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._respin(interaction)

    @discord.ui.button(label="통화방 이동", emoji="🔀", style=discord.ButtonStyle.success)
    async def move(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        # 버튼 클릭 메시지(정규 Message)로 재앵커 — followup(웹훅) 앵커는 15분 만료라
        # 이동만 하고 방치되면 on_timeout 편집이 실패한다(reroll의 _respin과 동일 이유).
        self.message = interaction.message
        atk = discord.utils.get(self.guild.voice_channels, name=teams.VC_ATTACK)
        dfn = discord.utils.get(self.guild.voice_channels, name=teams.VC_DEFENSE)
        if not atk or not dfn:
            await interaction.followup.send(
                "이동할 통화방(내전 공격팀/수비팀)을 찾지 못했어요.", ephemeral=True)
            return
        failed, jobs = [], []
        for ids, ch in ((self.attack, atk), (self.defense, dfn)):
            for i in ids:
                m = self.guild.get_member(i)
                if m is None:
                    failed.append(self.meta[i][0])       # 캐시에 없음(방 이탈 등)
                else:
                    jobs.append((i, m.move_to(ch)))
        # 이동은 서로 독립 — 동시 실행(discord.py가 rate-limit 버킷을 알아서 페이싱).
        results = await asyncio.gather(*(c for _, c in jobs), return_exceptions=True)
        failed += [self.meta[i][0] for (i, _), r in zip(jobs, results)
                   if isinstance(r, Exception)]
        if failed:
            await interaction.followup.send(
                "이동 실패(음성방을 나갔거나 권한 문제): " + ", ".join(failed), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())  # 표시이름의 멘션 주입 차단
        else:
            await interaction.followup.send("공격팀과 수비팀 통화방으로 이동했어요.", ephemeral=True)


class TeamPickView(discord.ui.View):
    """음성채널 인원이 10명을 넘을 때, 제외할 사람을 골라 10명으로 맞추는 뷰(ephemeral)."""

    def __init__(self, members: list):
        super().__init__(timeout=_VIEW_TIMEOUT)
        members = members[:SELECT_MAX]  # 제외 UI가 다룰 수 있는 범위로 한정(상류 가드와 일치)
        self.members = {m.id: m for m in members}
        self.excluded = set()
        opts = [discord.SelectOption(label=m.display_name[:100], value=str(m.id))
                for m in members]
        self.sel = discord.ui.Select(
            placeholder="제외할 사람 선택(여러 명 가능)",
            min_values=0, max_values=len(opts), options=opts)
        self.sel.callback = self._on_select
        self.add_item(self.sel)

    async def _on_select(self, interaction: discord.Interaction):
        self.excluded = {int(v) for v in self.sel.values}
        remain = len(self.members) - len(self.excluded)
        state = "준비됨" if remain == teams.ROSTER else f"{teams.ROSTER}명 필요"
        await interaction.response.edit_message(
            content=f"제외 {len(self.excluded)}명, 대상 {remain}명 ({state})")

    @discord.ui.button(label="배정 시작", emoji="⚔️", style=discord.ButtonStyle.primary)
    async def start(self, interaction: discord.Interaction, button: discord.ui.Button):
        pool = [m for mid, m in self.members.items() if mid not in self.excluded]
        if len(pool) != teams.ROSTER:
            await interaction.response.send_message(
                f"딱 {teams.ROSTER}명이어야 해요. 지금 {len(pool)}명이에요. 제외 인원을 조정해주세요.",
                ephemeral=True)
            return
        players, meta, missing = resolve_roster(pool)
        if missing:
            await interaction.response.send_message(
                missing_tier_message(missing), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())
            return
        # 버튼 콜백 예외는 명령의 @tree.error가 못 잡으므로 직접 알린다. 공개 메시지를 먼저
        # 보내 실패 시 '시작됨' 허위 표시를 피하고, 예외는 재전파해 View.on_error가 로깅한다.
        try:
            message = await interaction.channel.send(embed=team_spin_embed())
            await interaction.response.edit_message(content="✅ 팀 배정을 시작했어요.", view=None)
            await launch_draft(message, players, meta, interaction.guild)
        except Exception:
            notice = "배정을 시작하지 못했어요. 잠시 후 다시 시도해주세요."
            if interaction.response.is_done():
                await interaction.followup.send(notice, ephemeral=True)
            else:
                await interaction.response.send_message(notice, ephemeral=True)
            raise
