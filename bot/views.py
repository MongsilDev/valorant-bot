import asyncio
import logging
import random

import aiohttp
import discord
from discord import ui

from bot import teams

log = logging.getLogger("valorant-bot.views")

VALORANT_RED = 0xFF4655
KC_GOLD = 0xE6C34C
# 시작 시 client가 VP/KC 애플리케이션 이모지 마크업(`<:vp:id>`)을 채운다. 없으면 텍스트 폴백.
VP_EMOJI = ""
KC_EMOJI = ""
# 티어명별 앱 이모지 마크업. 역시 client가 채우고, 빈 값이면 티어명 텍스트 폴백.
TIER_EMOJIS: dict = {}


def vp_label() -> str:
    return VP_EMOJI or "VP"


def kc_label() -> str:
    return KC_EMOJI or "KC"


def _card(description: str, *, title: str | None = None,
          colour: int | None = None, icon: str = "") -> discord.Embed:
    e = discord.Embed(title=title, description=description, colour=colour)
    if icon:
        e.set_thumbnail(url=icon)
    return e


def _compact_card(name: str, icon: str, desc: str, colour: int | None = None) -> discord.Embed:
    # 정사각을 우측 썸네일로 두면 이미지 높이가 카드 높이를 결정(실측 108px에서 78px로 절감).
    e = discord.Embed(description=desc, colour=colour)
    e.set_author(name=name, icon_url=icon or None)
    return e


def _discount_line(cur: str, disc: int, base: int, pct: int) -> str:
    return f"{cur} {disc:,} ~~{base:,}~~ (-{pct}%)"


def build_text_view(markdown: str, accent: int | None = None) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(ui.TextDisplay(markdown), accent_colour=accent))
    return view


async def send_error_notice(interaction: discord.Interaction) -> None:
    view = build_text_view("오류가 발생했습니다.\n잠시 후 다시 시도해주세요.")
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=view, ephemeral=True)
        else:
            await interaction.response.send_message(view=view, ephemeral=True)
    except (discord.HTTPException, aiohttp.ClientError, OSError) as e:
        log.warning("오류 안내 전송 실패: %s", e)


class _NotifyErrors:
    """버튼 콜백 예외는 명령의 @tree.error로 가지 않아 누른 사람에게 직접 알린다."""

    async def on_error(self, interaction: discord.Interaction, error: Exception, item):
        await super().on_error(interaction, error, item)
        await send_error_notice(interaction)


def build_header_embed(display_name: str, result, reset_unix: int) -> discord.Embed:
    # 시각은 보고 있는 구역의 만료. <t:t>=시각, <t:R>=남음.
    who = result.riot_id or display_name
    lines = []
    if reset_unix:
        lines.append(f"<t:{reset_unix}:R> | <t:{reset_unix}:t>")
    if result.vp is not None:
        lines.append(f"{vp_label()} {result.vp:,}   {kc_label()} {result.kc:,}")
    if result.failed:
        lines.append(f"불러오지 못한 항목: {', '.join(result.failed)}")
    e = discord.Embed(title=who, description="\n".join(lines), colour=VALORANT_RED)
    if result.card_icon:
        e.set_thumbnail(url=result.card_icon)  # 장착 플레이어 카드 = 발로란트 프로필 사진
    return e


def _daily_embeds(result) -> list:
    out = []
    for sk in result.skins:
        if sk.cost_vp is None:
            price = "가격 확인 불가"
        else:
            price = f"{vp_label()} {sk.cost_vp:,}" if VP_EMOJI else f"{sk.cost_vp:,} VP"
        out.append(_card(f"**{sk.name}**\n{price}", colour=sk.tier_color, icon=sk.icon))
    return out


def _night_embeds(result) -> list:
    vp = vp_label()
    return [_card(f"**{n.name}**\n{_discount_line(vp, n.disc, n.base, n.pct)}",
                  colour=n.tier_color, icon=n.icon) for n in result.night_market]


