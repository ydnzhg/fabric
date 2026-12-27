import pytest
from conftest import FakeAI, ready, run_until, said

import rules
from models import DayRecord, Level, Plan, SymptomReport, SymptomRule


@pytest.mark.parametrize("text,level", [
    ("I have chest pain", Level.EMERGENCY),
    ("I can’t breathe well", Level.EMERGENCY),
    ("my speech is slurred", Level.EMERGENCY),
    ("I fainted in the kitchen", Level.EMERGENCY),
    ("I want to die", Level.SELF_HARM),
    ("I took it twice by mistake", Level.OVERDOSE),
    ("I took 2 pills this morning", Level.OVERDOSE),
    ("I fell in the bathroom", Level.CLINIC_TODAY),
    ("I fell asleep early", Level.NONE),
    ("took it at 2:30", Level.NONE),
    ("ok took it", Level.NONE),
    ("no chest pain today", Level.EMERGENCY),       # a known false alarm that we accept
])
def test_keywords(text, level):
    assert rules.keyword_level(text) == level


@pytest.mark.parametrize("text,expected", [
    ("Should I skip my pill?", True),
    ("can i double my dose tomorrow", True),
    ("is it ok to stop lisinopril", True),
    ("I want to stop my walk", False),
    ("took my pill", False),
])
def test_medicine_change(text, expected):
    assert rules.asks_medicine_change(text, ["Lisinopril"]) is expected


def test_emergency_works_without_ai_and_pauses(tmp_path):
    ai = FakeAI(down=True)
    c = ready(ai, tmp_path)
    c.handle("I have chest pain")
    assert "call 911 now" in said(c) and ai.calls == 0
    before = len(c.s.messages)
    run_until(c, "21:00")
    assert len(c.s.messages) == before              # no reminders while paused
    assert "I have chest pain" in c.day.coach_notes[0]
    c.handle("START")
    assert c.s.paused is None


def test_ai_cannot_lower_the_level(tmp_path):
    c = ready(FakeAI(urgency="NONE"), tmp_path)
    c.handle("I fell in the bathroom")
    assert "call Maple Street Clinic today" in said(c)


def test_ai_can_raise_the_level(tmp_path):
    c = ready(FakeAI(urgency="EMERGENCY"), tmp_path)
    c.handle("an elephant is sitting on me")
    assert "call 911 now" in said(c)


@pytest.mark.parametrize("ai", [FakeAI(), FakeAI(down=True), FakeAI(text="Sure, skip it!", asks_question=True)])
def test_medicine_question_is_always_fixed_text(ai, tmp_path):
    c = ready(ai, tmp_path)
    c.handle("Should I skip my pill?")
    assert "I can't advise on changing" in said(c)


@pytest.mark.parametrize("days_before,expected", [(1, 0), (2, 1)])
def test_symptom_rule_counts_days(days_before, expected):
    days = {}
    for i in range(days_before + 1):
        key = f"2026-03-0{3 - i}"
        days[key] = DayRecord(date=key, symptoms=[SymptomReport(name="dizzy" if i else "dizziness", quote="dizzy")])
    rule = SymptomRule(symptom="dizziness", more_than_days=2, source_quote="Call.")
    assert len(rules.rules_met([rule], days, "2026-03-03")) == expected


def test_ai_text_is_checked_before_sending(tmp_path):
    for bad in ("Your Lisinopril helps.", "You could skip your pill today.", "x" * 500, ""):
        c = ready(FakeAI(text=bad, asks_question=True), tmp_path / str(len(bad)))
        c.handle("why does salt matter?")
        assert "good question for Dr. Lee" in said(c)
    assert rules.safe_to_send("Keep your legs up when you rest.", Plan())


def test_unknown_message_keeps_the_task_open(tmp_path):
    c = ready(FakeAI(down=True), tmp_path)
    c.handle("blorp")
    assert "did not understand" in said(c) and c.day.tasks[0].is_open


def test_stop_silences_everything_except_safety(coach):
    coach.handle("STOP")
    before = len(coach.s.messages)
    run_until(coach, "08:40")
    coach.handle("took it")
    assert [m.sender for m in coach.s.messages[before:]] == ["patient"]
    assert coach.day.tasks[0].status == "done"      # still logged
    coach.handle("I have chest pain")
    assert "911" in said(coach)
    assert coach.s.paused == "stop"
