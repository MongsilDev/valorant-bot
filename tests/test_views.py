import discord

from bot import views
from bot.session import (StoreResult, StoreSkin, NightSkin, BundleInfo, BundleItemView,
                         Accessory)


def _full_result():
    return StoreResult(
        skins=[StoreSkin("리버 밴달", 1775, "http://x/gun.png", tier_color=0x5A9FE2),
               StoreSkin("프라임 팬텀", 1775, "")],
        reset_unix=1000, riot_id="몽실#KR1", vp=323, kc=3444,
        card_icon="http://x/card.png",
        night_market=[NightSkin("콘벡스 오퍼레이터", 517, 875, 41, tier_color=0x8B5CF6)],
        bundles=[BundleInfo("매치데이", 1425, 2375, 40, reset_unix=3000, items=[
            BundleItemView("매치데이 부적", 675, 405, pct=40, amount=2, icon="http://x/buddy.png"),
            BundleItemView("매치데이 스프레이", 325, 195, pct=40),
        ])],
        accessory=[Accessory("이동 배치 실시 스프레이", 4000)],
        night_reset=2000, accessory_reset=4000)


def test_store_view_buttons_for_available_sections():
    v = views.StoreView("몽실", _full_result(), owner_id=7)
    assert [c.custom_id for c in v.children] == ["daily", "night", "accessory", "bundle:0"]
    assert [c.label for c in v.children] == ["오늘의 상점", "야시장", "장식", "매치데이"]  # 번들은 항상 이름 라벨
    assert v.owner_id == 7  # 명령 실행자만 전환


def test_bundle_free_item_and_truncation_marker():
    # disc=0(100% 할인, 증정)은 정가가 아니라 할인 라인으로, 절단 시 요약에 "외 N종" 표기.
    b = BundleInfo("메가", 1425, 2375, 40, reset_unix=3000, more=4, items=[
        BundleItemView("증정 카드", 375, 0, pct=100),
        BundleItemView("이상 데이터", 0, 825),  # base 누락 시 disc라도 표시
    ])
    embeds = views._bundle_embeds(b)
    assert "외 4종" in embeds[0].description               # 절단 알림
    assert "0" in embeds[1].description and "~~375~~" in embeds[1].description  # 무료도 할인 표기
    assert "(-100%)" in embeds[1].description
    assert "825" in embeds[2].description                  # VP 0이 아니라 disc 표시


def test_store_view_multiple_bundles_get_named_buttons():
    # 동시 운영 번들 2개면 버튼도 2개, 라벨은 번들 이름으로 구분. 탭별 만료, 내용 독립.
    r = _full_result()
    r.bundles.append(BundleInfo("아콜라이트", 2930, 4180, 30, reset_unix=5000,
                                items=[BundleItemView("아콜라이트 밴달", 1775, 1240)]))
    v = views.StoreView("몽실", r, owner_id=7)
    assert [c.custom_id for c in v.children] == ["daily", "night", "accessory", "bundle:0", "bundle:1"]
    assert [c.label for c in v.children][-2:] == ["매치데이", "아콜라이트"]  # 이름 라벨
    v.section = "bundle:1"
    e = v.embeds()
    assert "<t:5000:t>" in e[0].description        # 두 번째 번들 만료
    assert e[1].title == "번들 아콜라이트"
    assert e[2].author.name == "아콜라이트 밴달"


def test_store_view_daily_default_header_balance_and_skins():
    v = views.StoreView("몽실", _full_result(), owner_id=7)
    emb = v.embeds()  # 기본 = 오늘의 상점
    assert emb[0].title == "몽실#KR1"                      # 헤더 = 닉네임
    assert "<t:1000:R> | <t:1000:t>" in emb[0].description  # 남은시간 | 시각 (순서)
    assert "323" in emb[0].description and "3,444" in emb[0].description  # 잔액
    assert emb[0].thumbnail.url == "http://x/card.png"     # 프로필(장착 플레이어 카드)
    assert "리버 밴달" in emb[1].description
    assert emb[1].thumbnail.url == "http://x/gun.png"      # 썸네일 유지
    assert emb[2].thumbnail.url is None