def _bundle_embeds(b) -> list:
    vp = vp_label()
    # 번들 아이템은 티어가 없어 브랜드색으로 통일.
    summary = _discount_line(vp, b.disc, b.base, b.pct)
    if b.more:
        summary += f"\n외 {b.more}종"
    out = [_card(summary, title=f"번들 {b.name}", colour=VALORANT_RED, icon=b.icon)]
    # session이 표시 상한(8종)까지만 담아줌. 헤더(1)+요약(1)+8 = embed 10 한도.
    for it in b.items:
        name = it.name + (f" x{it.amount}" if it.amount > 1 else "")  # x2는 묶음 가격
        if it.disc < it.base:
            # disc=0(100% 할인, 증정)도 할인 라인으로, falsy 취급 금지.
            price = _discount_line(vp, it.disc, it.base, it.pct)
        else:
            price = f"{vp} {(it.base or it.disc):,}"  # base 누락 데이터는 disc라도 표시
        out.append(_compact_card(name, it.icon, price, colour=VALORANT_RED))
    return out


def _accessory_embeds(result) -> list:
    kc = kc_label()
    return [_compact_card(a.name, a.icon, f"{kc} {a.kc:,}", colour=KC_GOLD)
            for a in result.accessory]


# 상점 구역 정의: (key, 라벨, result의 아이템 속성, result의 만료 속성, embed 빌더, 항상 노출).
# 번들은 동시 운영 개수가 가변이라 StoreView.__init__에서 같은 형태의 섹션으로 동적 등록된다.
_SECTIONS = [
    ("daily",     "오늘의 상점", "skins",        "reset_unix",      _daily_embeds,     True),
    ("night",     "야시장",      "night_market", "night_reset",     _night_embeds,     False),
    ("accessory", "장식",        "accessory",    "accessory_reset", _accessory_embeds, False),
]


class ExpiringLayout(_NotifyErrors, ui.LayoutView):
    """본인에게만 보이는 LayoutView의 만료 처리. 만료되면 버튼과 선택을 비활성화.

    ephemeral 메시지는 봇 토큰으로 편집할 수 없어 anchor로 편집. 응답으로 보냈으면
    interaction, followup으로 보냈으면 WebhookMessage.
    """

    TIMEOUT = 600

    def __init__(self, timeout: float | None = None):
        super().__init__(timeout=timeout or self.TIMEOUT)
        self.anchor = None

    async def on_timeout(self):
        for item in self.walk_children():
            if hasattr(item, "disabled"):
                item.disabled = True
        if self.anchor is not None:
            edit = getattr(self.anchor, "edit_original_response", None) or self.anchor.edit
            try:
                await edit(view=self)
            except Exception:
                pass


class _ExpiringView(_NotifyErrors, discord.ui.View):
    """만료 시 버튼을 비활성화하는 공통 베이스. message는 전송 후 호출부가 채운다."""

    TIMEOUT = 600

    def __init__(self):
        super().__init__(timeout=self.TIMEOUT)
        self._message = None

    @property
    def message(self):
        return self._message

    @message.setter
    def message(self, m):
        # followup(웹훅) 메시지의 토큰은 15분에 만료되어 그 뒤 편집이 실패한다.
        # 봇 토큰으로 편집되는 핸들로 정규화한다(API 왕복 없음).
        self._message = m if m is None else m.channel.get_partial_message(m.id)

    async def on_timeout(self):
        # 만료 후 클릭 시 '상호작용 실패' 대신 비활성 버튼으로 표시.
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
        self.owner_id = owner_id
        self.section = "daily"
        # 섹션 = (만료 unix 게터, embed 빌더 썽크).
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
                view=build_text_view(
                    "이 상점은 명령을 실행한 유저만 전환할 수 있습니다.\n`/상점`으로 직접 열어주세요."),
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


def _pct(wins: int, games: int) -> int:
    return round(100 * wins / games) if games else 0


def profile_embeds(r) -> list:
    """프로필 카드. 전적 사이트 공통 위계를 embed에 이식:
    닉네임은 author, 티어명+RR은 title(최대 강조), 티어 엠블럼은 thumbnail,
    전적 한 줄은 description, 카드 wideArt는 배너. 없는 데이터는 생략."""
    who = r.riot_id or "프로필"
    if r.level:
        who += f"  Lv.{r.level}"
    title = f"{r.tier_name}  {r.rr} RR" if r.tier >= 3 else r.tier_name
    if r.leaderboard:
        title += f"  #{r.leaderboard}"
    losses = max(r.games - r.wins, 0)
    lines = []
    if r.games:
        lines.append(f"{r.wins}승 {losses}패 ({_pct(r.wins, r.games)}%)")
    if r.results:
        # 최근 승패 도트, 왼쪽이 최신.
        dots = {"w": "🟩", "l": "🟥", "d": "⬜"}
        lines.append("".join(dots.get(x, "⬜") for x in r.results))
    if r.stats:
        s = r.stats
        # 지표는 인라인 코드 칩으로 구분(middot 금지, 필드 그리드는 배치가 어색).
        lines.append(f"`KD {s['kd']:.2f}` `HS {s['hs']:.1f}%`"
                     f" `ADR {s['adr']:.0f}` `ACS {s['acs']:.0f}`")
    e = discord.Embed(
        title=title,
        description="\n".join(lines) or None,
        colour=(r.tier_color if r.tier >= 3 else None) or VALORANT_RED)
    e.set_author(name=who, icon_url=r.card_icon or None)
    if r.tier_icon:
        e.set_thumbnail(url=r.tier_icon)
    if r.card_wide:
        e.set_image(url=r.card_wide)
    if r.peak_name:
        peak = f"{r.peak_name} ({r.peak_season})" if r.peak_season else r.peak_name
        e.add_field(name="피크 랭크", value=peak)
    footer = " | ".join(x for x in (r.title, r.act_label) if x)
    if footer:
        e.set_footer(text=footer)
    return [e]


