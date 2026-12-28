"""Safety and reminder rules. No AI calls and no file access, so every rule here
can be read, tested, and changed on its own.

The keyword lists and thresholds are starting values. No clinician has reviewed them.
"""
import re
from datetime import date, timedelta

from models import DAYS, DayRecord, Level, Plan, SymptomRule

# ---------- keywords ----------

SELF_HARM = [
    r"kill(ing)? myself", r"end(ing)? my life", r"suicid", r"want to die",
    r"(want|going) to hurt myself", r"harm(ing)? myself", r"better off dead",
    r"don'?t want to (live|be alive)",
]
EMERGENCY = [
    r"chest (pain|pressure|tightness|hurts)", r"chest is (tight|hurting)", r"pain in my chest",
    r"(can'?t|cannot|can not|hard to|trouble|difficulty|struggling to) breath", r"short(ness)? of breath",
    r"faint(ed|ing)\b", r"pass(ed|ing) out", r"black(ed|ing) out", r"lost consciousness",
    r"fac(e|ial) (is )?droop", r"arm (is |feels |went )?(weak|numb)", r"weak(ness)? in my (left |right )?arm",
    r"slurr(ed|ing)", r"heart attack", r"\bstroke\b", r"seizure",
]
OVERDOSE = [
    r"overdos", r"double dose", r"too many (pills|tablets|doses)",
    r"(took|taken|swallowed|had) (it |them |my \w+ )?(twice|again)\b",
    r"(took|taken|swallowed|had) (an |some )?(extra|another) (pill|tablet|dose)",
    r"(took|taken|swallowed|had) (two|three|four|five|six|[2-9]|\d\d+) (of (my|the|them)|\w* ?(pills|tablets|doses))",
]
CLINIC_TODAY = [r"\bi fell\b(?! (back )?asleep)", r"had a (bad )?fall", r"fallen (down|over)"]

CHANGE = r"\b(skip|skipping|stop|stopping|quit|double|doubling|halve|cut|change|reduce|increase|switch|less|more|extra)\b"
MEDICINE = r"\b(pills?|medicines?|medications?|meds?|dose|doses|tablets?)\b"


def _clean(text: str) -> str:
    return text.lower().replace("\u2019", "'")


def _any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text) for p in patterns)


def keyword_level(text: str) -> Level:
    """The first safety check. Runs before the AI and works without it."""
    t = _clean(text)
    if _any(SELF_HARM, t):
        return Level.SELF_HARM
    if _any(EMERGENCY, t):
        return Level.EMERGENCY
    if _any(OVERDOSE, t):
        return Level.OVERDOSE
    if _any(CLINIC_TODAY, t):
        return Level.CLINIC_TODAY
    return Level.NONE


def asks_medicine_change(text: str, medicine_names: list[str] = ()) -> bool:
    """'Should I skip my pill?' in any order: a change word and a medicine word."""
    t = _clean(text)
    named = any(name.lower() in t for name in medicine_names)
    return bool(re.search(CHANGE, t) and (named or re.search(MEDICINE, t)))


# ---------- adding a plan by text ----------

INSTRUCTION = r"\b(\d+ ?(mg|mcg|ml|minutes?|hours?)|take|tablets?|capsules?|walk|daily|every (day|morning|night|evening)|times a (day|week)|days a week)\b"
FIRST_PERSON = r"\b(i|i'm|i've|i'd|me|my|mine)\b"


def looks_like_note(text: str, has_plan: bool) -> bool:
    """A doctor's note tells someone what to do and never says "I". A note can mention chest pain without anyone having it,
    so this runs before the keyword check. Anything short, or in the first person, is treated as the patient talking."""
    t = _clean(text)
    if re.search(FIRST_PERSON, t) or not re.search(INSTRUCTION, t):
        return False
    return len(t) >= (100 if has_plan or keyword_level(t) else 20)


DAY_WORDS = {"MO": r"mon(day)?s?", "TU": r"tue(s(day)?)?s?", "WE": r"wed(nesday)?s?", "TH": r"thu(r(s(day)?)?)?s?",
             "FR": r"fri(day)?s?", "SA": r"sat(urday)?s?", "SU": r"sun(day)?s?"}


def read_days(text: str) -> list[str]:
    """'Mon Wed Fri', 'Monday to Friday', 'weekdays', 'every day except Sunday'."""
    t = _clean(text)
    named = [(m.start(), m.end(), d) for d, words in DAY_WORDS.items() for m in re.finditer(rf"\b{words}\b", t)]
    found = {d for _, _, d in named}
    named.sort()
    for (_, end, a), (start, _, b) in zip(named, named[1:]):
        if re.fullmatch(r"\s*(-|\u2013|to|through|thru)\s*", t[end:start]):
            i, n = DAYS.index(a), (DAYS.index(b) - DAYS.index(a)) % 7
            found |= {DAYS[(i + k) % 7] for k in range(n + 1)}
    if re.search(r"\bweekdays?\b", t):
        found |= set(DAYS[:5])
    if re.search(r"\bweekends?\b", t):
        found |= set(DAYS[5:])
    if re.search(r"\b(every ?day|daily|all (of them|week|days)|each day)\b", t):
        found = set(DAYS) - found if re.search(r"\b(except|but|not)\b", t) else set(DAYS)
    return [d for d in DAYS if d in found]