def test_store_view_switch_sections_and_per_store_time():
    v = views.StoreView("몽실", _full_result(), owner_id=7)
    v.section = "night"
    emb = v.embeds()
    assert emb[0].title == "몽실#KR1"                      # 헤더 항상 고정
    assert "<t:2000:t>" in emb[0].description              # 야시장은 야시장 만료(≠오늘)
    assert "콘벡스 오퍼레이터" in emb[1].description         # 야시장 스킨 per-item
    assert "517" in emb[1].description and "875" in emb[1].description and "41%" in emb[1].description
    assert emb[1].colour.value == 0x8B5CF6                 # 야시장도 티어색 적용
    v.section = "bundle:0"
    b = v.embeds()
    assert "<t:3000:t>" in b[0].description                # 번들 만료
    assert b[1].title.startswith("번들")
    # 구성 아이템 상세 카드: 압축형(author 아이콘+이름, 가격 줄), 수량, 개별 할인가
    assert len(b) == 4                                     # 헤더+요약+아이템2
    assert b[2].author.name == "매치데이 부적 x2"
    assert "405" in b[2].description and "675" in b[2].description
    assert "(-40%)" in b[2].description  # 개별 할인율 표기
    assert b[2].author.icon_url == "http://x/buddy.png"
    assert b[3].author.name == "매치데이 스프레이"          # x1은 수량 표기 생략
    v.section = "accessory"
    a = v.embeds()
    assert "<t:4000:t>" in a[0].description                # 장식 만료
    assert a[1].author.name == "이동 배치 실시 스프레이"     # 압축 카드(author)
    assert "4,000" in a[1].description
    assert a[1].colour.value == views.KC_GOLD             # 장식=KC 금색(통화 힌트)


def test_store_view_only_daily_when_others_absent():
    v = views.StoreView("몽실", StoreResult(skins=[], reset_unix=1, riot_id=""), owner_id=7)
    assert [c.custom_id for c in v.children] == ["daily"]   # 야시장/번들/장식 버튼 없음
    assert v.embeds()[0].title == "몽실"                    # display_name 폴백


class _Msg:
    """전송된 메시지 스텁. setter가 채널에서 편집 핸들을 얻는다."""

    def __init__(self, edits):
        self.id = 1
        self.channel = _Chan(edits)


class _Chan:
    def __init__(self, edits):
        self._edits = edits

    def get_partial_message(self, mid):
        return _Handle(self._edits)


class _Handle:
    def __init__(self, edits):
        self._edits = edits

    async def edit(self, **kw):
        self._edits.append(kw)


def test_map_roulette_spin(monkeypatch):
    import asyncio
    maps = [{"name": "어센트", "icon": "http://i/a"}, {"name": "서밋", "icon": "http://i/s"}]
    v = views.MapRouletteView(maps)
    edits = []

    async def _nosleep(_):
        pass

    monkeypatch.setattr(views.asyncio, "sleep", _nosleep)
    v.message = _Msg(edits)
    asyncio.run(v.spin())
    assert len(edits) == 3                       # 룰렛 프레임 2(맵 2개) + 결과 1
    assert all(e["view"] is None for e in edits[:-1])  # 연출 중 버튼 숨김
    frame = edits[0]["embed"]
    assert frame.title == "추첨 중"            # 연출 인지용 고정 제목
    assert frame.description.startswith("**")     # 후보 맵 이름
    assert frame.image.url in ("http://i/a", "http://i/s")  # 프레임에도 이미지
    final = edits[-1]
    assert final["view"] is v                    # 결과에 다시 뽑기 버튼 복원
    assert final["embed"].title in ("어센트", "서밋")
    assert final["embed"].image.url in ("http://i/a", "http://i/s")  # 와이드 배너
    assert [c.label for c in v.children] == ["다시 뽑기"]
    # 재추첨: 이미 선택된 맵은 후보에서 제외, 맵 2개면 반드시 다른 맵.
    first = v.last
    asyncio.run(v.spin())
    assert v.last != first