# 룰렛 연출 예산: 프레임 수 + 결과 1회 = 편집 5회가 채널 편집 한도(5회/5초) 안이어야 함.
_SPIN_FRAMES = 4
_SPIN_INTERVAL = 0.55
_SPIN_GREY = 0x2F3136


def map_spin_embed(m: dict | None = None) -> discord.Embed:
    e = discord.Embed(title="추첨 중", colour=_SPIN_GREY)
    if m:
        e.description = f"**{m['name']}**"
        if m.get("icon"):
            e.set_image(url=m["icon"])
    return e


def map_result_embed(m: dict) -> discord.Embed:
    e = discord.Embed(title=m["name"], colour=VALORANT_RED)
    if m.get("icon"):
        e.set_image(url=m["icon"])
    return e


class _RouletteView(_ExpiringView):
    """룰렛 연출 공통 베이스. 재진입 가드와 프레임 편집 루프를 맡는다.

    서브클래스는 _choreograph()에서 (프레임 embed들, 결과 embed)만 만든다.
    편집 예산(프레임 + 결과 = 5회/5초 이내)과 self.message 편집은 여기서 관리한다.
    """

    REROLL_ANIMATES = True

    def __init__(self):
        super().__init__()
        self.last = None        # 직전 결과: 재추첨 시 제외(의미는 서브클래스가 정의)
        self._spinning = False  # 재진입 가드: 동시 클릭 시 편집 교차, 편집 예산 초과 방지

    async def spin(self, animate: bool = True):
        if self._spinning:
            return
        self._spinning = True
        try:
            frames, result = self._choreograph(animate)
            if animate:
                await self._play(frames)
            await self.message.edit(embed=result, view=self)
        except discord.NotFound:
            # 연출 도중 메시지가 지워졌다. 더 편집할 대상이 없으니 뷰를 닫는다.
            log.info("%s 메시지가 지워져 추첨을 중단합니다", type(self).__name__)
            self.stop()
        finally:
            self._spinning = False

    async def _play(self, frames: list):
        for embed in frames:
            try:
                await self.message.edit(embed=embed, view=None)
            except discord.NotFound:
                raise
            except (discord.HTTPException, aiohttp.ClientError, OSError) as e:
                log.warning("추첨 연출 편집 실패(결과만 표시): %s", e)
                return
            await asyncio.sleep(_SPIN_INTERVAL)

    async def _respin(self, interaction: discord.Interaction):
        try:
            await interaction.response.defer()
        except discord.NotFound:
            pass  # 3초 안에 응답하지 못해 만료된 상호작용이어도 메시지는 봇 토큰으로 편집된다
        self.message = interaction.message
        await self.spin(self.REROLL_ANIMATES)

    def _choreograph(self, animate: bool):
        """(프레임 embed 리스트, 결과 embed)를 반환. self.last 갱신도 여기서."""
        raise NotImplementedError


