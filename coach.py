"""The coach: sign-up, the demo clock, and what happens to every incoming text."""
import json
import secrets
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import card
import daylog
import rules
from ai import AIError, normalize
from channel import digits
from daylog import clock, hours
from models import (DAYS, DayRecord, Level, Message, Plan, ReplyReading, SignupCode, State, SymptomReport, Task,
                    TaskRecord, TaskUpdate)

SAMPLES = Path(__file__).parent / "samples"

# ---------- fixed texts: never written by the AI ----------

URGENT = {
    Level.EMERGENCY: "This could be an emergency. Please call 911 now. Do not wait for me or for the clinic. "
                     "I have paused your reminders. Text START when you are ready.",
    Level.SELF_HARM: "I am worried about you, and you deserve support right now. Please call or text 988 to reach a "
                     "trained person any time. If you are in danger, call 911. I have paused your reminders. "
                     "Text START when you are ready.",
    Level.OVERDOSE: "Please call Poison Control now at 1-800-222-1222. Call 911 if you collapse, have a seizure, or "
                    "have trouble breathing. I have paused your reminders. Text START when you are ready.",
}
URGENT_NOTE = {
    Level.EMERGENCY: "Said to call 911 now.",
    Level.SELF_HARM: "Gave the 988 line and said to call 911 if in danger.",
    Level.OVERDOSE: "Said to call Poison Control now.",
}
MEDICINE_TEXT = ("I can't advise on changing, skipping, or adjusting a medicine. Please ask {clinic} or your "
                 "pharmacist before you change anything.")
CLINIC_TEXT = "Please call {clinic} today and tell them about this. If it gets severe, call 911."
CONFUSED = ("Sorry, I did not understand that. Reply \"done\", or a time like \"9:30\". If you feel unwell, call "
            "your clinic, or 911 in an emergency.")
WELCOME = ("Hello, I am your Daily Health Coach. I am an AI, not a doctor. In an emergency, call 911. "
           "Text STOP at any time to stop these texts.")


class SignupError(Exception):
    pass


