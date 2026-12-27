"""What `python app.py` adds so anyone can try Sage in a few minutes: a fictional doctor's note, two
made-up earlier days, a clock that can skip ahead, and prepared AI answers for when there is no key.

The coach, rules, and website are the real ones, and the clock starts at the real date and time.
"""
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from ai import AIError
from models import DAYS, DayRecord, ExtractedPlan, ReplyReading

SAMPLES = Path(__file__).parent / "samples"
SAMPLE = (SAMPLES / "maya_instructions.txt").read_text()
EMERGENCY = "I have chest pain"     # handled by rules.py, so it needs no AI


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", " ".join(text.lower().split()))


class SkipClock:
    """The real date and time, until someone skips ahead."""
    def __init__(self):
        self.ahead = timedelta(0)

    def __call__(self) -> datetime:
        return datetime.now() + self.ahead

    def next_minute(self) -> None:
        self.ahead += timedelta(seconds=60 - self().second)


class SavedAI:
    """Stands in for Claude: replays prepared answers. Anything else is an AIError."""

    def __init__(self):
        self.saved = json.loads((SAMPLES / "saved_responses.json").read_text())
        self.sample = normalize(SAMPLE)

    def extract_plan(self, text: str, pdf: bytes | None = None) -> ExtractedPlan:
        if normalize(text) != self.sample:
            raise AIError("Saved responses only cover the sample instructions.")
        return ExtractedPlan.model_validate(self.saved["plan"])

    def read_reply(self, message: str, context: str, latest_task: str | None) -> ReplyReading:
        raw = self.saved["readings"].get(normalize(message))
        if raw is None:
            raise AIError("No saved response for this message.")
        filled = json.loads(json.dumps(raw).replace("LATEST", latest_task or "none"))
        return ReplyReading.model_validate({**self.saved["empty_reading"], **filled})

    def write_reply(self, message: str, facts: list[str], context: str) -> str:
        text = self.saved["texts"].get(normalize(message))
        if text is None:
            raise AIError("No saved text for this message.")
        return text


def earlier_days(today: date) -> dict[str, DayRecord]:
    """The two days before today. Both mention dizziness, so a third day meets the doctor's rule."""
    days = {}
    for raw in json.loads((SAMPLES / "earlier_days.json").read_text()):
        key = (today - timedelta(days=raw.pop("days_ago"))).isoformat()
        days[key] = DayRecord.model_validate({**raw, "date": key, "opened": True})
    return days


def skip_to_next_text(coach) -> bool:
    """Move the clock forward, one minute at a time, until the coach sends something."""
    with coach.lock:
        before = len(coach.s.messages)
        for _ in range(8 * 24 * 60):            # a plan can be once a week
            coach.clock.next_minute()
            coach.run_due()
            if len(coach.s.messages) > before:
                return True
    return False


def next_walk_day(coach) -> str:
    """The first day a 2:00 PM walk could still happen, so the plan page can suggest it."""
    day = coach.now.date() + timedelta(days=coach.hhmm >= "14:00")
    return DAYS[day.weekday()]


def suggested_replies(coach) -> list[str]:
    """Replies that make sense right now, from the ones the prepared answers cover."""
    day, now = coach.day, coach.hhmm
    if not coach.s.plan.confirmed:
        return [EMERGENCY]
    said = {m.text for m in coach.s.messages if m.sender == "patient" and m.at.startswith(day.date)}
    latest = coach._find(coach._latest_task() or "")
    waiting = latest.kind if latest and latest.is_open else None
    offers = [
        ("having breakfast with my sister, 9:30", waiting == "medicine" and latest.planned <= now < "09:00"),
        ("why do I need this if I feel fine?", waiting == "medicine"),
        ("ok took it", waiting == "medicine"),
        ("maybe 5 hours", day.asked_sleep and day.sleep_hours is None),
        ("only did 10 min, knees were sore", waiting == "activity"),
        ("a little dizzy when I stood up. should I skip my pill tomorrow?", day.check_in_sent or not day.tasks),
        ("actually I walked 20 minutes", day.check_in_sent and any(t.status == "partial" for t in day.tasks)),
    ]
    return [text for text, fits in offers if fits and text not in said][:2] + [EMERGENCY]
