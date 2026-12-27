from datetime import date, datetime

import pytest
from conftest import SAMPLE, FakeAI, SavedAI, new_coach, ready, run_until, said, sign_in

import daylog
from calendar_file import to_ics
from channel import WebChannel
from coach import Coach, SignupError


def texts_about(c, word):
    return [m for m in c.s.messages if m.sender == "coach" and m.at.startswith("2026-03-03") and word in m.text]


def test_medicine_gets_two_follow_ups_then_no_reply(coach):
    run_until(coach, "13:00")
    assert [m.at[-5:] for m in texts_about(coach, "medicine")] == ["08:00", "08:30", "09:00"]
    assert coach.day.tasks[0].status == "missed"        # the window closed at 10:00
    assert "No reply" in daylog.render_day(coach.day, coach.s.days, coach.s.plan)


def test_delay_inside_and_past_the_window(tmp_path):
    late = dict(task_updates=[dict(task_id="task-1", status="delayed", time="11:00", minutes_done=None)])
    c = ready(FakeAI(**late), tmp_path)
    c.handle("11 is better")
    assert "ask your pharmacist" in said(c) and c.day.tasks[0].status != "delayed"
    c.ai.reading["task_updates"][0]["time"] = "09:15"
    c.handle("ok 9:15")
    run_until(c, "09:20")
    assert [m.at[-5:] for m in texts_about(c, "Checking back")] == ["09:15"]


def test_no_texts_before_verified_and_confirmed(tmp_path):
    c = new_coach(SavedAI(), tmp_path)
    c.handle("hello")
    run_until(c, "19:00")
    assert c.s.messages == []                           # not verified: nothing read, stored, or sent
    sign_in(c).add_plan(SAMPLE)
    before = len(c.s.messages)
    run_until(c, "2026-03-01T21:00")
    assert len(c.s.messages) == before


def plan_on_saturday(tmp_path, at, walk):
    """Confirm the plan part-way through Saturday, with a walk every day."""
    c = sign_in(new_coach(SavedAI(), tmp_path, at))
    tasks = c.add_plan(SAMPLE).tasks
    tasks[1].days, tasks[1].time = ["SA", "SU"], walk
    c.confirm_plan(tasks)
    return c


def test_first_day_only_lists_times_still_ahead(tmp_path):
    c = plan_on_saturday(tmp_path, "2026-02-28T18:00", "18:02")
    assert [t.title for t in c.day.tasks] == ["Walk"]   # 8:00 AM has passed, so it is not called a miss
    run_until(c, "18:02")
    assert "walk" in said(c)


def test_edit_to_later_today_adds_a_text_today(tmp_path):
    c = plan_on_saturday(tmp_path, "2026-02-28T18:00", "14:00")
    assert c.day.tasks == []
    tasks = [t.model_copy() for t in c.s.plan.tasks]
    tasks[1].time = "18:05"
    c.confirm_plan(tasks, new=False)
    run_until(c, "18:05")
    assert "time for your walk" in said(c)


def test_computer_asleep_overnight(coach):
    coach.clock.now = datetime(2026, 3, 4, 11, 0)       # last awake on Tuesday at 8:00 AM
    coach.run_due()
    tuesday, today = coach.s.days["2026-03-03"], coach.day
    assert [t.status for t in tuesday.tasks] == ["missed", "missed"]
    assert daylog.outcome(tuesday.tasks[0]) == "No reply"
    assert daylog.outcome(today.tasks[0]) == "Not reminded"     # honest: no text went out
    assert not [m for m in coach.s.messages if m.at.startswith("2026-03-04")]


def test_nothing_is_sent_twice(coach):
    before = len(coach.s.messages)
    for _ in range(20):
        coach.run_due()
    assert len(coach.s.messages) == before


def test_unpicked_days_block_confirming(tmp_path):
    c = sign_in(new_coach(SavedAI(), tmp_path))
    with pytest.raises(ValueError):
        c.confirm_plan(c.add_plan(SAMPLE).tasks)        # the note does not say which walking days


def test_wrong_expired_and_used_up_codes(tmp_path):
    c = new_coach(SavedAI(), tmp_path)
    c.signup("6175550142", True)
    good = c.s.code.value
    bad = "000000" if good != "000000" else "111111"
    for _ in range(5):
        with pytest.raises(SignupError):
            c.verify(bad)
    with pytest.raises(SignupError):
        c.verify(good)                                  # 5 tries used
    with pytest.raises(SignupError):
        c.signup("6175550142", True)                    # too soon for another code
    c.last_code_at = 0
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
    run_until(coach, "14:59")
    assert not texts_about(coach, "time for your walk")
    run_until(coach, "15:00")
    assert texts_about(coach, "time for your walk")


def test_new_instructions_do_not_replace_the_plan_until_confirmed(coach):
    coach.add_plan(SAMPLE)
    assert coach.s.plan.confirmed and coach.s.draft
    run_until(coach, "08:30")
    assert "morning medicine" in said(coach)


def test_quote_must_be_in_the_document(tmp_path):
    ai = SavedAI()
    ai.saved["plan"]["tasks"][0]["source_quote"] = "Take ten tablets."
    assert sign_in(new_coach(ai, tmp_path)).add_plan(SAMPLE).tasks[0].unclear


def test_calendar(coach):
    ics = to_ics(coach.s.plan, date(2026, 3, 1))
    assert "Lisinopril" not in ics
    assert "DTSTART:20260301T080000" in ics and "RRULE:FREQ=WEEKLY;BYDAY=TU,WE,FR,SA,SU" in ics
    assert all(len(line) <= 75 for line in ics.split("\r\n"))


def test_state_survives_a_restart(coach):
    assert Coach(SavedAI(), WebChannel(), coach.path).s == coach.s
