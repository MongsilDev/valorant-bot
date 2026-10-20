import asyncio

from bot import commands as cmds
from bot import views


# 명령이 저장한 앵커가 봇 토큰으로 편집되는 핸들인지 검증한다.
# followup(웹훅) 앵커로 되돌아가면 만료 시 버튼 비활성화가 15분 뒤 실패한다.

class _Partial:
    def __init__(self, mid):
        self.id = mid


class _Channel:
    def get_partial_message(self, mid):
        return _Partial(mid)


class _Webhook:
    """followup.send가 반환하는 WebhookMessage 흉내: 토큰이 15분에 만료되는 앵커."""
    id = 42
    channel = _Channel()


class _Tree:
    def __init__(self):
        self.cmds = {}

    def command(self, name, description=None):
        def deco(fn):
            self.cmds[name] = fn
            return fn
        return deco

    def error(self, fn):
        return fn


class _Response:
    async def defer(self, ephemeral=False):
        pass


class _Followup:
    async def send(self, **kw):
        return _Webhook()


class _User:
    id = 7
    display_name = "몽실"


class _Interaction:
    response = _Response()
    followup = _Followup()
    user = _User()


class _DB:
    async def exists(self, uid):
        return True

    async def load_cookies(self, uid):
        return ["ck"], b"ref"

    async def refresh_cookies(self, uid, cookies, ref):
        pass

    async def save_identity(self, uid, puuid, riot_id, shard):
        pass


class _CaptureView(views._ExpiringView):
    last = None

    def __init__(self, *a, **k):
        super().__init__()
        _CaptureView.last = self

    async def spin(self, animate=True):
        pass

    def embeds(self):
        return []


def _run(monkeypatch, name):
    tree = _Tree()
    cmds.setup_commands(tree, _DB())
    monkeypatch.setattr(cmds.views, "MapRouletteView", _CaptureView)
    monkeypatch.setattr(cmds.views, "StoreView", _CaptureView)
    asyncio.run(tree.cmds[name](_Interaction()))
    return _CaptureView.last


def test_map_command_anchor_is_bot_editable(monkeypatch):
    async def _maps():
        return [{"name": "어센트"}]

    monkeypatch.setattr(cmds.session, "fetch_maps", _maps)
    view = _run(monkeypatch, "맵추첨")
    assert isinstance(view.message, _Partial) and view.message.id == 42


def test_store_command_anchor_is_bot_editable(monkeypatch):
    class _Result:
        cookies = []
        puuid = "PU"
        riot_id = "몽실#KR1"
        shard = "kr"

    async def _store(ck):
        return _Result()

    monkeypatch.setattr(cmds.session, "fetch_store", _store)
    view = _run(monkeypatch, "상점")
    assert isinstance(view.message, _Partial) and view.message.id == 42


def test_anchor_setter_accepts_none():
    v = _CaptureView()
    v.message = None
    assert v.message is None


# ---- /랭크 ----

class _RankResponse:
    def __init__(self):
        self.sent = []       # (뷰 텍스트, ephemeral)
        self.deferred = False

    async def defer(self, ephemeral=False):
        self.deferred = True

    async def send_message(self, view=None, ephemeral=False, **kw):
        self.sent.append((str(view.to_components()) if view else "", ephemeral))


class _RankFollowup:
    def __init__(self):
        self.sent = []

    async def send(self, **kw):
        self.sent.append(kw)
        return _Webhook()


class _Member:
    def __init__(self, uid):
        self.id = uid
        self.display_name = f"유저{uid}"


class _RankInteraction:
    def __init__(self, uid=7):
        self.response = _RankResponse()
        self.followup = _RankFollowup()
        self.user = _Member(uid)
        self.deleted = False

    async def delete_original_response(self):
        self.deleted = True


class _RankDB:
    def __init__(self, linked=(7,), idents=None):
        self.linked = set(linked)
        self.idents = idents or {}
        self.saved = []

    async def exists(self, uid):
        return uid in self.linked

    async def load_cookies(self, uid):
        return ["ck"], b"ref"

    async def refresh_cookies(self, uid, cookies, ref):
        pass

    async def identity(self, uid):
        return self.idents.get(uid)

    async def save_identity(self, uid, puuid, riot_id, shard):
        self.saved.append((uid, puuid, riot_id, shard))


def _rank_cmd(db):
    tree = _Tree()
    cmds.setup_commands(tree, db)
    return tree.cmds["랭크"]


def test_rank_requires_link():
    it = _RankInteraction(uid=99)  # 미연동
    asyncio.run(_rank_cmd(_RankDB())(it))
    assert "먼저 `/계정`" in it.response.sent[0][0]
    assert it.response.sent[0][1] is True  # ephemeral


def test_rank_both_options_rejected(monkeypatch):
    called = {"n": 0}

    async def _boom(*a, **k):
        called["n"] += 1

    monkeypatch.setattr(cmds.session, "fetch_profile", _boom)
    it = _RankInteraction()
    asyncio.run(_rank_cmd(_RankDB())(it, 대상=_Member(8), 닉네임="a#b"))
    assert "하나만" in it.response.sent[0][0]
    assert called["n"] == 0


