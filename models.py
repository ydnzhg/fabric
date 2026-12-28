"""Data types shared by every module. No logic beyond small helpers."""
from enum import IntEnum
from typing import Literal

from pydantic import BaseModel, Field

DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]  # same order as date.weekday()
DAY_NAMES = dict(zip(DAYS, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]))
Day = Literal["MO", "TU", "WE", "TH", "FR", "SA", "SU"]


class Level(IntEnum):
    """How serious a message is. Ordered, so max() picks the safer choice."""
    NONE = 0
    NEXT_VISIT = 1
    CLINIC_TODAY = 2
    OVERDOSE = 3
    EMERGENCY = 4
    SELF_HARM = 5


# ---------- the plan ----------

class SymptomRule(BaseModel):
    symptom: str                    # "dizziness"
    more_than_days: int             # 2 means the rule is met on day 3
    source_quote: str


class ExtractedTask(BaseModel):
    """What the AI returns for one task. Code adds the id and defaults."""
    kind: Literal["medicine", "activity"]
    title: str                      # "Morning medicine", safe for a lock screen
    detail: str                     # "Lisinopril 10 mg, one tablet by mouth"
    medicine_name: str | None
    time: str | None                # "08:00", or null if the note does not say
    days: list[Day]                 # empty if the note does not say which days
    days_per_week: int | None
    target_minutes: int | None
    source_quote: str


class ExtractedPlan(BaseModel):
    clinic_name: str | None
    doctor_name: str | None
    tasks: list[ExtractedTask]
    sleep_goal_hours: float | None
    symptom_rules: list[SymptomRule]
    notes: list[str]
    questions: list[str]


class Task(ExtractedTask):
    id: str
    time: str
    unclear: bool = False           # the quote was not found in the document


class Plan(BaseModel):
    clinic_name: str = "your clinic"
    doctor_name: str = "your doctor"
    tasks: list[Task] = []
    sleep_goal_hours: float | None = None
    symptom_rules: list[SymptomRule] = []
    notes: list[str] = []
    questions: list[str] = []
    confirmed: bool = False


# ---------- reading a reply ----------

class TaskUpdate(BaseModel):
    task_id: str
    status: Literal["done", "partial", "delayed", "skipped"]
    time: str | None                # delayed: the new time. done: when it happened, if stated
    minutes_done: int | None


class SymptomReport(BaseModel):
    name: str
    quote: str                      # the patient's own words


class ReplyReading(BaseModel):
    task_updates: list[TaskUpdate]
    sleep_hours: float | None
    symptoms: list[SymptomReport]
    urgency: Literal["NONE", "NEXT_VISIT", "CLINIC_TODAY", "OVERDOSE", "EMERGENCY", "SELF_HARM"]
    asks_medicine_change: bool
    asks_question: bool
    unclear: bool


# ---------- one day of the log ----------

Status = Literal["planned", "reminded", "delayed", "done", "partial", "skipped", "missed"]
OPEN = ("planned", "reminded", "delayed")


class TaskRecord(BaseModel):
    task_id: str
    kind: Literal["medicine", "activity"]
    title: str
    detail: str
    planned: str                    # "08:00"
    target_minutes: int | None = None
    status: Status = "planned"
    next_text: str | None = None    # when the next reminder goes out, "HH:MM"
    texts_sent: int = 0
    resolved_at: str | None = None
    minutes_done: int | None = None
    quote: str | None = None

    @property
    def is_open(self) -> bool:
        return self.status in OPEN


class DayRecord(BaseModel):
    date: str                       # "2026-03-03"
    opened: bool = False            # today's tasks have been listed
    tasks: list[TaskRecord] = []
    sleep_hours: float | None = None
    asked_sleep: bool = False
    check_in_sent: bool = False
    recap_sent: bool = False
    symptoms: list[SymptomReport] = []
    questions: list[str] = []
    coach_notes: list[str] = []
    corrections: list[str] = []


# ---------- everything we save ----------

class Message(BaseModel):
    sender: Literal["coach", "patient"]
    text: str
    at: str                         # ISO, to the minute
    image: str | None = None        # file name of a recap card
    safety: bool = False            # the website shows these at once, with no typing animation


class SignupCode(BaseModel):
    value: str
    expires: float
    tries_left: int = 5


class State(BaseModel):
    phone: str | None = None
    consent_at: str | None = None
    verified: bool = False
    code: SignupCode | None = None
    sessions: list[str] = []
    paused: Literal["stop", "safety"] | None = None
    plan: Plan = Field(default_factory=Plan)
    draft: Plan | None = None       # extracted but not confirmed; never used for reminders
    draft_question: str | None = None       # what we asked by text about the draft
    messages: list[Message] = []
    days: dict[str, DayRecord] = {}
