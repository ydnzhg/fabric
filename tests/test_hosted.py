"""The hosted site: visitors stay apart, limits hold, and nothing is kept."""
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from conftest import ROOT, SAMPLE
from fastapi.testclient import TestClient

import hosted
from ai import AIError, AISetupError
from app import create_app
from mock import SavedAI


class PaidAI(SavedAI):
    """Counts calls, as if each one cost money."""
    live, calls, broken = True, 0, None

    def read_reply(self, *args):
        self.calls += 1
        if self.broken:
            raise self.broken
        return super().read_reply("took it", "", args[2])

    def write_reply(self, *args):
        self.calls += 1
        return "Tell me more."


def site(per_day=100, ai=None):
    return hosted.HostedSite(create_app, ai or PaidAI(), hosted.Budget(per_day))


def visit(s, phone="6175550142", zone="America/New_York", url="http://testserver"):
    web = TestClient(s, base_url=url, headers={"X-Time-Zone": zone})
    code = web.post("/signup", json={"phone": phone, "consent": True}).json()["code"]
    assert web.post("/verify", json={"code": code}).status_code == 200
    return web


def with_plan(web):
    plan = web.post("/plan", data={"text": SAMPLE}).json()
    plan["tasks"][1]["days"] = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"]
    assert web.post("/plan/confirm", json={"tasks": plan["tasks"], "new": True}).status_code == 200
    return web


def test_visitors_never_see_each_other():
    s = site()
    a, b, stranger = with_plan(visit(s, "6175550142")), visit(s, "6175550199"), TestClient(s)
    a.post("/text", json={"text": "I have chest pain"})
    assert "chest pain" in str(a.get("/state").json()["messages"]) and a.get("/state").json()["phone"].endswith("0142")
    now = b.get("/state").json()
    assert now["phone"].endswith("0199") and "chest pain" not in str(now["messages"]) + now["log"] and not now["plan"]["confirmed"]
    assert stranger.get("/").status_code == 200 and stranger.get("/state").status_code == 401
    key = a.get("/state").json()["file_key"]
    assert "chest pain" in a.get(f"/log.txt?key={key}").text
    assert stranger.get(f"/log.txt?key={key}").status_code == 401 and "chest pain" not in b.get("/log.txt").text
    stranger.cookies.set("session", a.cookies["session"])
    assert stranger.get("/state").status_code == 401


def test_the_limits_stop_paid_calls_but_not_safety():
    ai = PaidAI()
    s = site(per_day=hosted.PLAN_COST + 2, ai=ai)
    a = with_plan(visit(s))
    first = next(iter(s.visitors.values())).coach
    assert first.ai.live
    for _ in range(4):
        a.post("/text", json={"text": "in my own words"})
    assert ai.calls == 2 and not first.ai.live
    b = visit(s, "6175550199")
    assert not any(v.coach.ai.live for v in s.visitors.values())     # the daily limit is shared
    with_plan(b)                                            # the sample note still works
    b.post("/text", json={"text": "I have chest pain"})
    assert "call 911 now" in b.get("/state").json()["messages"][-1]["text"]


def test_one_visitor_cannot_use_everything():
    limited = hosted.LimitedAI(PaidAI(), hosted.Budget(100), per_visitor=2)
    for _ in range(2):
        limited.read_reply("in my own words", "", None)
    with pytest.raises(AIError):
        limited.read_reply("in my own words", "", None)
    assert limited.budget.used == 2


def test_a_broken_key_is_not_shown_to_visitors():
    ai = PaidAI()
    ai.extract_plan = lambda *a: (_ for _ in ()).throw(AISetupError("bad key"))
    r = visit(site(ai=ai)).post("/plan", data={"text": "Take vitamin D"})
    assert r.status_code == 502 and "KEY" not in r.text and "key" not in r.text


def test_each_visitor_gets_their_own_time():
    s = site()
    for zone in ("Asia/Tokyo", "America/Los_Angeles"):
        shown = datetime.fromisoformat(visit(s, zone=zone).get("/state").json()["now"])
        assert abs((datetime.now(ZoneInfo(zone)).replace(tzinfo=None) - shown).total_seconds()) < 90
    assert visit(s, zone="../../etc/passwd").get("/state").status_code == 200


def test_start_over_and_forgetting(monkeypatch):
    s = site()
    a, b = visit(s), visit(s, "6175550199")
    folders = [v.coach.path.parent for v in s.visitors.values()]
    a.post("/start-over", json={})
    assert a.get("/state").status_code == 401 and not folders[0].exists() and b.get("/state").status_code == 200
    list(s.visitors.values())[0].last_seen = time.time() - hosted.KEEP_SECONDS - 1
    s.tick()
    assert not s.visitors and not folders[1].exists()
    monkeypatch.setattr(hosted, "MAX_VISITORS", 2)
    for i in range(4):
        last = visit(s, f"617555010{i}")
    assert len(s.visitors) == 2 and last.get("/state").status_code == 200


def test_due_texts_go_out_and_a_busy_visitor_does_not_block_others():
    s = site()
    a, b = with_plan(visit(s)), with_plan(visit(s, "6175550199"))
    one, two = (v.coach for v in s.visitors.values())
    from threading import Thread
    Thread(target=one.lock.acquire).start()                 # as if a slow AI call were running
    for c in (one, two):
        while c.hhmm != "08:00":
            c.clock.next_minute()
    before = len(one.s.messages), len(two.s.messages)
    s.tick()
    assert len(one.s.messages) == before[0] and len(two.s.messages) == before[1] + 1


def test_big_uploads_and_secure_cookies():
    s = site()
    web = visit(s, url="https://testserver")
    assert web.post("/plan", files={"file": ("a.txt", b"x" * (hosted.MAX_BODY + 1))}).status_code == 413
    assert web.post("/plan", data={"text": "x" * 30_000}).status_code == 400
    r = TestClient(s, base_url="https://testserver").post("/signup", json={"phone": "6175550142", "consent": True})
    assert all(word in r.headers["set-cookie"] for word in ("HttpOnly", "Secure", "SameSite=Lax"))


def test_the_public_page_says_so():
    assert "data-public" in TestClient(site()).get("/").text
    assert "sk-ant" not in (ROOT / "render.yaml").read_text()