def test_rank_mention_not_linked():
    it = _RankInteraction()
    asyncio.run(_rank_cmd(_RankDB(linked=(7,)))(it, 대상=_Member(8)))
    assert "`/계정`에서 로그인한 유저만 조회할 수 있습니다" in it.response.sent[0][0]


def test_rank_mention_before_backfill():
    it = _RankInteraction()
    db = _RankDB(linked=(7, 8))  # 연동은 됐지만 identity 백필 전
    asyncio.run(_rank_cmd(db)(it, 대상=_Member(8)))
    assert "한 번 사용한 유저만 조회할 수 있습니다" in it.response.sent[0][0]


def test_rank_nickname_format():
    it = _RankInteraction()
    asyncio.run(_rank_cmd(_RankDB())(it, 닉네임="태그없는닉"))
    assert "이름#태그" in it.response.sent[0][0]


def test_rank_self_backfills_and_sends_embeds(monkeypatch):
    from src.profile import ProfileResult
    got = {}

    async def _profile(cookies, **kw):
        got.update(kw or {"self": True})
        return ProfileResult(riot_id="몽실#KR1", puuid="PU", shard="kr",
                             tier=24, tier_name="불멸 1", cookies=[{"name": "ssid"}])

    monkeypatch.setattr(cmds.session, "fetch_profile", _profile)
    it = _RankInteraction()
    db = _RankDB()
    asyncio.run(_rank_cmd(db)(it))
    assert it.response.deferred
    assert db.saved == [(7, "PU", "몽실#KR1", "kr")]  # 본인 조회 백필
    assert "embeds" in it.followup.sent[0]


def test_rank_mention_passes_identity(monkeypatch):
    from src.profile import ProfileResult
    got = {}

    async def _profile(cookies, **kw):
        got.update(kw)
        return ProfileResult(riot_id="남#KR1", puuid="P8", shard="ap")

    monkeypatch.setattr(cmds.session, "fetch_profile", _profile)
    it = _RankInteraction()
    db = _RankDB(linked=(7, 8), idents={8: ("P8", "남#KR1", "ap")})
    asyncio.run(_rank_cmd(db)(it, 대상=_Member(8)))
    assert got == {"puuid": "P8", "shard": "ap"}
    assert db.saved == []  # 타인 조회는 백필 안 함


def test_rank_mention_heals_bad_stored_shard(monkeypatch):
    from src.profile import ProfileResult

    async def _profile(cookies, **kw):
        return ProfileResult(riot_id="남#KR1", puuid="P8", shard="ap")

    monkeypatch.setattr(cmds.session, "fetch_profile", _profile)
    it = _RankInteraction()
    db = _RankDB(linked=(7, 8), idents={8: ("P8", "남#KR1", "jp1")})
    asyncio.run(_rank_cmd(db)(it, 대상=_Member(8)))
    assert db.saved == [(8, "P8", "남#KR1", "ap")]


def test_rank_technical_error_hides_details(monkeypatch):
    async def _profile(cookies, **kw):
        raise cmds.session.StoreError("https://pd.jp1.a.pvp.net/secret-url")

    monkeypatch.setattr(cmds.session, "fetch_profile", _profile)
    it = _RankInteraction()
    asyncio.run(_rank_cmd(_RankDB())(it))
    text = str(it.followup.sent[0]["view"].to_components())
    assert "pvp.net" not in text and "다시 시도해주세요" in text


def test_rank_expired_session(monkeypatch):
    async def _profile(cookies, **kw):
        raise cmds.session.SessionExpired("만료")

    monkeypatch.setattr(cmds.session, "fetch_profile", _profile)
    it = _RankInteraction()
    asyncio.run(_rank_cmd(_RankDB())(it))
    assert it.deleted  # 공개 defer 흔적 제거
    assert it.followup.sent[0]["ephemeral"] is True


class _LoginInteraction:
    def __init__(self):
        self.response = _RankResponse()
        self.user = _Member(7)
        self.edits = []

    async def edit_original_response(self, **kw):
        self.edits.append(kw)


def test_login_failure_shows_message(monkeypatch):
    async def _boom():
        raise RuntimeError("QR 세션 생성 실패")

    monkeypatch.setattr(cmds.session, "start_login", _boom)
    it = _LoginInteraction()
    asyncio.run(cmds._do_login(it, _RankDB()))
    text = str(it.edits[-1]["view"].to_components())
    assert "로그인하지 못했습니다" in text and "QR 세션" not in text


def test_login_exchange_failure_closes_session(monkeypatch):
    closed = []

    class _Sess:
        def close(self):
            closed.append(True)

    async def _start():
        return _Sess(), {"qr_png": b"png", "sdk_sid": "s"}

    async def _poll(sess, sid):
        return "TOKEN"

    async def _exchange(token):
        raise cmds.session.StoreError("ssid 획득 실패")

    async def _sleep(_):
        pass

    monkeypatch.setattr(cmds.session, "start_login", _start)
    monkeypatch.setattr(cmds.session, "poll_login", _poll)
    monkeypatch.setattr(cmds.session, "exchange", _exchange)
    monkeypatch.setattr(cmds.asyncio, "sleep", _sleep)
    it = _LoginInteraction()
    asyncio.run(cmds._do_login(it, _RankDB()))
    assert closed == [True]
    assert "로그인하지 못했습니다" in str(it.edits[-1]["view"].to_components())