def test_roulette_stops_when_message_deleted(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    # 연출 도중 메시지가 지워지면 404를 명령 오류로 올리지 않고 뷰를 닫는다.
    v = views.MapRouletteView([{"name": "어센트", "icon": ""}, {"name": "서밋", "icon": ""}])

    async def _nosleep(_):
        pass

    class _Gone:
        calls = 0

        async def edit(self, **kw):
            _Gone.calls += 1
            if _Gone.calls == 2:
                raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                                       {"code": 10008, "message": "Unknown Message"})

    stopped = []
    monkeypatch.setattr(views.asyncio, "sleep", _nosleep)
    monkeypatch.setattr(v, "stop", lambda: stopped.append(True))
    v._message = _Gone()
    asyncio.run(v.spin())
    assert _Gone.calls == 2
    assert stopped
    assert not v._spinning


def test_respin_survives_expired_interaction(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    v = views.MapRouletteView([{"name": "어센트", "icon": ""}, {"name": "서밋", "icon": ""}])
    edits = []

    async def _expired():
        raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                               {"code": 10062, "message": "Unknown interaction"})

    msg = _Msg(edits)
    inter = SimpleNamespace(response=SimpleNamespace(defer=_expired), message=msg)
    asyncio.run(v._respin(inter))
    assert len(edits) == 1                       # 무연출 재추첨 결과 편집


def test_view_timeouts():
    # 맵추첨과 팀추첨은 1시간(한 판 30~40분 뒤 이어서 사용), 상점은 기본 10분.
    maps = [{"name": "어센트", "icon": ""}]
    assert views.MapRouletteView(maps).timeout == 3600
    players = [(i, 5) for i in range(10)]
    meta = {i: (f"P{i}", "골드") for i in range(10)}
    assert views.TeamDraftView(players, meta).timeout == 3600
    store = views.StoreView("몽실", StoreResult(skins=[], reset_unix=1, riot_id=""), owner_id=7)
    assert store.timeout == 600


def test_map_reroll_no_animation_and_cumulative_exclusion():
    import asyncio
    maps = [{"name": "어센트", "icon": ""}, {"name": "서밋", "icon": ""},
            {"name": "펄", "icon": ""}]
    v = views.MapRouletteView(maps)
    edits = []

    v.message = _Msg(edits)
    # 무연출 spin: 프레임 없이 결과 편집 1회.
    asyncio.run(v.spin(animate=False))
    assert len(edits) == 1 and edits[0]["view"] is v
    # 누적 제외: 메시지에서 선택된 맵은 다시 선택되지 않음, 3회면 3맵 전부 소진.
    asyncio.run(v.spin(animate=False))
    asyncio.run(v.spin(animate=False))
    assert v.drawn == {"어센트", "서밋", "펄"}
    # 소진 후 리셋: 직전 맵 연속만 막고 다시 순환.
    prev = v.last
    asyncio.run(v.spin(animate=False))
    assert v.last != prev


def test_text_view_is_layoutview():
    v = views.build_text_view("## 안내\n먼저 /계정")
    assert isinstance(v, discord.ui.LayoutView)


def test_login_view_references_attachment():
    v = views.build_login_view(2000)
    payload = str(v.to_components())
    assert "attachment://qr.png" in payload
    assert "<t:2000:R>" in payload


def test_team_result_embed_lists_both_teams_with_tier():
    # 배정 결과 카드: 공/수 필드에 티어 + 멤버 멘션. 티어합 등 숫자는 노출 안 함.
    players = [(i, 5) for i in range(10)]
    meta = {i: (f"P{i}", "골드") for i in range(10)}
    v = views.TeamDraftView(players, meta)
    v.attack, v.defense = list(range(5)), list(range(5, 10))
    e = v._result_embed()
    assert [f.name for f in e.fields] == ["🔴 공격팀", "🔵 수비팀"]
    # embed 안 멘션은 알림 없이 @닉네임으로만 렌더된다.
    assert "골드 <@0>" in e.fields[0].value
    assert "골드 <@5>" in e.fields[1].value
    # 티어합 같은 밸런스 숫자는 화면에 넣지 않는다.
    assert "25" not in e.fields[0].value


