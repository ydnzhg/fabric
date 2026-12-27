"""Turns the day records into the plain-text log. The patient, the doctor, and the
coach all read this same text."""
from datetime import date

from models import DayRecord, Plan, TaskRecord
from rules import days_in_a_row


def clock(hhmm: str) -> str:
    """'14:05' -> '2:05 PM'"""
    h, m = map(int, hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'AM' if h < 12 else 'PM'}"


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%A, %B} {d.day}, {d.year}"


def hours(value: float) -> str:
    return f"{value:g} hour{'' if value == 1 else 's'}"


def outcome(t: TaskRecord) -> str:
    """The result of one task in a few words. Also used in corrections."""
    if t.status == "done" and t.kind == "medicine":
        return f"Taken {clock(t.resolved_at)}"
    if t.status in ("done", "partial"):
        amount = f"{t.minutes_done} of {t.target_minutes} minutes" if t.minutes_done is not None and t.target_minutes else (
            "Done" if t.status == "done" else "Partly done")
        return f"{amount}, {clock(t.resolved_at)}"
    if t.status == "skipped":
        return "Skipped"
    if t.status == "missed":
        return "No reply"
    if t.status == "planned":
        return f"Planned for {clock(t.next_text or t.planned)}"
    if t.next_text:
        return f"Waiting for a reply, next text {clock(t.next_text)}"
    return "Waiting for a reply"


def _task_line(t: TaskRecord) -> str:
    line = f"{t.title}: "
    if t.kind == "medicine":
        line += t.detail.rstrip(".") + ". "
    line += outcome(t)
    if t.kind == "medicine" and t.texts_sent:
        line += f" (planned {clock(t.planned)}, {t.texts_sent} text{'' if t.texts_sent == 1 else 's'})"
    if t.quote and (t.kind == "activity" or t.status != "done"):
        line += f'. "{t.quote}"'
    return line


def render_day(rec: DayRecord, days: dict[str, DayRecord], plan: Plan) -> str:
    lines = [long_date(rec.date)] + [_task_line(t) for t in rec.tasks]
    lines.append(f"Sleep: {'About ' + hours(rec.sleep_hours) if rec.sleep_hours is not None else 'Not recorded'}")
    for s in rec.symptoms:
        run = days_in_a_row(s.name, days, rec.date)
        lines.append(f'Symptom: {s.name}. "{s.quote}"' + (f" (day {run} in a row)" if run > 1 else ""))
    lines += [f'Question: "{q}"' for q in rec.questions]
    lines += [f"Coach: {n}" for n in rec.coach_notes]
    lines += [f"Correction: {c}" for c in rec.corrections]
    return "\n".join(lines)


def render_log(days: dict[str, DayRecord], plan: Plan, last: int | None = None) -> str:
    """Oldest day first. `last` keeps only the most recent days."""
    keys = sorted(k for k, r in days.items() if r.tasks or r.symptoms or r.coach_notes or r.sleep_hours is not None)
    if last:
        keys = keys[-last:]
    return "\n\n".join(render_day(days[k], days, plan) for k in keys)
