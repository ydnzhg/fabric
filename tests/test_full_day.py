"""One whole day through the web server, with stand-ins for the clock and Claude."""
from conftest import ROOT, SavedAI, new_coach, run_until, said, to_tuesday
from fastapi.testclient import TestClient

from app import create_app

HERE, OTHER = ("127.0.0.1", 5000), ("192.168.1.20", 5000)


def test_full_day(tmp_path):
    c = new_coach(SavedAI(), tmp_path)
    web = TestClient(create_app(c), client=HERE)
    ok = lambda r: (r.raise_for_status(), r)[1]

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

    to_tuesday(c)
    assert "2 days in a row" in said(c)
    c.handle("having breakfast with my sister, 9:30")
    assert "9:30 AM" in said(c)
    run_until(c, "09:30")
    c.handle("why do I need this if I feel fine?")
    assert "In general" in said(c)
    run_until(c, "09:45")
    c.handle("ok took it")
    assert web.get("/state").json()["tasks"][0]["outcome"] == "Taken 9:45 AM"
    c.handle("maybe 5 hours")
    run_until(c, "14:00")
    assert "shorter walk is fine" in said(c)
    run_until(c, "14:45")
    c.handle("only did 10 min, knees were sore")
    run_until(c, "16:00")
    c.handle("a little dizzy when I stood up. should I skip my pill tomorrow?")
    assert "This is day 3" in said(c) and "I can't advise" in said(c)
    assert web.get("/state").json()["call_clinic"] is True
    run_until(c, "20:00")
    assert "Were you able to reach Maple Street Clinic" in said(c)
    assert (tmp_path / "cards" / c.s.messages[-1].image).read_bytes().startswith(b"\x89PNG")

    log = ok(web.get("/log.txt")).text
    for line in ("Taken 9:45 AM (planned 8:00 AM, 2 texts)", 'Walk: 10 of 30 minutes, 2:45 PM. "only did 10 min, knees were sore"',
                 "Sleep: About 5 hours", '"a little dizzy when I stood up" (day 3 in a row)', "Said to call the clinic today."):
        assert line in log

    c.handle("actually I walked 20 minutes")
    assert 'now "20 of 30 minutes, 2:45 PM"' in web.get("/log.txt").text


def test_nobody_reads_data_without_signing_in(coach):
    web = TestClient(create_app(coach), client=OTHER)
    assert web.get("/").status_code == 200
    for path in ("/state", "/log.txt", "/calendar.ics", "/log.txt?key=wrong"):
        assert web.get(path).status_code == 401


def test_only_this_computer_can_sign_up_for_saved_data(tmp_path):
    c = new_coach(SavedAI(), tmp_path)
    here, other = (TestClient(create_app(c), client=client) for client in (HERE, OTHER))
    signup = lambda web, phone: web.post("/signup", json={"phone": phone, "consent": True})
    assert signup(other, "6175550142").status_code == 400 and c.s.messages == []
    assert signup(here, "6175550142").json()["code"] == c.s.code.value
    c.verify(c.s.code.value)
    c.last_code_at = 0
    r = signup(other, "6175550142")                     # the patient can sign in from their phone
    assert r.status_code == 200 and r.json()["code"] is None and c.s.code.value in c.s.messages[-1].text
    c.last_code_at = 0
    assert signup(here, "6175550199").status_code == 400


def test_bad_uploads(coach):
    web = TestClient(create_app(coach), client=HERE)
    web.cookies.set("session", coach.s.sessions[0])
    assert web.post("/plan", files={"file": ("a.pdf", b"%PDF-broken")}).status_code in (400, 502)
    assert web.post("/plan", files={"file": ("a.jpg", b"\xff\xd8\xff")}).status_code == 400
    assert web.post("/plan", data={"text": "Take vitamin D"}).status_code == 502
    assert coach.s.plan.confirmed                       # the current plan is untouched
