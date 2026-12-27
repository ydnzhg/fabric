"""Stand-ins for the clock, the texting service, and Claude, so the tests run anywhere in a second."""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from ai import AIError                                      # noqa: E402
from coach import Coach                                     # noqa: E402
from channel import WebChannel                            # noqa: E402
from mock import SAMPLE, SavedAI, earlier_days              # noqa: E402, F401
from models import ReplyReading                             # noqa: E402

EMPTY = dict(task_updates=[], sleep_hours=None, symptoms=[], urgency="NONE",
             asks_medicine_change=False, asks_question=False, unclear=False)


class FakeClock:
    def __init__(self, at: str = "2026-02-28T18:00"):
        self.now = datetime.fromisoformat(at)

    def __call__(self) -> datetime:
        return self.now


class FakeAI(SavedAI):
    """Returns the reading a test asks for. With down=True every call fails."""
    def __init__(self, down=False, text=None, **reading):
        super().__init__()
        self.down, self.text, self.reading, self.calls = down, text, reading, 0

    def read_reply(self, message, context, latest_task):
        self.calls += 1
        if self.down:
            raise AIError("down")
        return ReplyReading.model_validate({**EMPTY, **self.reading})

    def write_reply(self, message, facts, context):
        if self.down or self.text is None:
            raise AIError("down")
        return self.text


def new_coach(ai, tmp_path, at: str = "2026-02-28T18:00") -> Coach:
    return Coach(ai, WebChannel(), tmp_path / "state.json", FakeClock(at))


def sign_in(c: Coach) -> Coach:
    c.signup("(617) 555-0142", True)
    c.verify(c.s.code.value)
    return c


def run_until(c: Coach, at: str) -> None:
    """Let time pass one minute at a time, as the real schedule does. `at` is "HH:MM" today, or a full date and time."""
    end = datetime.fromisoformat(at if "T" in at else f"{c.now.date()}T{at}")
    while c.clock.now < end:
        c.clock.now += timedelta(minutes=1)
        c.run_due()


def to_tuesday(c: Coach) -> None:
    """Load two earlier days, both with dizziness, and wake up on Tuesday, March 3 at 8:00 AM."""
    c.s.days.update(earlier_days(date(2026, 3, 3)))
    c.clock.now = datetime.fromisoformat("2026-03-03T07:59")
    run_until(c, "08:00")


def ready(ai, tmp_path, days=("SU", "TU", "WE", "FR", "SA")) -> Coach:
    """A coach with Maya signed in, the sample plan confirmed, and the clock at Tuesday 8:00 AM."""
    c = sign_in(new_coach(ai, tmp_path))
    tasks = c.add_plan(SAMPLE).tasks
    tasks[1].days = list(days)
    c.confirm_plan(tasks)
    to_tuesday(c)
    return c


@pytest.fixture
def coach(tmp_path):
    return ready(SavedAI(), tmp_path)


def said(c: Coach) -> str:
    return next(m.text for m in reversed(c.s.messages) if m.sender == "coach")
