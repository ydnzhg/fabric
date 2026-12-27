from conftest import FakeAI, SAMPLE, ready, said

import daylog
from ai import SavedAI
from calendar_file import to_ics
from channel import SimulatedChannel
from coach import Coach, SignupError
from datetime import date
import pytest


def texts_about(c, word):
    return [m for m in c.s.messages if m.sender == "coach" and m.at.startswith("2026-03-03") and word in m.text]


def test_medicine_gets_two_follow_ups_then_no_reply(coach):
    for _ in range(3):                              # 8:30, 9:00, then the window closes at 10:00
        coach.next_event()
    assert coach.hhmm == "10:00"
    assert [m.at[-5:] for m in texts_about(coach, "medicine")] == ["08:00", "08:30", "09:00"]
    coach.advance(180)
    assert coach.day.tasks[0].status == "missed"
    assert "No reply" in daylog.render_day(coach.day, coach.s.days, coach.s.plan)
    assert len(texts_about(coach, "medicine")) == 3


def test_delay_inside_and_past_the_window(tmp_path):
    late = dict(task_updates=[dict(task_id="task-1", status="delayed", time="11:00", minutes_done=None)])
    c = ready(FakeAI(**late), tmp_path)
    c.handle("11 is better")
    assert "ask your pharmacist" in said(c) and c.day.tasks[0].status != "delayed"
    c.ai.reading["task_updates"][0]["time"] = "09:15"
    c.handle("ok 9:15")
    c.next_event()
    assert c.hhmm == "09:15"


def test_no_texts_before_verified_and_confirmed(tmp_path):
    c = Coach(SavedAI(), SimulatedChannel(), tmp_path / "state.json")
    c.handle("hello")
    c.next_event()
    assert c.s.messages == []                       # not verified: nothing read, stored, or sent
    c.signup("6175550142", True)
    c.verify(c.s.code.value)
    c.add_plan(SAMPLE)
    before = len(c.s.messages)
    c.next_event(); c.advance(600)
    assert len(c.s.messages) == before


def test_unpicked_days_block_confirming(tmp_path):
    c = Coach(SavedAI(), SimulatedChannel(), tmp_path / "state.json")
    c.signup("6175550142", True); c.verify(c.s.code.value)
    with pytest.raises(ValueError):
        c.confirm_plan(c.add_plan(SAMPLE).tasks)    # the note does not say which walking days


def test_wrong_expired_and_used_up_codes(tmp_path):
    c = Coach(SavedAI(), SimulatedChannel(), tmp_path / "state.json")
    c.signup("6175550142", True)
    good = c.s.code.value
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        with pytest.raises(SignupError):
            c.verify(bad)
    with pytest.raises(SignupError):
        c.verify(good)                              # 5 tries used
    c.signup("6175550142", True)
    c.s.code.expires = 0
    with pytest.raises(SignupError):
        c.verify(c.s.code.value)
    assert not c.s.verified


def test_app_edit_changes_the_next_text(coach):
    tasks = [t.model_copy() for t in coach.s.plan.tasks]
    tasks[1].time = "15:00"
    coach.confirm_plan(tasks, new=False)
    coach.handle("took it")
    coach.next_event()
    assert coach.hhmm == "15:00" and "walk" in said(coach)


def test_new_instructions_do_not_replace_the_plan_until_confirmed(coach):
    coach.add_plan(SAMPLE)
    assert coach.s.plan.confirmed and coach.s.draft
    coach.next_event()
    assert "morning medicine" in said(coach)


def test_quote_must_be_in_the_document(tmp_path):
    ai = SavedAI()
    ai.saved["plan"]["tasks"][0]["source_quote"] = "Take ten tablets."
    c = Coach(ai, SimulatedChannel(), tmp_path / "state.json")
    c.signup("6175550142", True); c.verify(c.s.code.value)
    assert c.add_plan(SAMPLE).tasks[0].unclear


def test_calendar(coach):
    ics = to_ics(coach.s.plan, date(2026, 3, 1))
    assert "Lisinopril" not in ics
    assert "DTSTART:20260301T080000" in ics and "RRULE:FREQ=WEEKLY;BYDAY=TU,WE,FR,SA,SU" in ics
    assert all(len(line) <= 75 for line in ics.split("\r\n"))


def test_state_survives_a_restart(coach):
    again = Coach(SavedAI(), SimulatedChannel(), coach.path)
    assert again.s == coach.s