class MapRouletteView(_RouletteView):
    """맵 랜덤 추첨. 첫 추첨만 룰렛 연출을 보여주고, 다시 뽑기는 누구나 가능."""

    TIMEOUT = 3600           # 한 판(30~40분) 끝나고 다음 맵을 뽑는 식으로 쓰인다
    REROLL_ANIMATES = False

    def __init__(self, maps: list):
        super().__init__()
        self.maps = maps
        self.drawn = set()  # 이 메시지에서 이미 선택된 맵

    def _choreograph(self, animate: bool = True):
        # 다 소진되면 리셋하되 직전 맵 연속은 막는다.
        if len(self.drawn) >= len(self.maps):
            self.drawn = {self.last}
        pool = [m for m in self.maps if m["name"] not in self.drawn] or self.maps
        frames = [map_spin_embed(m)
                  for m in random.sample(pool, k=min(_SPIN_FRAMES, len(pool)))] if animate else []
        pick = random.choice(pool)
        self.last = pick["name"]
        self.drawn.add(pick["name"])
        return frames, map_result_embed(pick)

    @discord.ui.button(label="다시 뽑기", style=discord.ButtonStyle.secondary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._respin(interaction)


def build_login_view(deadline_unix: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## 로그인\nRiot Mobile 앱으로 아래 QR을 스캔한 뒤 승인해주세요."),
        ui.MediaGallery(discord.MediaGalleryItem(media="attachment://qr.png")),
        ui.TextDisplay(f"<t:{deadline_unix}:R>에 만료됩니다."),
        accent_colour=VALORANT_RED,
    ))
    return view


# ── 5대5 내전 팀 추첨 ─────────────────────────────────────────────

SELECT_MAX = 25  # discord.ui.Select 옵션 상한(초과 인원은 제외 UI로 못 다룸)


def team_spin_embed() -> discord.Embed:
    # 필드는 _spin_embed가 덧붙인다.
    return discord.Embed(title="팀 배정 중", colour=_SPIN_GREY)