class Coach:
    def __init__(self, ai, channel, path: Path | None = None):
        self.ai, self.channel, self.path = ai, channel, path
        self.lock = threading.RLock()       # texts and the app can arrive at the same time
        self.last_code_at = 0.0
        self.s = State.model_validate_json(path.read_text()) if path and path.exists() else State()

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(self.s.model_dump_json(indent=1))

    def reset(self) -> None:
        with self.lock:
            self.s = State()
            self.last_code_at = 0.0
            self.save()

    # ---------- small helpers ----------

    @property
    def now(self) -> datetime:
        return datetime.fromisoformat(self.s.now)

    @property
    def hhmm(self) -> str:
        return self.now.strftime("%H:%M")

    @property
    def day(self) -> DayRecord:
        key = self.now.date().isoformat()
        return self.s.days.setdefault(key, DayRecord(date=key))

    def _send(self, text: str, safety: bool = False, image: Path | None = None) -> None:
        """After STOP, only safety texts go out."""
        if self.s.paused == "stop" and not safety:
            return
        delivered = self.channel.send(text, str(image) if image else None)
        self.s.messages.append(Message(sender="coach", text=text, at=self.s.now, delivered=delivered,
                                       image=image.name if image else None))
        self.save()

    def _fill(self, text: str) -> str:
        return text.format(clinic=self.s.plan.clinic_name)

    # ---------- sign-up ----------

    def signup(self, phone: str, consent: bool) -> None:
        with self.lock:
            if len(digits(phone)) != 10:
                raise SignupError("Please enter a 10-digit phone number.")
            if not consent:
                raise SignupError("Please agree to receive texts first.")
            allowed = self.channel.allowed_phone
            if allowed and digits(phone) != digits(allowed):
                # Real texts are on. Never let a visitor make this Mac text a stranger.
                raise SignupError("This demo can only text the phone number it was set up with.")
            if allowed and time.time() - self.last_code_at < 20:
                raise SignupError("I just sent a code. Please wait 20 seconds and try again.")
            if self.s.verified and digits(phone) != digits(self.s.phone):
                raise SignupError("This demo already has a patient. Reset it to use another number.")
            self.last_code_at = time.time()
            self.s.phone, self.s.consent_at = phone, self.s.consent_at or self.s.now
            self.s.code = SignupCode(value=f"{secrets.randbelow(10**6):06d}", expires=time.time() + 600)
            text = f"Your Daily Health Coach code is {self.s.code.value}. It works for 10 minutes."
            self._send(text, safety=True)
            if not self.s.messages[-1].delivered:
                raise SignupError("The code could not be sent. Check the connection on the Mac.")

    def verify(self, value: str) -> str:
        """Returns a session token for the browser."""
        with self.lock:
            code = self.s.code
            if not code or time.time() > code.expires or code.tries_left <= 0:
                raise SignupError("That code has expired. Please ask for a new one.")
            code.tries_left -= 1
            if not secrets.compare_digest(value.strip().encode(), code.value.encode()):
                self.save()
                raise SignupError("That code is not right. Please check it and try again.")
            first_time, self.s.verified, self.s.code = not self.s.verified, True, None
            token = secrets.token_urlsafe(32)
            self.s.sessions.append(token)
            self.save()
            if first_time:
                self._send(WELCOME)
            return token

    # ---------- the plan ----------

    def add_plan(self, text: str, pdf: bytes | None = None) -> Plan:
        """Extract a draft. Nothing is scheduled until the patient confirms it."""
        found = self.ai.extract_plan(text, pdf)
        squash = lambda s: " ".join(s.lower().split())
        tasks, questions = [], list(found.questions)
        for i, t in enumerate(found.tasks):
            data = t.model_dump()
            data["time"] = t.time if rules.is_time(t.time) else ("08:00" if t.kind == "medicine" else "14:00")
            if t.medicine_name and t.medicine_name.lower() in t.title.lower():
                data["title"] = "Medicine"
            unclear = not t.source_quote or squash(t.source_quote) not in squash(text)
            if unclear:
                questions.append(f"I could not find \"{t.title}\" in the document. Is it right?")
            tasks.append(Task(id=f"task-{i + 1}", unclear=unclear, **data))
        with self.lock:
            self.s.draft = Plan(
                clinic_name=found.clinic_name or "your clinic", doctor_name=found.doctor_name or "your doctor",
                tasks=tasks, sleep_goal_hours=found.sleep_goal_hours, notes=found.notes, questions=questions,
                symptom_rules=[r for r in found.symptom_rules if squash(r.source_quote) in squash(text)])
            self.s.draft_is_sample = normalize(text) == normalize((SAMPLES / "maya_instructions.txt").read_text())
            self.save()
            return self.s.draft

    def confirm_plan(self, tasks: list[Task], new: bool = True) -> None:
        """Save the reviewed tasks: a new draft, or (new=False) an edit to the current plan."""
        with self.lock:
            if not self.s.verified:
                raise ValueError("Please sign in first.")
            plan = self.s.draft if new else self.s.plan
            if not plan:
                raise ValueError("Please add your doctor's instructions first.")
            known = {t.id: t for t in plan.tasks}
            if not tasks:
                raise ValueError("The plan needs at least one task.")
            for t in tasks:
                if t.id not in known:
                    raise ValueError("Unknown task.")
                if not t.days:
                    raise ValueError(f"Please pick at least one day for \"{t.title}\".")
                if not t.title.strip() or not rules.is_time(t.time):
                    raise ValueError("Please give each task a name and a time.")
            first_time = not self.s.plan.confirmed
            # The patient may edit the name, time, and days. The doctor's words stay as they were.
            saved = [known[t.id].model_copy(update={"title": t.title.strip(), "time": t.time,
                                                  "days": [d for d in DAYS if d in t.days]}) for t in tasks]
            changed = [t for t in saved if (t.time, t.days, t.title) != (known[t.id].time, known[t.id].days, known[t.id].title)]
            plan.tasks, plan.confirmed = saved, True
            self.s.plan = plan
            if new:
                self.s.draft = None
            listing = " ".join(f"{t.title} at {clock(t.time)}." for t in saved)
            if first_time:
                self.s.seed_pending = self.s.draft_is_sample
                self._send(f"Your plan is ready. {listing} I will text you at each time.")
            elif new:
                self._send(f"Your new plan starts tomorrow. {listing}")
            else:
                self._update_today(saved)
                if changed:
                    self._send("Your plan was updated. " + " ".join(f"{t.title} is now at {clock(t.time)}." for t in changed))
            self.save()

    def _update_today(self, tasks: list[Task]) -> None:
        """Apply an edit to today, but only to tasks we have not texted about yet."""
        kept = {t.id: t for t in tasks}
        day = self.day
        day.tasks = [r for r in day.tasks if r.task_id in kept or not r.is_open]
        for r in day.tasks:
            t = kept.get(r.task_id)
            if t and r.is_open and r.texts_sent == 0 and t.time > self.hhmm:
                r.title, r.planned, r.next_text = t.title, t.time, t.time

    # ---------- the demo clock ----------

    def _open_day(self, d: date) -> None:
        """Move to a new day and list its tasks."""
        self.s.now = f"{d.isoformat()}T00:00"
        self.day.tasks = [
            TaskRecord(task_id=t.id, kind=t.kind, title=t.title, detail=t.detail, planned=t.time,
                       target_minutes=t.target_minutes, next_text=t.time)
            for t in self.s.plan.tasks if DAYS[d.weekday()] in t.days]

    def _events(self) -> list[int]:
        """The minutes today when something is due."""
        day, times = self.day, []
        for r in day.tasks:
            if r.is_open:
                times.append(rules.window_closes(r.kind, r.planned))
                if r.next_text and not self.s.paused:
                    times.append(rules.minutes(r.next_text))
        if day.tasks and not day.check_in_sent and not self.s.paused:
            times.append(rules.CHECK_IN)
        if day.tasks and not day.recap_sent and not self.s.paused:
            times.append(rules.RECAP)
        now = rules.minutes(self.hhmm)
        return sorted(max(t, now) for t in times)

    def _tick(self) -> None:
        """Do everything that is due at the current time."""
        day, now = self.day, rules.minutes(self.hhmm)
        for r in day.tasks:
            if not r.is_open:
                continue
            if now >= rules.window_closes(r.kind, r.planned):
                r.status, r.next_text = "missed", None
                if self.s.paused:
                    day.coach_notes.append(f"Reminders were paused, so {r.title.lower()} was not followed up.")
            elif r.next_text and now >= rules.minutes(r.next_text) and not self.s.paused:
                self._remind(r)
        if day.tasks and now >= rules.CHECK_IN and not day.check_in_sent and not self.s.paused:
            day.check_in_sent = True
            yesterday = self.s.days.get((self.now.date() - timedelta(days=1)).isoformat())
            unwell = yesterday and yesterday.symptoms       # no symptom names: this can show on a lock screen
            self._send(("You told me yesterday that you did not feel quite right. How is it today?") if unwell else
                       "Checking in. How are you feeling this afternoon?")
        if day.tasks and now >= rules.RECAP and not day.recap_sent and not self.s.paused:
            day.recap_sent = True
            self._recap()
        self.save()

    def _remind(self, r: TaskRecord) -> None:
        """Reminders are written by code, using numbers from the log."""
        name, goal, slept = r.title.lower(), self.s.plan.sleep_goal_hours, self.day.sleep_hours
        if r.texts_sent == 0:
            text = f"It's time for your {name}. "
            if r.kind == "medicine":
                streak = self._medicine_streak()
                text += (f"You've taken it {streak} days in a row. " if streak > 1 else "") + "Have you had today's yet?"
            elif goal and slept is not None and slept < goal - 1:
                text = (f"You slept about {hours(slept)}, {hours(goal - slept)} under your goal, so a shorter {name} is "
                        "fine today. Is now a good time?")
            else:
                text += f"Your plan says {r.target_minutes} minutes. Is now a good time?" if r.target_minutes else "Is now a good time?"
        elif r.texts_sent < rules.MAX_TEXTS - 1:
            text = f"Checking back about your {name}. Is it done? If now isn't good, tell me a time that is."
        else:
            text = f"This is my last text today about your {name}. Tell me when it's done, or say \"skip\" to leave it for today."
        r.texts_sent += 1
        r.status = "reminded"
        r.next_text = rules.next_follow_up(r.kind, r.planned, self.hhmm, r.texts_sent)
        self._send(text)

    def _medicine_streak(self) -> int:
        """Full days before today, in a row, with every medicine taken."""
        count, d = 0, self.now.date() - timedelta(days=1)
        while rec := self.s.days.get(d.isoformat()):
            taken = [t.status == "done" for t in rec.tasks if t.kind == "medicine"]
            if not taken or not all(taken):
                break
            count, d = count + 1, d - timedelta(days=1)
        return count

    def _recap(self) -> None:
        """Send the card, then one specific observation and one question."""
        plan, day = self.s.plan, self.day
        week = card.summarize(self.s.days, plan, self.now.date())
        folder = (self.path.parent if self.path else Path(tempfile.gettempdir())) / "cards"
        image = card.draw(week, folder / f"{day.date}.png")
        parts = []
        if week.medicine_planned:
            parts.append(f"You've confirmed your medicine on {week.medicine_done} of {week.medicine_planned} days this week.")
        if week.activity_name and week.activity_total:
            parts.append(f"Your {week.activity_name.lower()} total is {week.activity_total} minutes.")
        if any("call the clinic today" in n for n in day.coach_notes):
            parts.append(f"Were you able to reach {plan.clinic_name} today?")       # safety first, before any coaching
        elif plan.sleep_goal_hours and day.sleep_hours is not None and day.sleep_hours < plan.sleep_goal_hours:
            parts.append(f"Sleep was about {hours(plan.sleep_goal_hours - day.sleep_hours)} under your goal. "
                         "What would help you get to bed a little earlier tonight?")
        else:
            parts.append("How did today feel overall?")
        self._send(" ".join(parts), image=image)

    def next_event(self) -> None:
        """Jump to the next thing that happens, today or on a later day."""
        with self.lock:
            if not self.s.plan.confirmed:
                return
            for _ in range(8):
                if events := self._events():
                    self.s.now = f"{self.now.date().isoformat()}T{rules.hhmm(events[0])}"
                    return self._tick()
                self._next_day()

    def _next_day(self) -> None:
        if self.s.seed_pending:         # demo only: two sample days, then Tuesday, March 3
            for raw in json.loads((SAMPLES / "earlier_days.json").read_text()):
                self.s.days[raw["date"]] = DayRecord.model_validate(raw)
            self.s.seed_pending = False
            return self._open_day(date(2026, 3, 3))
        self._open_day(self.now.date() + timedelta(days=1))

    def advance(self, by: int) -> None:
        """Let some minutes pass, running anything that comes due on the way."""
        with self.lock:
            target = self.now + timedelta(minutes=by)
            if target.date() > self.now.date():
                self._next_day() if self.s.plan.confirmed else setattr(self.s, "now", target.isoformat()[:16])
                return self.save()
            while self.s.plan.confirmed and (events := self._events()) and events[0] <= rules.minutes(target.strftime("%H:%M")):
                self.s.now = f"{target.date().isoformat()}T{rules.hhmm(events[0])}"
                self._tick()
            self.s.now = target.isoformat()[:16]
            self.save()

    # ---------- every incoming text ----------

    def handle(self, text: str) -> None:
        with self.lock:
            if not self.s.verified:
                return                  # no consent yet, so we do not read or store it
            text = text.strip()[:1000]
            self.s.messages.append(Message(sender="patient", text=text, at=self.s.now))
            self.save()
            word = text.upper().strip(" .!")
            if word == "STOP":
                self._send("I have stopped your texts. Text START to turn them back on. In an emergency, call 911.", safety=True)
                self.s.paused = "stop"
            elif word == "START":
                self.s.paused = None
                self._send("Your texts are back on.")
            else:
                self._respond(text)
            self.save()

    def _respond(self, text: str) -> None:
        plan, day = self.s.plan, self.day

        # 1. Keyword rules. An urgent message is answered before any AI call.
        level = rules.keyword_level(text)
        if level >= Level.OVERDOSE:
            return self._urgent(level, text)
        if not plan.confirmed:
            return self._send("Please add your doctor's instructions in the app first. Then I can help each day.")
        names = [t.medicine_name for t in plan.tasks if t.medicine_name]
        medicine_question = rules.asks_medicine_change(text, names)

        # 2. The AI reads the message into fields.
        try:
            reading = self.ai.read_reply(text, self._context(), self._latest_task())
        except AIError:
            if level or medicine_question:
                return self._fixed_reply(level, medicine_question, [], text)
            return self._send(CONFUSED)

        # 3. Code decides. The AI can raise the level but cannot lower it.
        level = max(level, Level[reading.urgency])
        facts, asks_dose = self._record(reading, text)
        medicine_question = medicine_question or reading.asks_medicine_change or asks_dose
        if level >= Level.OVERDOSE:
            return self._urgent(level, text)
        met = rules.rules_met(plan.symptom_rules, self.s.days, day.date) if reading.symptoms else []
        if met:
            level = max(level, Level.CLINIC_TODAY)
        if reading.asks_question or medicine_question:
            day.questions.append(text)

        # 4. Reply: fixed text for safety, AI-written text for the rest.
        if level >= Level.CLINIC_TODAY or medicine_question:
            return self._fixed_reply(level, medicine_question, met, text)
        self._coach_reply(reading, facts, text)

    def _urgent(self, level: Level, text: str) -> None:
        self.s.paused = "safety" if self.s.paused != "stop" else "stop"
        self.day.coach_notes.append(f"{URGENT_NOTE[level]} Message: \"{text}\"")
        self._send(URGENT[level], safety=True)

    def _fixed_reply(self, level: Level, medicine_question: bool, met: list, text: str) -> None:
        parts, notes = [], self.day.coach_notes
        if level >= Level.CLINIC_TODAY:
            for r in met:
                parts.append(f"Your doctor's note says: \"{r.source_quote}\" This is day "
                             f"{rules.days_in_a_row(r.symptom, self.s.days, self.day.date)}.")
                notes.append(f"Said to call the clinic today. Rule: \"{r.source_quote}\"")
            if not met:
                notes.append(f"Said to call the clinic today. Message: \"{text}\"")
            parts.append(self._fill(CLINIC_TEXT))
        if medicine_question:
            parts.append(self._fill(MEDICINE_TEXT))
            notes.append("Did not answer a medicine question. Said to ask the clinic or pharmacist.")
        self._send(" ".join(parts), safety=True)

    def _coach_reply(self, reading: ReplyReading, facts: list[str], text: str) -> None:
        day = self.day
        took_medicine = any(self._find(u.task_id) and self._find(u.task_id).kind == "medicine" and u.status == "done"
                            for u in reading.task_updates)
        partial = any(self._find(u.task_id) and self._find(u.task_id).status == "partial" for u in reading.task_updates)
        if reading.unclear and not facts:
            return self._send(self._clarify())
        if reading.asks_question or reading.symptoms or partial:
            fallback = " ".join(facts) or f"That is a good question for {self.s.plan.doctor_name}. I added it to your log."
            try:
                reply = self.ai.write_reply(text, facts, self._context())
            except AIError:
                reply = fallback
            return self._send(reply if rules.safe_to_send(reply, self.s.plan) else fallback)
        if took_medicine and day.sleep_hours is None and not day.asked_sleep:
            day.asked_sleep = True
            facts.append("How many hours did you sleep last night?")
        self._send(" ".join(facts) or "Thank you. You can text me any time.")

    # ---------- recording what the patient said ----------

    def _record(self, reading: ReplyReading, text: str) -> tuple[list[str], bool]:
        """Update today's log. Returns facts for the reply, and whether a dose needs the clinic."""
        facts, asks_dose, day = [], False, self.day
        for u in reading.task_updates:
            if r := self._find(u.task_id):
                if fact := self._update_task(r, u, text):
                    facts.append(fact)
                asks_dose = asks_dose or (r.kind == "medicine" and u.status in ("partial", "skipped"))
        if reading.sleep_hours is not None and 0 <= reading.sleep_hours <= 24:
            if day.sleep_hours is not None and day.sleep_hours != reading.sleep_hours:
                day.corrections.append(f"Sleep was about {hours(day.sleep_hours)}, now about {hours(reading.sleep_hours)}")
            day.sleep_hours = reading.sleep_hours
            fact, goal = f"I logged about {hours(reading.sleep_hours)} of sleep.", self.s.plan.sleep_goal_hours
            if goal and reading.sleep_hours < goal:
                fact = f"I logged about {hours(reading.sleep_hours)} of sleep, {hours(goal - reading.sleep_hours)} under your goal."
                if ahead := next((r for r in day.tasks if r.kind == "activity" and r.is_open), None):
                    fact += f" I'll keep that in mind for your {ahead.title.lower()} later."
            facts.append(fact)
        for s in reading.symptoms:
            # Quote the patient. If the AI reworded the quote, keep the whole message instead.
            quote = s.quote if s.quote and s.quote.lower() in text.lower() else text
            if not any(rules.same_symptom(s.name, old.name) and old.quote == quote for old in day.symptoms):
                day.symptoms.append(SymptomReport(name=s.name, quote=quote))
            facts.append(f"I added {s.name} to your log for {self.s.plan.doctor_name}.")
        return facts, asks_dose

    def _update_task(self, r: TaskRecord, u: TaskUpdate, text: str) -> str | None:
        name = r.title.lower()
        if u.status == "delayed":
            return self._delay(r, u.time) if r.is_open else None
        status, done = u.status, u.minutes_done
        if status in ("done", "partial") and done is not None and r.target_minutes:
            status = "done" if done >= r.target_minutes else "partial"
        if r.status == status and r.minutes_done == done:
            return f"I already have your {name} in the log."
        before = None if r.is_open else daylog.outcome(r)
        at = r.resolved_at or self.hhmm         # a correction keeps the original time
        if rules.is_time(u.time) and u.time <= self.hhmm:
            at = u.time
        r.status, r.minutes_done, r.resolved_at, r.next_text, r.quote = status, done, at, None, text
        if before:
            self.day.corrections.append(f"{r.title} was \"{before}\", now \"{daylog.outcome(r)}\"")
        if status == "skipped":
            return f"I logged your {name} as skipped today."
        if r.kind == "medicine" and status == "done":
            return f"Thank you. I logged your {name} as taken at {clock(at)}."
        if done is not None and r.target_minutes:
            return f"I logged {done} of {r.target_minutes} minutes for your {name}."
        return f"I logged your {name} as {'done' if status == 'done' else 'partly done'}."

    def _delay(self, r: TaskRecord, new_time: str | None) -> str:
        name, now = r.title.lower(), rules.minutes(self.hhmm)
        at = rules.minutes(new_time) if rules.is_time(new_time) else now + rules.SPACING[r.kind]
        if at <= now:
            return f"What time should I text you about your {name}?"
        if r.texts_sent >= rules.MAX_TEXTS:
            return f"OK. That was my last reminder today for your {name}. Text me when it is done."
        if at >= rules.window_closes(r.kind, r.planned):
            if r.kind == "medicine":
                return (f"That is later than I can remind you for your {name}. If you will be late, check the label or "
                        "ask your pharmacist what to do.")
            return f"That is a bit late for today. Would you like to leave your {name} for another day?"
        r.status, r.next_text = "delayed", rules.hhmm(at)
        return f"OK. I will text you again at {clock(r.next_text)}."

    # ---------- context for the AI ----------

    def _find(self, task_id: str) -> TaskRecord | None:
        return next((r for r in self.day.tasks if r.task_id == task_id), None)

    def _latest_task(self) -> str | None:
        """The open task we texted about most recently, or else the last one we texted about."""
        texted = [r for r in self.day.tasks if r.texts_sent]
        waiting = [r for r in texted if r.is_open]
        return max(waiting or texted, key=lambda r: r.planned).task_id if texted else None

    def _clarify(self) -> str:
        r = self._find(self._latest_task() or "")
        if r and r.is_open:
            return f"Sorry, I am not sure what you mean. Is your {r.title.lower()} done?"
        return "Sorry, I am not sure what you mean. Can you say it another way?"

    def _context(self) -> str:
        """What the AI sees: the plan, today's tasks, and the same log the patient can read."""
        p = self.s.plan
        note = [f"- {t.source_quote}" for t in p.tasks] + [f"- {n}" for n in p.notes]
        note += [f"- {r.source_quote}" for r in p.symptom_rules]
        tasks = [f"- id={r.task_id} title={r.title} kind={r.kind} planned={r.planned} status={r.status}" for r in self.day.tasks]
        return (f"Now: {daylog.long_date(self.day.date)}, {self.hhmm}\n\n"
                f"Doctor: {p.doctor_name}, {p.clinic_name}\nDoctor's note:\n" + "\n".join(note) +
                "\n\nToday's tasks:\n" + ("\n".join(tasks) or "- none") +
                "\n\nLog, last 7 days:\n" + daylog.render_log(self.s.days, p, last=7))
