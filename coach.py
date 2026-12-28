"""The coach: sign-up, the daily schedule, and what happens to every incoming text."""
import secrets
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import card
import daylog
import documents
import rules
from ai import AIError
from daylog import clock, hours
from models import (DAY_NAMES, DAYS, DayRecord, Level, Message, Plan, ReplyReading, SignupCode, State, SymptomReport, Task,
                    TaskRecord, TaskUpdate)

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
WELCOME = ("Hello, I'm Sage, your daily health coach. I am an AI, not a doctor. In an emergency, call 911. "
           "Text STOP at any time to stop these texts. To begin, send me your doctor's instructions: type them here, send a "
           "photo or a PDF, or add them on the website.")


class SignupError(Exception):
    pass


def digits(phone: str | None) -> str:
    """The last 10 digits, so +1 (617) 555-0142 and 6175550142 match."""
    return "".join(c for c in phone or "" if c.isdigit())[-10:]


class Coach:
    def __init__(self, ai, path: Path | None = None, clock=datetime.now):
        self.ai, self.path, self.clock = ai, path, clock     # tests pass their own clock
        self.lock = threading.RLock()       # texts and the app can arrive at the same time
        self.last_code_at = 0.0
        self.s = State.model_validate_json(path.read_text()) if path and path.exists() else State()

    def save(self) -> None:
        if self.path:
            self.path.parent.mkdir(exist_ok=True)
            self.path.write_text(self.s.model_dump_json(indent=1))

    def start(self) -> None:
        """Check the schedule every few seconds."""
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                self.run_due()
            except Exception as e:          # one bad tick must not stop the reminders
                print(f"Schedule error: {type(e).__name__}: {e}")
            time.sleep(5)

    # ---------- small helpers ----------

    @property
    def now(self) -> datetime:
        return self.clock().replace(second=0, microsecond=0)

    @property
    def hhmm(self) -> str:
        return self.now.strftime("%H:%M")

    @property
    def day(self) -> DayRecord:
        key = self.now.date().isoformat()
        return self.s.days.setdefault(key, DayRecord(date=key))

    def _send(self, text: str, safety: bool = False, image: Path | None = None) -> None:
        """Put a text in the thread on the Messages page. After STOP, only safety texts go out."""
        if self.s.paused == "stop" and not safety:
            return
        self.s.messages.append(Message(sender="coach", text=text, at=self._stamp(), safety=safety,
                                       image=image.name if image else None))
        self.save()

    @property
    def told_to_call(self) -> bool:
        return any("call the clinic today" in n for n in self.day.coach_notes)

    def _stamp(self) -> str:
        return self.now.isoformat(timespec="minutes")

    def _fill(self, text: str) -> str:
        return text.format(clinic=self.s.plan.clinic_name)

    # ---------- sign-up ----------

    def signup(self, phone: str, consent: bool, may_register: bool = True) -> None:
        """Send a sign-in code. may_register=False (another device) only allows a number we already know."""
        with self.lock:
            if len(digits(phone)) != 10:
                raise SignupError("Please enter a 10-digit phone number.")
            if not consent:
                raise SignupError("Please agree to receive texts first.")
            known = self.s.verified and digits(phone) == digits(self.s.phone)
            if self.s.verified and not known:
                raise SignupError("This coach is already set up for another phone number.")
            if not known and not may_register:
                raise SignupError("Please sign up on the computer that runs Sage first. Then you can sign in here.")
            if time.time() - self.last_code_at < 20:
                raise SignupError("I just sent a code. Please wait 20 seconds and try again.")
            if not known:
                self.s.phone, self.s.consent_at = phone, self._stamp()
            self.last_code_at = time.time()
            self.s.code = SignupCode(value=f"{secrets.randbelow(10**6):06d}", expires=time.time() + 600)
            self._send(f"Your Sage code is {self.s.code.value}. It works for 10 minutes.", safety=True)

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
            data["time"] = t.time if rules.is_time(t.time) else rules.starting_time(t.kind, f"{t.title} {t.detail}", t.source_quote)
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
            self.s.draft_question = None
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
            self._open_today()              # a new plan starts tomorrow, so list today from the current one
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
                self._open_today(first_day=True)
                self._send(f"Your doctor's instructions are added and your plan is ready. {listing} I will text you at each time. The website shows the full plan.")
            elif new:
                self._send(f"Your new plan starts tomorrow. {listing}")
            else:
                self._update_today(saved)
                if changed:
                    self._send("Your plan was updated. " + " ".join(f"{t.title} is now at {clock(t.time)}." for t in changed))
            self.save()

    def _record_for(self, t: Task) -> TaskRecord:
        return TaskRecord(task_id=t.id, kind=t.kind, title=t.title, detail=t.detail, planned=t.time,
                          target_minutes=t.target_minutes, next_text=t.time)

    def _todays_tasks(self, tasks: list[Task]) -> list[Task]:
        return [t for t in tasks if DAYS[self.now.weekday()] in t.days]

    def _update_today(self, tasks: list[Task]) -> None:
        """Apply an edit to today, but only to tasks we have not texted about yet."""
        day, kept, today = self.day, {t.id for t in tasks}, self._todays_tasks(tasks)
        day.tasks = [r for r in day.tasks if not r.is_open or r.task_id in {t.id for t in today}
                     or (r.texts_sent and r.task_id in kept)]
        for t in today:
            r = self._find(t.id)
            if t.time <= self.hhmm:
                continue
            if r is None:
                day.tasks.append(self._record_for(t))
            elif r.is_open and r.texts_sent == 0:
                r.title, r.planned, r.next_text = t.title, t.time, t.time

    # ---------- the schedule ----------

    def run_due(self) -> None:
        """Do everything that is due now. Called every few seconds."""
        with self.lock:
            if self.s.verified and self.s.plan.confirmed:
                self._open_today()
                self._tick()

    def _open_today(self, first_day: bool = False) -> None:
        """List today's tasks, once a day. On the first day, leave out times that have already passed."""
        day = self.day
        if day.opened or not self.s.plan.confirmed:
            return
        for old in self.s.days.values():        # this computer was asleep or off when these should have closed
            for r in old.tasks:
                if r.is_open:
                    r.status, r.next_text = "missed", None
        day.opened = True
        day.tasks = [self._record_for(t) for t in self._todays_tasks(self.s.plan.tasks)
                     if not first_day or t.time > self.hhmm]
        if first_day:
            day.check_in_sent = rules.minutes(self.hhmm) >= rules.CHECK_IN
            day.recap_sent = rules.minutes(self.hhmm) >= rules.RECAP
        self.save()

    def _tick(self) -> None:
        day, now, before = self.day, rules.minutes(self.hhmm), self.day.model_copy(deep=True)
        for r in day.tasks:
            if not r.is_open:
                continue
            if now >= rules.window_closes(r.kind, r.planned):
                r.status, r.next_text = "missed", None
                if self.s.paused:
                    day.coach_notes.append(f"Reminders were paused, so {r.title.lower()} was not followed up.")
            elif r.next_text and now >= rules.minutes(r.next_text) and not self.s.paused:
                self._remind(r)
        if day.tasks and rules.CHECK_IN <= now < rules.RECAP and not day.check_in_sent and not self.s.paused:
            day.check_in_sent = True
            yesterday = self.s.days.get((self.now.date() - timedelta(days=1)).isoformat())
            unwell = yesterday and yesterday.symptoms       # no symptom names: this can show on a lock screen
            self._send(("You told me yesterday that you did not feel quite right. How is it today?") if unwell else
                       "Checking in. How are you feeling this afternoon?")
        if day.tasks and now >= rules.RECAP and not day.recap_sent and not self.s.paused:
            day.recap_sent = True
            self._recap()
        if day != before:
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
        if self.told_to_call:
            parts.append(f"Were you able to reach {plan.clinic_name} today?")       # safety first, before any coaching
        elif plan.sleep_goal_hours and day.sleep_hours is not None and day.sleep_hours < plan.sleep_goal_hours:
            parts.append(f"Sleep was about {hours(plan.sleep_goal_hours - day.sleep_hours)} under your goal. "
                         "What would help you get to bed a little earlier tonight?")
        else:
            parts.append("How did today feel overall?")
        self._send(" ".join(parts), image=image)

    # ---------- every incoming text ----------

    def handle(self, text: str, file: bytes | None = None) -> None:
        with self.lock:
            if not self.s.verified:
                return                  # no consent yet, so we do not read or store it
            self._open_today()
            is_note = rules.looks_like_note(text, self.s.plan.confirmed)
            text = text.strip()[:documents.MAX_TEXT if is_note else 1000]
            self.s.messages.append(Message(sender="patient", text=text or "Sent a photo or file", at=self._stamp()))
            self.save()
            word = text.upper().strip(" .!")
            if word == "STOP":
                self._send("I have stopped your texts. Text START to turn them back on. In an emergency, call 911.", safety=True)
                self.s.paused = "stop"
            elif word == "START":
                self.s.paused = None
                self._send("Your texts are back on.")
            elif file or is_note:
                self._read_note(text, file)
            else:
                self._respond(text)
            self.save()

    # ---------- doctor's instructions sent by text ----------

    def _read_note(self, text: str, file: bytes | None) -> None:
        # Words sent along with a file get the same safety check as any other text.
        if file and rules.keyword_level(text) >= Level.OVERDOSE:
            return self._urgent(rules.keyword_level(text), text)
        now = " If you feel any of this right now, call 911." if rules.keyword_level(text) >= Level.OVERDOSE else ""
        try:
            words, pdf = documents.read(file, self.ai) if file else (text, None)
            draft = self.add_plan(words, pdf)
        except documents.DocumentError as e:
            return self._send(str(e) + now)
        except AIError as e:
            print(f"Could not read a note sent by text: {e}")
            return self._send(("I could not read that. Please send a clearer photo, type what it says, or add it on the website."
                               if self.ai.live else "I could not read that one. Try the sample doctor's note.") + now)
        if not draft.tasks:
            self.s.draft = None
            return self._send("I did not find anything to do each day in that. Please send the part with your medicines or activities." + now)
        listing = "\n".join(f"\u2022 {t.title}, {clock(t.time)}{', ' + self._day_list(t.days) if t.days else ''}" for t in draft.tasks)
        check = [t.title.lower() for t in draft.tasks if t.unclear]
        self._ask_about_draft(f"I read your note from {draft.doctor_name}. This is what I would text you about:\n{listing}\n" +
                              (f"Please check your {' and '.join(check)} on the website. I could not match it to the note word for word.\n" if check else "") +
                              (now.strip() + "\n" if now else ""))

    @staticmethod
    def _day_list(days: list[str]) -> str:
        return "every day" if len(days) == 7 else ", ".join(DAY_NAMES[d] for d in days)

    def _ask_about_draft(self, before: str = "") -> None:
        """Ask for any missing days, one task at a time, and then for a yes. Nothing starts without it."""
        missing = next((t for t in self.s.draft.tasks if not t.days), None)
        if missing:
            ask = (f"Which {missing.days_per_week or ''} days".replace("  ", " ") + f" would you like for your {missing.title.lower()}? "
                   "For example: Mon, Wed, Fri.")
        else:
            ask = "Is this right? Reply YES to start or NO to leave it. The website shows each item beside your doctor's words."
        self.s.draft_question = before + ask
        self._send(self.s.draft_question)

    def _answer_draft(self, text: str) -> bool:
        """Was this text an answer about the draft? With a plan running, only right after we asked, because "yes" could
        also mean "yes, I took it"."""
        last = next((m.text for m in reversed(self.s.messages) if m.sender == "coach"), None)
        if not self.s.draft or not self.s.draft_question or self.s.plan.confirmed and last != self.s.draft_question:
            return False
        missing = next((t for t in self.s.draft.tasks if not t.days), None)
        if rules.says_no(text):
            self.s.draft = self.s.draft_question = None
            self._send("OK, I did not add it. You can send the note again, or add it on the website and change it there.")
        elif missing and (days := rules.read_days(text)):
            missing.days = days
            wanted = missing.days_per_week
            self._ask_about_draft(f"{missing.title}: {self._day_list(days)}. " +
                                  (f"Your note says {wanted} days, and you picked {len(days)}. " if wanted and wanted != len(days) else ""))
        elif not missing and rules.says_yes(text):
            self.confirm_plan(self.s.draft.tasks)
        elif self.s.plan.confirmed:
            return False
        else:
            self._ask_about_draft("Sorry, I did not understand that. ")
        return True

    def _respond(self, text: str) -> None:
        plan, day = self.s.plan, self.day

        # 1. Keyword rules. An urgent message is answered before any AI call.
        level = rules.keyword_level(text)
        if level >= Level.OVERDOSE:
            return self._urgent(level, text)
        names = [t.medicine_name for t in plan.tasks if t.medicine_name]
        medicine_question = rules.asks_medicine_change(text, names)
        if not (level or medicine_question) and self._answer_draft(text):
            return
        if not plan.confirmed:
            if level or medicine_question:
                return self._fixed_reply(level, medicine_question, [], text)
            return self._send(("Hello! " if rules.is_greeting(text) else "") + "Please send me your doctor's instructions first. Type them here, send a photo or a PDF, or add "
                              "them on the website. Then I can help each day.")

        # 2. The AI reads the message into fields.
        try:
            reading = self.ai.read_reply(text, self._context(), self._latest_task())
        except AIError:
            if level or medicine_question:
                return self._fixed_reply(level, medicine_question, [], text)
            return self._send(self._hello() if rules.is_greeting(text) else CONFUSED)

        # 3. Code decides. The AI can raise the level but cannot lower it.
        level = max(level, Level[reading.urgency])
        facts, asks_dose = self._record(reading, text)
        medicine_question = medicine_question or reading.asks_medicine_change or asks_dose
        if level >= Level.OVERDOSE:
            return self._urgent(level, text)
        met = rules.rules_met(plan.symptom_rules, self.s.days, day.date) if reading.symptoms else []
        if met:
            level = max(level, Level.CLINIC_TODAY)
        if (reading.asks_question or medicine_question) and not rules.is_greeting(text):     # "how are you?" is not for the doctor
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
        if reading.asks_question or reading.symptoms or partial or not facts:      # not facts: ordinary conversation
            fallback = (" ".join(facts) or (self._hello() if rules.is_greeting(text) else "")
                        or (f"That is a good question for {self.s.plan.doctor_name}. I added it to your log." if reading.asks_question else "")
                        or (self._clarify() if reading.unclear else "Thank you. You can text me any time."))
            try:
                reply = self.ai.write_reply(text, facts, self._context())
            except AIError:
                reply = fallback
            return self._send(reply if rules.safe_to_send(reply, self.s.plan) else fallback)
        if took_medicine and day.sleep_hours is None and not day.asked_sleep:
            day.asked_sleep = True
            facts.append("How many hours did you sleep last night?")
        self._send(" ".join(facts))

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

    def _hello(self) -> str:
        """An answer to "hi" for when the AI is not available."""
        ahead = [r for r in self.day.tasks if r.is_open and r.next_text]
        if ahead:
            r = min(ahead, key=lambda r: r.next_text)
            return f"Hello! Your {r.title.lower()} is next, at {clock(r.next_text)}. How are you feeling?"
        return "Hello! Nothing else is planned for today. How are you feeling?"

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
        texts = [f"- {'Patient' if m.sender == 'patient' else 'You'}: {m.text[:300]}" for m in self.s.messages[-9:-1]
                 if "Sage code" not in m.text]       # the last one is the message being answered
        schedule = [f"- {t.title}: {t.time} on {self._day_list(t.days)}" for t in p.tasks]
        return (f"Now: {daylog.long_date(self.day.date)}, {self.hhmm}\n\n"
                f"Doctor: {p.doctor_name}, {p.clinic_name}\nDoctor's note:\n" + "\n".join(note) +
                "\n\nReminder times:\n" + "\n".join(schedule) +
                "\n\nToday's tasks:\n" + ("\n".join(tasks) or "- none") +
                "\n\nLog, last 7 days:\n" + daylog.render_log(self.s.days, p, last=7) +
                "\n\nThe conversation so far:\n" + ("\n".join(texts) or "- none"))
