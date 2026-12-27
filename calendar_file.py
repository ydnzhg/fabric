"""Exports the plan as an .ics file. Titles stay private: no medicine names."""
from datetime import date, timedelta

from models import DAYS, Plan


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def to_ics(plan: Plan, start: date) -> str:
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Daily Health Coach//Prototype//EN", "CALSCALE:GREGORIAN"]
    for t in plan.tasks:
        first = next(d for d in (start + timedelta(days=i) for i in range(7)) if DAYS[d.weekday()] in t.days)
        length = t.target_minutes or (10 if t.kind == "medicine" else 30)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{t.id}@daily-health-coach",
            f"DTSTAMP:{start:%Y%m%d}T000000Z",
            # No time zone on purpose: 8:00 AM stays 8:00 AM wherever the patient is.
            f"DTSTART:{first:%Y%m%d}T{t.time.replace(':', '')}00",
            f"DURATION:PT{length}M",
            f"RRULE:FREQ=WEEKLY;BYDAY={','.join(t.days)}",
            f"SUMMARY:{_escape(t.title)}",
            "DESCRIPTION:Open Daily Health Coach for the details.",
            "END:VEVENT",
        ]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])
