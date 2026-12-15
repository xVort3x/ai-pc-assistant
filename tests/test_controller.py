import dataclasses

import pytest

from pcassistant.bootstrap import build_services
from pcassistant.core.controller import Status
from pcassistant.core.models import ActionType, Kind, Result
from tests.helpers import FakeBackend, app, res


class Env:
    def __init__(self, tmp_path):
        self.b = FakeBackend()
        self.s = build_services(directory=tmp_path, backend=self.b, scanners=[])
        self.s.controller.clipboard = lambda t: self.b.calls.append(("clip", t))
        self.asked, self.answer = [], False
        self.s.controller.confirm = lambda r, d: (self.asked.append(r), self.answer)[1]

    def __iter__(self):                       # s, b, asked = env
        return iter((self.s, self.b, self.asked))


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def test_level1_launches_immediately_without_asking(env):
    s, b, asked = env
    out = s.controller.activate(app(r"C:\x\Chrome.lnk"))
    assert out.status is Status.LAUNCHED and not asked and len(b.calls) == 1


def test_level2_opens_without_asking(env):
    s, b, asked = env
    out = s.controller.activate(res(r"C:\x\budget.xlsx", "file_search"))
    assert out.status is Status.OPENED and not asked and len(b.calls) == 1


def test_level3_cancel_runs_nothing(env):
    s, b, asked = env
    out = s.controller.activate(res(r"C:\x\setup.exe", "file_search"))
    assert out.status is Status.CANCELLED and len(asked) == 1 and b.calls == []


def test_level3_run_anyway_runs_exactly_once(env):
    s, b, asked = env
    env.answer = True
    out = s.controller.activate(res(r"C:\x\cleanup.bat", "file_search"))
    assert out.status is Status.LAUNCHED and len(asked) == 1 and len(b.calls) == 1


def test_confirmation_crash_fails_closed(env):
    s, b, _ = env
    def boom(r, d): raise RuntimeError("ui died")
    s.controller.confirm = boom
    out = s.controller.activate(res(r"C:\x\setup.exe", "file_search"))
    assert out.status is Status.FAILED and b.calls == []


def test_admin_launch_of_trusted_app_confirms(env):
    s, b, asked = env
    out = s.controller.activate(app(r"C:\x\Chrome.lnk"), elevated=True)
    assert out.status is Status.CANCELLED and len(asked) == 1 and b.calls == []


def test_trust_laundering_blocked(env):
    """A confirmed executable must not become a trusted 'recent app'."""
    s, b, _ = env
    env.answer = True
    s.controller.activate(res(r"C:\x\setup.exe", "file_search"))
    assert s.state.recents() == []
    s.controller.activate(app(r"C:\x\Chrome.lnk"))
    assert [r.title for r in s.state.recents()] == ["App"]


def test_failed_launch_is_reported_and_not_recorded(env):
    s, b, _ = env
    b.existing = False
    out = s.controller.activate(app(r"C:\gone\x.lnk"))
    assert out.status is Status.FAILED and out.message and s.state.recents() == []


def test_copy_browse_and_url(env):
    s, b, _ = env
    assert s.controller.activate(Result("1", Kind.CALC, ActionType.COPY_TEXT, "42")).status is Status.COPIED
    assert ("clip", "42") in b.calls
    assert s.controller.activate(res(r"C:\x", "file_search", Kind.FOLDER, ActionType.BROWSE)).status is Status.BROWSED
    web = Result("w", Kind.WEB, ActionType.OPEN_URL, "https://www.google.com/search?q=a")
    assert s.controller.activate(web).status is Status.OPENED
    bad = Result("w", Kind.WEB, ActionType.OPEN_URL, "javascript:alert(1)")
    assert s.controller.activate(bad).status is Status.DENIED


@pytest.mark.parametrize("action", list(ActionType))
def test_every_action_type_yields_an_outcome(env, action):
    """Regression for 'Enter does nothing': no action type may fall through unhandled."""
    s, _, _ = env
    target = "https://x.test" if action is ActionType.OPEN_URL else r"C:\x\f.txt"
    r = Result("t", Kind.FILE, action, target, source_plugin="file_search")
    assert s.controller.activate(r).status in set(Status)