def says_yes(text: str) -> bool:
    return bool(re.match(r"(yes|yep|yeah|y|ok|okay|correct|right|looks (good|right)|that'?s right|sure)\b(?! but)", _clean(text).strip()))


def says_no(text: str) -> bool:
    return bool(re.match(r"(no|nope|cancel|wrong|not right)\b", _clean(text).strip()))


def is_greeting(text: str) -> bool:
    """Only a hello, with nothing else in the message."""
    return bool(re.fullmatch(r"(hi|hey+|hello|good (morning|afternoon|evening))( there)?( sage)?|how are you( doing)?( today)?",
                             re.sub(r"[^a-z ]", "", _clean(text)).strip()))


# When a note names a part of the day but no clock time. The patient checks every time before it is used.
PARTS_OF_DAY = [
    (r"bed ?time|before bed|(at|every|each) night|nightly", "21:00"),
    (r"dinner|supper|evening", "18:00"),
    (r"afternoon", "14:00"),
    (r"lunch|noon|midday|mid-day", "12:00"),
    (r"breakfast|morning", "08:00"),
]


def starting_time(kind: str, name: str, quote: str) -> str:
    """The task's own name comes first, because one sentence can cover both a morning and an evening dose."""
    for words in (name, quote):
        for pattern, time in PARTS_OF_DAY:
            if re.search(rf"\b({pattern})\b", _clean(words)):
                return time
    return "08:00" if kind == "medicine" else "14:00"


# ---------- the doctor's own symptom rules ----------

def same_symptom(a: str, b: str) -> bool:
    """'dizzy' matches 'dizziness': compare the first 4 letters of each word."""
    def stems(s: str) -> set[str]:
        return {w[:4] for w in re.findall(r"[a-z]+", s.lower()) if len(w) >= 4}
    return bool(stems(a) & stems(b))


def days_in_a_row(symptom: str, days: dict[str, DayRecord], today: str) -> int:
    """Count back from today while each day's log mentions the symptom."""
    count, day = 0, date.fromisoformat(today)
    while (rec := days.get(day.isoformat())) and any(same_symptom(symptom, s.name) for s in rec.symptoms):
        count += 1
        day -= timedelta(days=1)
    return count


def rules_met(rules: list[SymptomRule], days: dict[str, DayRecord], today: str) -> list[SymptomRule]:
    return [r for r in rules if days_in_a_row(r.symptom, days, today) > r.more_than_days]


# ---------- reminder timing, in minutes after midnight ----------

MAX_TEXTS = 3                                       # the first reminder and at most 2 follow-ups
SPACING = {"medicine": 30, "activity": 120}
MEDICINE_WINDOW = 120
ACTIVITY_CLOSES = 20 * 60                           # 8:00 PM
CHECK_IN = 16 * 60                                  # 4:00 PM
RECAP = 20 * 60                                     # 8:00 PM, when the last activity closes


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def hhmm(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def is_time(value: str | None) -> bool:
    return bool(value and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", value))


def window_closes(kind: str, planned: str) -> int:
    """When we stop reminding. This is not a statement about when a dose is safe."""
    if kind == "medicine":
        return min(minutes(planned) + MEDICINE_WINDOW, 24 * 60 - 1)
    return min(max(ACTIVITY_CLOSES, minutes(planned) + 60), 24 * 60 - 1)


def next_follow_up(kind: str, planned: str, now: str, texts_sent: int) -> str | None:
    at = minutes(now) + SPACING[kind]
    if texts_sent >= MAX_TEXTS or at >= window_closes(kind, planned):
        return None
    return hhmm(at)


# ---------- a last check on AI-written texts ----------

FORBIDDEN = [
    r"\b(skip|stop|double|halve|change|increase|reduce|lower) (taking |your |the |a )*(pill|medicine|medication|dose|tablet)",
    r"\b(you have|you are having|this is) (a |an )?(stroke|heart attack|infection|diabetes)",
]


def safe_to_send(text: str, plan: Plan) -> bool:
    """Reject an AI text that is too long, names a medicine, or advises a change."""
    t = _clean(text)
    names = [task.medicine_name.lower() for task in plan.tasks if task.medicine_name]
    return 0 < len(t) <= 400 and not any(n in t for n in names) and not _any(FORBIDDEN, t)
