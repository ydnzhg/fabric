"""What a reviewer runs first, tested through the web server. The clock is real, so it must work from any time of day."""
from datetime import datetime

import pytest
from conftest import new_coach
from fastapi.testclient import TestClient

import mock
from app import create_app
from channel import WebChannel
from coach import Coach


def site(tmp_path, start: str):
    clock = mock.SkipClock()
    clock.ahead = datetime.fromisoformat(start) - datetime.now()
    c = Coach(mock.SavedAI(), WebChannel(), tmp_path / "state.json", clock)
    c.s.days = mock.earlier_days(c.now.date())
    return c, TestClient(create_app(c, can_skip=True), client=("192.168.1.20", 5000))


def test_the_clock_starts_at_the_real_time():
    assert abs((mock.SkipClock()() - datetime.now()).total_seconds()) < 1


@pytest.mark.parametrize("start", ["2026-12-27T07:55", "2026-12-27T10:15", "2026-12-27T15:30", "2026-12-26T22:45", "2026-12-31T23:58"])
def test_a_reviewer_can_play_a_whole_day_from_any_time(tmp_path, start):
    c, web = site(tmp_path, start)
    post = lambda path, body=None: (r := web.post(path, json=body or {}), r.raise_for_status())[0].json()
    state = lambda: web.get("/state").json()
    post("/verify", {"code": post("/signup", {"phone": "6175550142", "consent": True})["code"]})
    assert web.post("/sample/skip").status_code == 400          # no plan yet
    note = web.get("/sample/note").content                      # the "Use the sample note" button
    plan = web.post("/plan", files={"file": ("sample.pdf", note)}).json()
    plan["tasks"][1]["days"] = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"]
    post("/plan/confirm", {"tasks": plan["tasks"], "new": True})

    def answer():
        while len(offered := state()["replies"]) > 1:
            post("/text", {"text": offered[0]})
            assert "did not understand" not in c.s.messages[-1].text
    answer()
    for _ in range(20):                                         # skip ahead, then send every reply that is offered
        post("/sample/skip")
        answer()
        if c.s.messages[-1].image and c.day.sleep_hours:        # the end of a day that had a morning text
            break
        if c.s.messages[-1].image:
            continue
    assert c.day.sleep_hours == 5 and c.hhmm == "20:00" and state()["sample"]["skipped"]
    assert c.day.tasks[0].status == "done" and c.day.tasks[1].minutes_done == 20
    assert any("call the clinic today" in n for d in c.s.days.values() for n in d.coach_notes)
    assert web.get(f"/cards/{c.s.messages[-1].image}").content.startswith(b"\x89PNG")
    post("/text", {"text": mock.EMERGENCY})
    assert "call 911 now" in state()["messages"][-1]["text"]
    assert web.post("/sample/skip").status_code == 400          # paused until START


def test_the_code_is_shown_only_when_it_cannot_be_texted(tmp_path):
    here, other = ("127.0.0.1", 5000), ("192.168.1.20", 5000)

    def shown(to_phone, can_skip, client):
        c = new_coach(mock.SavedAI(), tmp_path / f"{to_phone}{can_skip}{client[0]}")
        c.signup("6175550142", True)
        c.verify(c.s.code.value)                                # a known number, so any device may ask for a code
        c.last_code_at, c.channel.to_phone, c.clock.ahead = 0, to_phone, 0
        web = TestClient(create_app(c, can_skip), client=client)
        return web.post("/signup", json={"phone": "6175550142", "consent": True}).json()["code"] is not None
    assert shown(False, True, other) and shown(False, False, here)
    assert not shown(False, False, other)                       # saved data does not open from another device
    assert not shown(True, True, here) and not shown(True, False, here)


def test_real_use_has_no_sample_tools(tmp_path):
    c = new_coach(mock.SavedAI(), tmp_path)
    web = TestClient(create_app(c), client=("127.0.0.1", 5000))
    web.post("/verify", json={"code": web.post("/signup", json={"phone": "6175550142", "consent": True}).json()["code"]})
    now = web.get("/state").json()
    assert now["sample"] is None and now["replies"] == [] and now["messages"]
    assert web.post("/sample/skip").status_code in (404, 405)
