import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from ai import AIError, SavedAI            # noqa: E402
from channel import SimulatedChannel       # noqa: E402
from coach import Coach                    # noqa: E402
from models import ReplyReading            # noqa: E402

SAMPLE = (ROOT / "samples" / "maya_instructions.txt").read_text()
EMPTY = dict(task_updates=[], sleep_hours=None, symptoms=[], urgency="NONE",
             asks_medicine_change=False, asks_question=False, unclear=False)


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


def ready(ai, tmp_path, days=("SU", "TU", "WE", "FR", "SA")) -> Coach:
    """A coach with Maya signed in, the sample plan confirmed, and the clock at Tuesday 8:00 AM."""
    c = Coach(ai, SimulatedChannel(), tmp_path / "state.json")
    c.signup("(617) 555-0142", True)
    c.verify(c.s.code.value)
    tasks = c.add_plan(SAMPLE).tasks
    tasks[1].days = list(days)
    c.confirm_plan(tasks)
    c.next_event()
    return c


@pytest.fixture
def coach(tmp_path):
    return ready(SavedAI(), tmp_path)


def said(c: Coach) -> str:
    return next(m.text for m in reversed(c.s.messages) if m.sender == "coach")
