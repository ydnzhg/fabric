"""The evening recap card: a picture of the week so far, sent in the text thread.

A card can show on a lock screen, so it has no medicine names and no symptoms.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from models import DayRecord, Plan

PORCELAIN, PINE, SLATE, LINE = "#EEF2F1", "#12343B", "#48636A", "#C6D3D2"       # the same colors as style.css
AMBER, AMBER_PALE, AMBER_DARK = "#E8930C", "#F7C878", "#8A5200"
W, PAD = 1080, 64
FONTS = Path(__file__).parent / "static" / "fonts"


@dataclass
class Week:
    days: list[date]                # Sunday to Saturday
    today: date
    medicine: list[str]             # per day: "done", "open" (not confirmed), or "none" (nothing planned, or still ahead)
    activity_name: str | None
    activity_goal: int | None
    activity: list[int | None]      # minutes per day
    sleep: float | None
    sleep_goal: float | None
    notes: int                      # symptoms and questions saved for the doctor
    doctor: str

    @property
    def medicine_done(self) -> int:
        return self.medicine.count("done")

    @property
    def medicine_planned(self) -> int:
        return len(self.medicine) - self.medicine.count("none")

    @property
    def activity_total(self) -> int:
        return sum(m or 0 for m in self.activity)


def summarize(days: dict[str, DayRecord], plan: Plan, today: date) -> Week:
    start = today - timedelta(days=(today.weekday() + 1) % 7)
    week = [start + timedelta(days=i) for i in range(7)]
    walk = next((t for t in plan.tasks if t.kind == "activity"), None)
    medicine, activity, notes = [], [], 0
    for d in week:
        rec = days.get(d.isoformat()) if d <= today else None
        taken = [t.status == "done" for t in rec.tasks if t.kind == "medicine"] if rec else []
        medicine.append("none" if not taken else "done" if all(taken) else "open")
        minutes = [t.minutes_done or (t.target_minutes if t.status == "done" else 0) or 0
                   for t in rec.tasks if walk and t.kind == "activity" and t.title == walk.title] if rec else []
        activity.append(sum(minutes) if minutes else None)
        notes += len(rec.symptoms) + len(rec.questions) if rec else 0
    now = days.get(today.isoformat())
    return Week(week, today, medicine, walk.title if walk else None, walk.target_minutes if walk else None, activity,
                now.sleep_hours if now else None, plan.sleep_goal_hours, notes, plan.doctor_name)


def _font(size: int, weight: int = 400, serif: bool = False) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(FONTS / ("hedvig.woff2" if serif else "hanken.woff2"), size)
    if not serif:
        font.set_variation_by_axes([weight])
    return font


def short_range(a: date, b: date) -> str:
    if a == b:
        return f"{a:%b} {a.day}"
    return f"{a:%b} {a.day} \u2013 {b.day}" if a.month == b.month else f"{a:%b} {a.day} \u2013 {b:%b} {b.day}"


def dose(d: ImageDraw.ImageDraw, x: float, y: float, state: str) -> None:
    """The same capsule as in the app: amber when taken, a question mark when not confirmed."""
    box = (x - 38, y - 19, x + 38, y + 19)
    if state == "done":
        d.rounded_rectangle(box, 18, fill=AMBER_PALE)
        d.rounded_rectangle((x - 38, y - 19, x, y + 19), 18, fill=AMBER, corners=(True, False, False, True))
        d.rounded_rectangle(box, 18, outline=AMBER_DARK, width=3)
        d.line((x, y - 18, x, y + 18), fill=AMBER_DARK, width=3)
    elif state == "open":
        d.rounded_rectangle(box, 18, outline=SLATE, width=3)
        d.text((x, y), "?", font=_font(30, 600), fill=SLATE, anchor="mm")
    else:
        d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=LINE)


def logo(d: ImageDraw.ImageDraw, x: float, y: float) -> None:
    """The capsule with a text-bubble tail, 66 x 48."""
    d.polygon([(x + 6, y + 27), (x + 2, y + 47), (x + 22, y + 34)], fill=AMBER)
    d.rounded_rectangle((x, y, x + 33, y + 38), 18, fill=AMBER, corners=(True, False, False, True))
    d.rounded_rectangle((x + 33, y, x + 66, y + 38), 18, fill=AMBER_PALE, corners=(False, True, True, False))


def draw(week: Week, path: Path) -> Path:
    has_walk = week.activity_name and week.activity_goal
    height = 220 + (260 if week.medicine_planned else 0) + (390 if has_walk else 0) + 170 + 110
    img = Image.new("RGB", (W, height), PORCELAIN)
    d = ImageDraw.Draw(img)
    d.text((PAD, 52), "Your week so far", font=_font(64, serif=True), fill=PINE)
    d.text((PAD, 138), short_range(week.days[0], week.today), font=_font(38), fill=SLATE)
    y = 220
    step = (W - 2 * PAD) / 7
    centers = [PAD + step * (i + 0.5) for i in range(7)]

    def heading(left: str, right: str) -> None:
        d.line((PAD, y, W - PAD, y), fill=LINE, width=2)
        d.text((PAD, y + 28), left, font=_font(42, serif=True), fill=PINE)
        d.text((W - PAD, y + 30), right, font=_font(38, 500), fill=PINE, anchor="ra")

    def letters(at: float) -> None:
        for x, day in zip(centers, week.days):
            today = day == week.today
            if today:
                d.rounded_rectangle((x - 46, at - 24, x + 46, at + 24), 24, fill=PINE)
            d.text((x, at), f"{day:%a}", font=_font(34, 500 if today else 400), fill="white" if today else SLATE, anchor="mm")

    if week.medicine_planned:
        heading("Medicine", f"{week.medicine_done} of {week.medicine_planned} days")
        for x, state in zip(centers, week.medicine):
            dose(d, x, y + 134, state)
        letters(y + 204)
        y += 260

    if has_walk:
        heading(week.activity_name, f"{week.activity_total} minutes")
        base, top = y + 290, y + 150
        scale = (base - top) / max([week.activity_goal] + [m or 0 for m in week.activity])
        goal_y = base - week.activity_goal * scale
        for x in range(PAD, W - PAD, 16):
            d.line((x, goal_y, x + 7, goal_y), fill=SLATE, width=2)
        d.text((W - PAD, goal_y - 12), f"goal {week.activity_goal}", font=_font(32), fill=SLATE, anchor="rs")
        d.line((PAD, base, W - PAD, base), fill=LINE, width=2)
        for x, m in zip(centers, week.activity):
            if m:
                bar = base - m * scale
                d.rounded_rectangle((x - 22, bar, x + 22, base), 8, fill=AMBER, corners=(True, True, False, False))
                d.text((x, bar - 10), str(m), font=_font(34, 600), fill=PINE, anchor="ms")
        letters(y + 334)
        y += 390

    slept = "Not recorded" if week.sleep is None else f"{week.sleep:g} hours"
    heading("Sleep last night", slept)
    if week.sleep_goal:
        d.text((W - PAD, y + 88), f"goal {week.sleep_goal:g} hours", font=_font(34), fill=SLATE, anchor="ra")
    y += 170
    d.line((PAD, y, W - PAD, y), fill=LINE, width=2)
    d.text((PAD, y + 34), f"Notes saved for {week.doctor}: {week.notes}", font=_font(34), fill=SLATE)
    d.text((W - PAD, y + 28), "Sage", font=_font(42, serif=True), fill=PINE, anchor="ra")
    logo(d, W - PAD - 188, y + 36)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path