def resolve_roster(members: list):
    """멤버별 티어를 한 번만 계산해 (players, meta, missing)을 만든다.

    players=[(id, weight)], meta={id:(표시이름, 티어명)}, missing=[티어 없는 표시이름].
    missing이 비어야 배정 가능.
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
    return ("티어 역할이 없어 배정할 수 없습니다: " + ", ".join(missing)
            + "\n티어 역할을 받고 다시 시도해주세요.")


async def launch_draft(message, players: list, meta: dict):
    view = TeamDraftView(players, meta)
    view.message = message
    await view.spin()


class TeamDraftView(_RouletteView):
    """음성채널 인원 5:5 밸런스 배정. 재배정과 통화방 이동은 누구나 가능."""

    TIMEOUT = 3600           # 맵추첨과 같이 한 판 끝나고 다음 판 재배정에 이어 쓴다

    def __init__(self, players: list, meta: dict):
        super().__init__()
        self.players = players       # [(id, weight)], 정확히 10명
        self.meta = meta             # id: (표시이름, 티어명)
        self.weights = dict(players)
        self.attack = []             # 배정된 공격팀 id
        self.defense = []

    def _team_lines(self, ids: list) -> str:
        # embed 안 멘션은 알림 없이 @닉네임으로만 렌더된다.
        lines = []
        for i in sorted(ids, key=lambda x: -self.weights[x]):
            tier = self.meta[i][1]
            emoji = TIER_EMOJIS.get(tier, "")
            lines.append(f"{emoji or tier} <@{i}>")
        return "\n".join(lines)

    def _spin_embed(self, side_a: list, side_b: list) -> discord.Embed:
        e = team_spin_embed()
        e.add_field(name="🔴", value="\n".join(self.meta[i][0] for i in side_a), inline=True)
        e.add_field(name="🔵", value="\n".join(self.meta[i][0] for i in side_b), inline=True)
        return e

    def _result_embed(self) -> discord.Embed:
        e = discord.Embed(title="내전 팀 배정", colour=VALORANT_RED)
        e.add_field(name="🔴 공격팀", value=self._team_lines(self.attack), inline=True)
        e.add_field(name="🔵 수비팀", value=self._team_lines(self.defense), inline=True)
        return e

    def _choreograph(self, animate: bool = True):
        a, b = teams.balance(self.players, exclude=self.last)  # a는 players[0] 포함(canonical)
        self.last = frozenset(a)
        # 공/수는 코인플립. 밸런스와 무관하고 canonical은 self.last로 유지.
        self.attack, self.defense = (a, b) if random.random() < 0.5 else (b, a)
        ids = [p[0] for p in self.players]
        frames = []
        for _ in range(_SPIN_FRAMES):
            random.shuffle(ids)
            frames.append(self._spin_embed(ids[:teams.TEAM_SIZE], ids[teams.TEAM_SIZE:]))
        return frames, self._result_embed()

    @discord.ui.button(label="다시 배정", style=discord.ButtonStyle.secondary)
    async def reroll(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._respin(interaction)

    @discord.ui.button(label="통화방 이동", style=discord.ButtonStyle.success)
    async def move(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        # followup 앵커는 15분 만료라 버튼 클릭 메시지로 재앵커.
        self.message = interaction.message
        guild = interaction.guild
        atk = discord.utils.get(guild.voice_channels, name=teams.VC_ATTACK)
        dfn = discord.utils.get(guild.voice_channels, name=teams.VC_DEFENSE)
        if not atk or not dfn:
            await interaction.followup.send(
                view=build_text_view(
                    f"`{teams.VC_ATTACK}`, `{teams.VC_DEFENSE}` 음성채널을 찾지 못했습니다."
                    "\n이 이름으로 음성채널을 만든 뒤 다시 눌러주세요."),
                ephemeral=True)
            return
        failed, jobs = [], []
        for ids, ch in ((self.attack, atk), (self.defense, dfn)):
            for i in ids:
                m = guild.get_member(i)
                if m is None:
                    failed.append(self.meta[i][0])       # 캐시에 없음(방 이탈 등)
                else:
                    jobs.append((i, m.move_to(ch)))
        # 이동은 서로 독립: 동시 실행(discord.py가 rate-limit 버킷을 알아서 페이싱).
        results = await asyncio.gather(*(c for _, c in jobs), return_exceptions=True)
        failed += [self.meta[i][0] for (i, _), r in zip(jobs, results)
                   if isinstance(r, Exception)]
        if failed:
            await interaction.followup.send(
                view=build_text_view(
                    "이동하지 못한 유저가 있습니다: " + ", ".join(failed)
                    + "\n음성채널을 나갔는지, 봇에게 멤버 이동 권한이 있는지 확인해주세요."),
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())  # 표시이름의 멘션 주입 차단
        else:
            await interaction.followup.send(
                view=build_text_view("공격팀과 수비팀 통화방으로 이동했습니다."), ephemeral=True)


class TeamPickView(ExpiringLayout):
    """음성채널 인원이 10명을 넘을 때, 제외할 사람을 골라 10명으로 맞추는 뷰(ephemeral)."""

    def __init__(self, members: list):
        super().__init__()
        members = members[:SELECT_MAX]  # 제외 UI가 다룰 수 있는 범위로 한정(상류 가드와 일치)
        self.members = {m.id: m for m in members}
        self.excluded = set()
        self._starting = False  # 배정 시작 처리 중. 연속 클릭 무시용
        opts = [discord.SelectOption(label=m.display_name[:100], value=str(m.id))
                for m in members]
        self.sel = ui.Select(placeholder="제외할 유저 선택",
                             min_values=0, max_values=len(opts), options=opts)
        self.sel.callback = self._on_select
        start = ui.Button(label="배정 시작", style=discord.ButtonStyle.primary)
        start.callback = self._on_start
        self.body = ui.TextDisplay(self._body_text())
        self.add_item(ui.Container(
            self.body, ui.ActionRow(self.sel), ui.ActionRow(start),
            accent_colour=VALORANT_RED))

    def _body_text(self) -> str:
        remain = len(self.members) - len(self.excluded)
        return (f"## 인원 정리\n음성채널 {len(self.members)}명, 제외 {len(self.excluded)}명,"
                f" 대상 {remain} / {teams.ROSTER}명")

    async def _on_select(self, interaction: discord.Interaction):
        self.excluded = {int(v) for v in self.sel.values}
        self.body.content = self._body_text()
        await interaction.response.edit_message(view=self)

    async def _on_start(self, interaction: discord.Interaction):
        if self._starting:
            await interaction.response.defer()
            return
        pool = [m for mid, m in self.members.items() if mid not in self.excluded]
        if len(pool) != teams.ROSTER:
            await interaction.response.send_message(
                view=build_text_view(
                    f"대상을 {teams.ROSTER}명으로 맞춰주세요.\n지금 {len(pool)}명입니다."),
                ephemeral=True)
            return
        players, meta, missing = resolve_roster(pool)
        if missing:
            await interaction.response.send_message(
                view=build_text_view(missing_tier_message(missing)), ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none())
            return
        self._starting = True
        try:
            message = await interaction.channel.send(embed=team_spin_embed())
            await interaction.response.edit_message(
                view=build_text_view("팀 배정을 시작했습니다."))
        except Exception:
            self._starting = False
            raise
        self.stop()  # stop 뒤에는 on_timeout 미발화
        await launch_draft(message, players, meta)
