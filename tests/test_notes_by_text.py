"""Sending the doctor's note as a text, a photo, or a PDF, and the sample data in samples/README.md."""
import io
import re

import pytest
from conftest import ROOT, SAMPLE, FakeAI, SavedAI, new_coach, said, sign_in
from fastapi.testclient import TestClient
from PIL import Image

import documents
import hosted
import mock
import rules
from app import create_app

SAMPLES = ROOT / "samples"


def newcomer(tmp_path, ai=None):
    return sign_in(new_coach(ai or SavedAI(), tmp_path))


@pytest.mark.parametrize("file", [None, "maya_instructions.pdf", "maya_instructions.png", "maya_instructions.txt"])
def test_a_note_sent_by_text_becomes_a_plan_only_after_yes(tmp_path, file):
    c = newcomer(tmp_path)
    c.handle(SAMPLE if not file else "", (SAMPLES / file).read_bytes() if file else None)
    assert "I read your note from Dr. Lee" in said(c) and "Which 5 days" in said(c)
    assert "Lisinopril" not in said(c)                              # a text can show on a lock screen
    c.handle("yes")
    assert "Which 5 days" in said(c) and not c.s.plan.confirmed      # days first
    c.handle("mon tues wed")
    assert "you picked 3" in said(c) and not c.s.plan.confirmed
    c.handle("Yes!")
    assert c.s.plan.confirmed and c.s.draft is None and c.s.plan.tasks[1].days == ["MO", "TU", "WE"]
    assert "instructions are added" in said(c) and "website shows the full plan" in said(c)


def test_no_leaves_it_out(tmp_path):
    c = newcomer(tmp_path)
    c.handle(SAMPLE)
    c.handle("no, that's not mine")
    assert "did not add it" in said(c) and c.s.draft is None and not c.s.plan.confirmed


def test_yes_to_a_reminder_does_not_accept_a_new_plan(coach):
    coach.handle(SAMPLE)
    coach.handle("every day")
    coach._send("It's time for your morning medicine. Have you had today's yet?")
    old = coach.s.plan
    coach.handle("yes")
    assert coach.s.plan is old and coach.s.draft                    # that "yes" was about the medicine


def test_a_file_we_cannot_use_says_what_to_do(tmp_path):
    c = newcomer(tmp_path)
    blank = io.BytesIO()
    Image.new("RGB", (50, 50)).save(blank, "PNG")
    for data, hint in ((blank.getvalue(), "Try the sample doctor"), (b"\xff\xfe\x00", "send a photo"), (b"%PDF-broken", "could not open that PDF"),
                       (b"x" * (documents.MAX_FILE + 1), "larger than 10 MB")):
        c.handle("", data)
        assert hint in said(c) and c.s.draft is None


@pytest.mark.parametrize("text,note", [
    (SAMPLE, True), ("Amoxicillin 500 mg. Take one capsule 3 times a day.", True),
    ("Take one tablet daily. Call 911 for chest pain or trouble breathing. Follow up with the clinic in two weeks for a check.", True),
    ("I have chest pain and I took 10 mg this morning, it is getting worse and my arm feels weak, what should I do now", False),
    ("chest pain, took 10 mg", False), ("I took my tablet", False), ("Hi Sage", False), ("Should I take my pill?", False)])
def test_a_patient_in_trouble_is_never_mistaken_for_a_note(text, note):
    assert rules.looks_like_note(text, has_plan=False) is note


def test_a_note_that_mentions_an_emergency_still_says_when_to_call(tmp_path):
    c = newcomer(tmp_path)
    c.handle("Take one tablet daily. Call 911 for chest pain or trouble breathing. Follow up with the clinic in two weeks for a check.")
    assert "right now, call 911" in said(c) and c.s.paused is None
    c.handle("I have chest pain", (SAMPLES / "maya_instructions.png").read_bytes())
    assert "call 911 now" in said(c)                                # words sent with a photo are checked too


