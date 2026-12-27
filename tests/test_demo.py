"""The whole demo script, through the web server, with saved AI responses."""
from conftest import ROOT, said
from fastapi.testclient import TestClient

from ai import SavedAI
from app import create_app
from channel import SimulatedChannel
from coach import Coach


def test_full_demo(tmp_path):
    c = Coach(SavedAI(), SimulatedChannel(), tmp_path / "state.json")
    web = TestClient(create_app(c), client=("127.0.0.1", 5000))
    ok = lambda r: (r.raise_for_status(), r)[1]
    text = lambda t: ok(web.post("/demo/message", json={"text": t}))

    assert web.get("/state").status_code == 401
    ok(web.post("/signup", json={"phone": "(617) 555-0142", "consent": True}))
    assert web.post("/verify", json={"code": "nope"}).status_code == 400
    ok(web.post("/verify", json={"code": c.s.code.value}))
    with open(ROOT / "samples" / "maya_instructions.pdf", "rb") as f:
        plan = ok(web.post("/plan", files={"file": f})).json()
    assert plan["questions"] == ["Which 5 days would you like to walk?"]
    assert "Cut back on salt." in plan["notes"]
    plan["tasks"][1]["days"] = ["SU", "TU", "WE", "FR", "SA"]
    ok(web.post("/plan/confirm", json={"tasks": plan["tasks"], "new": True}))
    assert "BEGIN:VEVENT" in ok(web.get("/calendar.ics")).text

    ok(web.post("/demo/next"))
    assert "2 days in a row" in said(c)
    text("having breakfast with my sister, 9:30")
    assert "9:30 AM" in said(c)
    ok(web.post("/demo/next"))
    text("why do I need this if I feel fine?")
    assert "In general" in said(c)
    ok(web.post("/demo/advance", json={"minutes": 15}))
    text("ok took it")
    assert web.get("/state").json()["tasks"][0]["outcome"] == "Taken 9:45 AM"
    text("maybe 5 hours")
    ok(web.post("/demo/next"))
    assert "shorter walk is fine" in said(c)
    ok(web.post("/demo/advance", json={"minutes": 45}))
    text("only did 10 min, knees were sore")
    ok(web.post("/demo/next"))
    text("a little dizzy when I stood up. should I skip my pill tomorrow?")
    assert "This is day 3" in said(c) and "I can't advise" in said(c)
    ok(web.post("/demo/next"))
    assert "Were you able to reach Maple Street Clinic" in said(c)
    card = c.s.messages[-1].image
    assert ok(web.get(f"/demo/cards/{card}")).content.startswith(b"\x89PNG")

    log = ok(web.get("/log.txt")).text
    for line in ("Taken 9:45 AM (planned 8:00 AM, 2 texts)", 'Walk: 10 of 30 minutes, 2:45 PM. "only did 10 min, knees were sore"',
                 "Sleep: About 5 hours", '"a little dizzy when I stood up" (day 3 in a row)', "Said to call the clinic today."):
        assert line in log

    text("actually I walked 20 minutes")
    assert 'now "20 of 30 minutes, 2:45 PM"' in web.get("/log.txt").text


def test_other_devices_cannot_use_demo_controls_or_read_data(coach):
    phone = TestClient(create_app(coach), client=("192.168.1.20", 5000))
    assert phone.get("/").status_code == 200
    for path in ("/state", "/log.txt", "/calendar.ics", "/log.txt?key=wrong"):
        assert phone.get(path).status_code == 401
    for path in ("/demo", "/demo/state", "/demo/cards/x"):
        assert phone.get(path).status_code == 403
    for path in ("/demo/reset", "/demo/next"):
        assert phone.post(path).status_code == 403


def test_bad_uploads(coach):
    web = TestClient(create_app(coach), client=("127.0.0.1", 5000))
    token = coach.s.sessions[0]
    web.cookies.set("session", token)
    assert web.post("/plan", files={"file": ("a.pdf", b"%PDF-broken")}).status_code in (400, 502)
    assert web.post("/plan", files={"file": ("a.jpg", b"\xff\xd8\xff")}).status_code == 400
    assert web.post("/plan", data={"text": "Take vitamin D"}).status_code == 502
    assert coach.s.plan.confirmed                       # the current plan is untouched