def test_team_result_sorted_by_tier_desc():
    from bot import teams
    tiers = ["아이언", "레디언트", "골드", "다이아몬드", "브론즈"]
    players = [(i, teams.TIER_WEIGHTS[tiers[i % 5]]) for i in range(10)]
    meta = {i: (f"P{i}", tiers[i % 5]) for i in range(10)}
    v = views.TeamDraftView(players, meta)
    v.attack, v.defense = list(range(5)), list(range(5, 10))
    e = v._result_embed()
    assert e.fields[0].value.splitlines() == [
        "레디언트 <@1>", "다이아몬드 <@3>", "골드 <@2>", "브론즈 <@4>", "아이언 <@0>"]
    assert e.fields[1].value.splitlines() == [
        "레디언트 <@6>", "다이아몬드 <@8>", "골드 <@7>", "브론즈 <@9>", "아이언 <@5>"]


def test_team_result_uses_tier_emoji(monkeypatch):
    monkeypatch.setattr(views, "TIER_EMOJIS", {"골드": "<:tier_gold:1>"})
    players = [(i, 4) for i in range(10)]
    meta = {i: (f"P{i}", "골드") for i in range(10)}
    v = views.TeamDraftView(players, meta)
    v.attack, v.defense = list(range(5)), list(range(5, 10))
    e = v._result_embed()
    assert "<:tier_gold:1> <@0>" in e.fields[0].value
    assert "골드 <@" not in e.fields[0].value


def _full_profile():
    from src.profile import ProfileResult
    return ProfileResult(
        riot_id="몽실#KR1", tier=25, tier_name="불멸 2", tier_icon="http://t",
        tier_color=0xBB3D65, rr=87, leaderboard=123,
        peak_name="불멸 3", peak_season="V25 액트 II",
        games=31, wins=18, level=142, title="전장의 지배자",
        card_icon="http://c", card_wide="http://w",
        act_label="V26 액트 IV",
        stats={"kd": 1.463, "hs": 34.62, "adr": 193.4, "acs": 295.7, "games": 17},
        results=["l", "l", "w", "w", "d"])


def test_profile_embed_full():
    es = views.profile_embeds(_full_profile())
    assert len(es) == 1
    e = es[0]
    # 전적 사이트 공통 위계: 닉+레벨은 author, 티어+RR(+리더보드)은 title 최대 강조.
    assert e.author.name == "몽실#KR1  Lv.142"
    assert e.author.icon_url == "http://c"
    assert e.title == "불멸 2  87 RR  #123"
    assert e.description == ("18승 13패 (58%)\n"
                             "🟥🟥🟩🟩⬜\n"
                             "`KD 1.46` `HS 34.6%` `ADR 193` `ACS 296`")
    assert e.thumbnail.url == "http://t"      # 티어 엠블럼이 시각 중심
    assert e.image.url == "http://w"          # 카드 wideArt 배너
    assert e.colour.value == 0xBB3D65
    assert [(f.name, f.value) for f in e.fields] == [("피크 랭크", "불멸 3 (V25 액트 II)")]
    assert e.footer.text == "전장의 지배자 | V26 액트 IV"


def test_profile_embed_unranked_minimal():
    from src.profile import ProfileResult
    r = ProfileResult(riot_id="새싹#KR1", tier=0, tier_name="랭크 없음",
                      tier_icon="http://t0", tier_color=0xFFFFFF)
    es = views.profile_embeds(r)
    assert len(es) == 1
    e = es[0]
    assert e.author.name == "새싹#KR1"        # 레벨 없으면 닉만
    assert e.title == "랭크 없음"             # 언랭은 RR 표기 없음
    assert e.colour.value == views.VALORANT_RED  # 언랭 흰색 대신 브랜드색
    assert e.description is None
    assert e.fields == []
    assert e.footer.text is None


def test_profile_embed_other_player_no_self_only_info():
    # 타인 조회: 카드, 레벨, 칭호가 없으면 author 아이콘과 배너, footer 칭호 생략.
    from src.profile import ProfileResult
    r = ProfileResult(riot_id="남#KR1", tier=14, tier_name="골드 3",
                      tier_icon="http://t14", tier_color=0xECCE56, rr=12,
                      games=17, wins=6, act_label="V26 액트 IV")
    e = views.profile_embeds(r)[0]
    assert e.author.name == "남#KR1"
    assert e.author.icon_url is None
    assert e.title == "골드 3  12 RR"
    assert e.description == "6승 11패 (35%)"
    assert e.image.url is None
    assert e.footer.text == "V26 액트 IV"