def test_safety_works_before_there_is_a_plan(tmp_path):
    c = newcomer(tmp_path, FakeAI(down=True))
    c.handle("I fell in the bathroom")
    assert "call your clinic today" in said(c)


@pytest.mark.parametrize("text,days", [
    ("Mon Wed Fri", "MO WE FR"), ("monday, tues & thurs", "MO TU TH"), ("Monday to Friday", "MO TU WE TH FR"), ("sat-mon", "MO SA SU"),
    ("weekdays", "MO TU WE TH FR"), ("weekends", "SA SU"), ("every day", "MO TU WE TH FR SA SU"),
    ("every day except Sunday", "MO TU WE TH FR SA"), ("whenever we can", "")])
def test_days(text, days):
    assert rules.read_days(text) == days.split()


def test_a_photo_sent_on_the_messages_page():
    web = TestClient(hosted.HostedSite(create_app))
    web.post("/verify", json={"code": web.post("/signup", json={"phone": "4155550123", "consent": True}).json()["code"]})
    assert web.post("/text/file", files={"file": (SAMPLES / "maya_instructions.png").read_bytes()}).status_code == 200
    for text in ("weekdays", "yes"):
        web.post("/text", json={"text": text})
    now = web.get("/state").json()
    assert "instructions are added" in now["messages"][-1]["text"] and now["plan"]["confirmed"]


def sample_lines() -> list[str]:
    return re.findall(r"^- `(.+?)`", (SAMPLES / "README.md").read_text(), re.M)


def test_every_line_of_the_sample_data_works_without_a_key(tmp_path):
    """In the order it is written, through the Messages tab."""
    page = (SAMPLES / "README.md").read_text()
    note = re.search(r"```text\n(.+?)```", page, re.S)[1]
    c = new_coach(SavedAI(), tmp_path)
    c.s.days = mock.earlier_days(c.now.date())
    web = TestClient(create_app(c), client=("127.0.0.1", 5000))
    web.post("/verify", json={"code": web.post("/signup", json={"phone": "6175550142", "consent": True}).json()["code"]})
    lines = sample_lines()
    assert len(lines) >= 18
    c.clock.next_minute = lambda: None
    from conftest import run_until, to_tuesday
    for line in [" ".join(note.split()), *lines]:                   # a one-line box drops the line breaks
        if line.startswith("having breakfast"):
            to_tuesday(c)
        if line.startswith("only did"):
            run_until(c, "14:00")
        before = len(c.s.messages)
        web.post("/text", json={"text": line})
        assert len(c.s.messages) == before + 2, line
        assert not re.search("did not understand|not sure what you mean|could not read that|good question for", said(c)), (line, said(c))
        for start, expected in (("a little dizzy", "This is day 3"), ("I have chest", "call 911 now"), ("I took 2", "Poison Control"),
                                ("Should I skip", "can't advise"), ("I fell", "call Maple Street"), ("yes", "instructions are added")):
            if line.startswith(start):
                assert expected in said(c)
    assert c.day.tasks[0].status == "done" and c.day.tasks[1].minutes_done == 20 and c.s.paused is None


@pytest.mark.parametrize("kind,name,quote,time", [
    ("medicine", "Morning medicine, one tablet with breakfast", "Take one tablet with breakfast and one with dinner.", "08:00"),
    ("medicine", "Evening medicine, one tablet with dinner", "Take one tablet with breakfast and one with dinner.", "18:00"),
    ("medicine", "Midday medicine", "Take one after every meal.", "12:00"), ("medicine", "Medicine", "Take one tablet at bedtime.", "21:00"),
    ("medicine", "Medicine", "Take one tablet daily.", "08:00"), ("activity", "Walk", "Walk for 15 minutes after dinner.", "18:00"),
    ("activity", "Walk", "Walk 30 minutes, 5 days a week.", "14:00")])
def test_a_part_of_the_day_sets_the_starting_time(kind, name, quote, time):
    assert rules.starting_time(kind, name, quote) == time
