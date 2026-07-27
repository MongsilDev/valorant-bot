import asyncio

from bot import commands as cmds
from bot import views


# 명령이 붙인 앵커가 봇 토큰으로 편집되는 핸들인지 검증한다.
# followup(웹훅) 앵커로 되돌아가면 만료 시 버튼 비활성화가 15분 뒤 실패한다.

class _Partial:
    def __init__(self, mid):
        self.id = mid


class _Channel:
    def get_partial_message(self, mid):
        return _Partial(mid)


class _Webhook:
    """followup.send가 주는 WebhookMessage 흉내 — 토큰이 15분에 죽는 앵커."""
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

    async def _store(ck):
        return _Result()

    monkeypatch.setattr(cmds.session, "fetch_store", _store)
    view = _run(monkeypatch, "상점")
    assert isinstance(view.message, _Partial) and view.message.id == 42


def test_anchor_setter_accepts_none():
    v = _CaptureView()
    v.message = None
    assert v.message is None