class _M:
    def __init__(self, i, tier="골드"):
        self.id = i
        self.display_name = f"P{i}"
        self.roles = [type("R", (), {"name": tier})()]


class _Resp:
    def __init__(self):
        self.edited, self.sent = [], []

    async def edit_message(self, **kw):
        self.edited.append(kw)

    async def send_message(self, **kw):
        self.sent.append(kw)

    def is_done(self):
        return bool(self.edited or self.sent)


def test_team_pick_view_has_body_and_updates_count():
    import asyncio
    v = views.TeamPickView([_M(i) for i in range(12)])
    assert isinstance(v, discord.ui.LayoutView)
    assert "음성채널 12명" in str(v.to_components())
    v.sel._values = ["0", "1"]
    v.sel._selected_values = ["0", "1"]
    it = type("I", (), {"response": _Resp()})()
    asyncio.run(v._on_select(it))
    assert "제외 2명, 대상 10 / 10명" in v.body.content
    assert it.response.edited[0]["view"] is v


def test_team_pick_start_rejects_wrong_count_with_text_view():
    import asyncio
    v = views.TeamPickView([_M(i) for i in range(12)])
    it = type("I", (), {"response": _Resp()})()
    asyncio.run(v._on_start(it))
    sent = it.response.sent[0]
    assert isinstance(sent["view"], discord.ui.LayoutView) and sent["ephemeral"]


def test_expiring_layout_disables_items_on_timeout():
    import asyncio
    v = views.TeamPickView([_M(i) for i in range(12)])
    edits = []

    class _Anchor:
        async def edit_original_response(self, **kw):
            edits.append(kw)

    v.anchor = _Anchor()
    asyncio.run(v.on_timeout())
    assert v.sel.disabled and edits and edits[0]["view"] is v


def test_store_view_marks_failed_parts():
    r = StoreResult(skins=[StoreSkin("리버 밴달", None, "")], reset_unix=1000, riot_id="몽실#KR1",
                    failed=["잔액", "야시장"])
    header, skin = views.StoreView("몽실", r, owner_id=7).embeds()
    assert header.description == "<t:1000:R> | <t:1000:t>\n불러오지 못한 항목: 잔액, 야시장"
    assert skin.description == "**리버 밴달**\n가격 확인 불가"


def _http_error(status):
    from types import SimpleNamespace
    return discord.HTTPException(SimpleNamespace(status=status, reason="x"), "x")


def test_roulette_shows_result_when_a_frame_fails(monkeypatch):
    import asyncio
    v = views.MapRouletteView([{"name": "어센트", "icon": ""}, {"name": "서밋", "icon": ""}])
    edits = []

    class _Flaky:
        async def edit(self, **kw):
            edits.append(kw)
            if len(edits) == 1:
                raise _http_error(503)

    v._message = _Flaky()
    asyncio.run(v.spin())
    assert len(edits) == 2 and edits[-1]["view"] is v


def test_team_pick_double_click_starts_once(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    launched, sent = [], []

    async def _launch(message, players, meta):
        launched.append(message)

    async def _send(**kw):
        await asyncio.sleep(0)
        sent.append(kw)
        if len(sent) == 1:
            raise _http_error(503)
        return "msg"

    async def _defer():
        pass

    monkeypatch.setattr(views, "launch_draft", _launch)

    def _inter():
        r = _Resp()
        r.defer = _defer
        return SimpleNamespace(response=r, channel=SimpleNamespace(send=_send))

    async def go():
        v = views.TeamPickView([_M(i) for i in range(10)])
        try:
            await v._on_start(_inter())
        except discord.HTTPException:
            pass
        await asyncio.gather(v._on_start(_inter()), v._on_start(_inter()))  # 실패 뒤 다시 가능

    asyncio.run(go())
    assert launched == ["msg"] and len(sent) == 2


def test_button_error_notifies_user():
    import asyncio
    from types import SimpleNamespace
    maps = [{"name": "어센트", "icon": ""}]
    for v in (views.MapRouletteView(maps), views.TeamPickView([_M(0)])):
        it = SimpleNamespace(response=_Resp())
        asyncio.run(v.on_error(it, RuntimeError("x"), None))
        sent = it.response.sent[0]
        assert isinstance(sent["view"], discord.ui.LayoutView) and sent["ephemeral"]
