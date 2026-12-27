"""The evening recap card: a picture of the week so far, sent in the text thread.

A card can show on a lock screen, so it has no medicine names and no symptoms.
"""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from models import DayRecord, Plan

BG, PANEL, INK, MUTED, FAINT, ACCENT = "#E9EEF8", "#FFFFFF", "#16213D", "#55607A", "#C9D2E4", "#2457C5"
W, PAD = 1080, 48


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


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype("/System/Library/Fonts/Avenir Next.ttc", size, index=0 if bold else 5)
    except OSError:                 # not a Mac: Pillow's built-in font
        return ImageFont.load_default(size)


def short_range(a: date, b: date) -> str:
    if a == b:
        return f"{a:%b} {a.day}"
    return f"{a:%b} {a.day} \u2013 {b.day}" if a.month == b.month else f"{a:%b} {a.day} \u2013 {b:%b} {b.day}"


def draw(week: Week, path: Path) -> Path:
    has_walk = week.activity_name and week.activity_goal
    height = 190 + (300 if week.medicine_planned else 0) + (420 if has_walk else 0) + 200 + 90
    img = Image.new("RGB", (W, height), BG)
    d = ImageDraw.Draw(img)
    d.text((PAD, 34), "Your week so far", font=_font(42), fill=MUTED)
    d.text((PAD, 84), short_range(week.days[0], week.today), font=_font(68, True), fill=INK)
    y = 190
    step = (W - 4 * PAD) / 7
    centers = [2 * PAD + step * (i + 0.5) for i in range(7)]

    def panel(h: int) -> None:
        d.rounded_rectangle((PAD, y, W - PAD, y + h - 20), 28, fill=PANEL)

    def letters(at: int) -> None:
        for x, day in zip(centers, week.days):
            today = day == week.today
            d.text((x, at), "Today" if today else f"{day:%a}", font=_font(38, today), fill=INK if today else MUTED, anchor="mm")

    if week.medicine_planned:
        panel(300)
        d.text((2 * PAD, y + 26), "Medicine", font=_font(46, True), fill=INK)
        d.text((W - 2 * PAD, y + 26), f"{week.medicine_done} of {week.medicine_planned} days", font=_font(46, True), fill=INK, anchor="ra")
        cy = y + 140
        for x, state in zip(centers, week.medicine):
            if state == "done":
                d.ellipse((x - 34, cy - 34, x + 34, cy + 34), fill=ACCENT)
                d.line([(x - 15, cy + 1), (x - 4, cy + 13), (x + 17, cy - 12)], fill="white", width=7, joint="curve")
            elif state == "open":
                d.ellipse((x - 34, cy - 34, x + 34, cy + 34), outline=MUTED, width=4)
                d.text((x, cy), "?", font=_font(36, True), fill=MUTED, anchor="mm")
            else:
                d.ellipse((x - 8, cy - 8, x + 8, cy + 8), fill=FAINT)
        letters(y + 206)
        if "open" in week.medicine:
            d.text((2 * PAD, y + 234), "?  not confirmed", font=_font(32), fill=MUTED)
        y += 300

    if has_walk:
        panel(420)
        d.text((2 * PAD, y + 26), week.activity_name, font=_font(46, True), fill=INK)
        d.text((W - 2 * PAD, y + 26), f"{week.activity_total} minutes", font=_font(46, True), fill=INK, anchor="ra")
        base, top = y + 326, y + 150
        scale = (base - top) / max([week.activity_goal] + [m or 0 for m in week.activity])
        goal_y = base - week.activity_goal * scale
        for x in range(2 * PAD, W - 2 * PAD, 18):
            d.line((x, goal_y, x + 9, goal_y), fill=MUTED, width=2)
        d.text((W - 2 * PAD, goal_y - 14), f"goal {week.activity_goal}", font=_font(36), fill=MUTED, anchor="rs")
        d.line((2 * PAD, base, W - 2 * PAD, base), fill=FAINT, width=3)
        for x, m in zip(centers, week.activity):
            if m:
                bar = base - m * scale
                d.rounded_rectangle((x - 30, bar, x + 30, base), 8, fill=ACCENT, corners=(True, True, False, False))
                d.text((x, bar - 10), str(m), font=_font(40, True), fill=INK, anchor="ms")
        letters(y + 362)
        y += 420

    panel(200)
    d.text((2 * PAD, y + 26), "Sleep last night", font=_font(46, True), fill=INK)
    slept = f"{week.sleep:g} hours" if week.sleep is not None else "Not recorded"
    d.text((2 * PAD, y + 82), slept, font=_font(56, True), fill=INK)
    if week.sleep_goal:
        d.text((W - 2 * PAD, y + 94), f"goal {week.sleep_goal:g} hours", font=_font(42), fill=MUTED, anchor="ra")
    y += 200
    d.text((PAD, y + 6), f"Notes saved for {week.doctor}: {week.notes}", font=_font(36), fill=MUTED)
    d.text((W - PAD, y + 6), "Daily Health Coach", font=_font(36, True), fill=INK, anchor="ra")
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path
