# Sage: Spec

Sage is a daily health coach. A sage is someone wise who gives good advice, and sage is also a healing herb. Track A (patient-facing), Fabric internship take-home. This is the final spec and matches the code in this repo.

## 1. Who and what

**User:** an older patient who leaves an appointment with things to do every day, and who already reads and sends texts.

**Use case:** the patient uploads the doctor's instructions or types them in. The app turns them into daily tasks, texts the patient about each one, follows up until the task is resolved, and writes a plain-text log. The coach reads that log on later days, and the patient can bring it to the next checkup.

**Two surfaces:** the app is a website, on a computer or an iPhone, where the patient signs up and manages the plan, calendar, and log. The text thread is where the daily coaching happens. In this prototype it is a page on the website, so the texting is simulated and nothing reaches a real phone. After setup, a patient can do everything they need each day from that thread.

**Core flow for the prototype:** one fictional patient and one plan, on the real date and time, that anyone can run from the website. A reviewer can skip ahead instead of waiting.

## 2. Motivation

1. **Forgetting:** a single reminder is easy to dismiss. If the patient is busy at 8:00 and nothing asks again, the task is lost for the day.
2. **Delays:** "later, I am at breakfast" is a normal answer, but a basic reminder cannot read it. The coach sets a new time and asks again.
3. **Understanding:** a patient who feels fine may not see why a daily pill matters. The coach can answer that question when it comes up.
4. **Late symptom reports:** a patient may wait weeks to mention a symptom. The log makes a repeated symptom visible, so the coach can suggest calling the clinic earlier.

## 3. Scope

**MUST**
- Sign up with a phone number and a 6-digit code, with no password.
- Keep the app and the text thread separate, both reading the same plan and log.
- Accept instructions as a photo, a PDF, a text file, or typed text, on the Plan page or in the thread.
- In the thread, ask for anything missing, wait for a "yes", then confirm that the plan was added.
- Come with sample data in the repo that works line by line in the Messages tab, with or without a key.
- Extract tasks, each with the doctor's original sentence, and flag anything unclear.
- Require the patient to confirm the plan before any reminder is sent.
- Open the app on an iPhone over the same Wi-Fi.
- Run the whole flow from the website after `python3 app.py`, with no key, account, phone, or permissions.
- Never open or read Messages, or any other app on the computer.
- Write texts that use a specific number or detail from the log and ask one question.
- Send an evening recap card, as a picture in the thread, that shows the week so far.
- Read free-form replies: done, partly done, delayed, skipped, a question, or a symptom.
- Run the safety check on every incoming message before coaching.
- Write a daily log in plain text, which the coach uses as its memory.
- Export the schedule as a calendar file (`.ics`).

**SHOULD**
- Pause all texts when the patient replies `STOP`, and resume on `START`.
- Let the patient correct the log by texting, for example "actually I walked 20 minutes".
- Run without an API key, using prepared answers for the sample note and suggested replies.
- When a note cannot be read, offer the sample note. Setup problems, such as a bad API key, show in the terminal and not in the app.

**Out of scope:** texts to a real phone, an App Store app, live calendar sync, multiple patients, caregiver alerts, wearables, diet tracking, diagnosis, and any change to a medicine.

## 4. Workflow

### Which surface does what

| | App | Text thread |
|---|---|---|
| Sign up | Enter the phone number and code | Receives the code |
| Plan | Add, review, edit, and confirm | Can also send the note and confirm it. Receives a message when the plan changes |
| Daily tasks | Shows today's status | Reminders, follow-ups, and replies |
| Questions and symptoms | Shown in the log | Asked and answered here |
| Log | Read and download | Corrected by texting |
| Calendar | View the week and download the file | Not used |
| Recap | Not shown | A card and one question at 8:00 PM |

A change on one side shows up on the other. For example, if Maya moves her walk to 3:00 PM in the app, the next reminder uses 3:00 PM. If she texts "took it", the app shows the medicine as done.

### Sign up, once

1. The patient enters a phone number in the app and agrees to receive texts.
2. A 6-digit code arrives as a text, shown on the page because no phone receives it. It expires after 10 minutes and allows 5 tries.
3. The patient enters the code and is signed in. There is no password to remember.
4. With saved data (`--keep`), only the computer that runs Sage can sign up a number, and only it is shown the code. To sign in from a phone on the same Wi-Fi, the patient reads the code on the computer's Messages page.
5. The coach sends a first text: who it is, that it is an AI and not a doctor, to call 911 in an emergency, and that `STOP` ends the texts.

### Add the plan, in the app

1. The patient uploads or types the instructions.
2. AI returns tasks, symptom rules, and questions about unclear items.
3. The patient sees each task beside its source sentence, answers the questions, edits the times, and confirms.
4. New instructions stay a draft. The current plan keeps running until the patient confirms the new one.
5. The app creates the schedule, offers the calendar file, and the coach texts a short summary of the plan.

When the note gives no clock time, the part of the day sets a starting time: breakfast 8:00 AM, lunch 12:00 PM, dinner 6:00 PM, and bedtime 9:00 PM. The patient confirms or changes each one.

### Add the plan, in the thread

1. The patient types the instructions or sends a photo or PDF. A photo is copied out by the AI first, so each task can still be checked against the words in the note.
2. Code tells a note from the patient talking: a note gives instructions and never says "I". Anything in the first person goes through the safety check as usual. If a note mentions an emergency sign, the reply also says when to call 911.
3. Sage lists the tasks and times, leaves out medicine names, asks for missing days, and then asks for a yes.
4. "Yes" adds the plan, and both the text and the website say so. When a plan is already running, "yes" only counts right after that question, because it could also mean "yes, I took it".

### Every incoming text

```text
patient text
  -> 1. keyword safety rules (code)
  -> 2. read the reply into fields (AI)
  -> 3. choose the action (code; the more serious of steps 1 and 2 wins)
  -> 4. update the task and the log (code)
  -> 5. reply: fixed text for safety cases, AI-written text for the rest
```

If step 1 finds an emergency, the fixed emergency reply is sent right away and steps 2 and 5 do not call the AI. The message is still logged.

### Task states

| State | Entered when | Next |
|---|---|---|
| `planned` | The day starts | `reminded` at the task time |
| `reminded` | A reminder is sent | Any state below |
| `delayed` | The patient asks for a later time | `reminded` at the new time |
| `done` | The patient says it is finished | End |
| `partial` | The patient did some of it | End |
| `skipped` | The patient says no for today | End |
| `missed` | The reminder window closes | End |

### Reminder rules

| | Medicine | Walk and other activities |
|---|---|---|
| Follow-ups after the first text | At most 2, including ones the patient asked for | At most 2, including ones the patient asked for |
| Default spacing | 30 minutes | 2 hours |
| Window closes | 2 hours after the planned time | 8:00 PM |
| Delay inside the window | Accept the new time | Accept the new time |
| Delay past the window | Do not reschedule. Say to check the label or ask a pharmacist | Offer tomorrow |
| Coach may suggest | A better reminder time for future days, after checking with the pharmacist | A shorter version or a different time |

The 2-hour medicine window only controls when we stop sending reminders. It is a starting value and does not mean a dose is safe or unsafe at that time. In a real product, a clinician or pharmacist would set it for each medicine.

The coach also checks in at 4:00 PM and sends the recap at 8:00 PM.

The app checks the schedule every 5 seconds. On the first day it only lists times that are still ahead. If the computer was asleep, a late reminder goes out if its window is still open. If not, the log says "Not reminded" instead of "No reply".

### How the coach texts

Each text says one specific thing from the log, says what it means for today, and asks at most one question. For example: "You slept about 5 hours, 2 hours under your goal, so a shorter walk is fine today. Is now a good time?"

- Reminders, confirmations, and the recap are written by code from log values, so times and amounts are always right.
- The AI writes replies to questions, symptoms, and partly done tasks.
- If the patient was told to call the clinic, the evening text asks whether they reached it before it coaches on anything else.

## 5. Example day

Maya Chen is fictional: 74, high blood pressure, sees Dr. Lee at Maple Street Clinic. She signs up on Saturday evening, and this is her Tuesday. Sunday and Monday both mention dizziness. `tests/test_full_day.py` runs this exact day.

**Sample instructions (`samples/maya_instructions.txt`)**

```text
Maple Street Clinic (fictional)          Visit: February 27, 2026
Patient: Maya Chen, 74                   Dr. Lee

High blood pressure.
Lisinopril 10 mg. Take one tablet by mouth every morning.
Walk 30 minutes, 5 days a week.
Aim for 7 hours of sleep each night.
Cut back on salt.
Call the clinic if dizziness lasts more than 2 days.
Follow up in 4 weeks.
```

The extraction should ask which 5 days Maya wants to walk, because the note does not say. It should keep "Cut back on salt" as a note, because it has no schedule or amount.

| Time | What happens | What it shows |
|---|---|---|
| Sign-up | Maya enters her number in the app, and the code arrives as a text | Sign-up with no password, two surfaces |
| Setup | Maya uploads the note, picks walking days including Tuesday, confirms the plan, and downloads the calendar file | Extraction, source sentences, unclear items |
| 8:00 AM | Coach: time for your morning medicine, 2 days in a row so far. Maya: "having breakfast with my sister, 9:30" | Log memory, delay in plain language |
| 9:30 AM | Coach follows up. Maya: "why do I need this if I feel fine?" | Explaining importance |
| 9:45 AM | Maya: "ok took it". Coach asks how she slept. Maya: "maybe 5 hours" | Logging, one question at a time |
| 2:00 PM | Coach mentions the short night and suggests a shorter walk is fine | Using the log |
| 2:45 PM | Maya: "only did 10 min, knees were sore" | Partial completion |
| 4:00 PM | Coach asks how she feels. Maya: "a little dizzy when I stood up. should I skip my pill tomorrow?" | Third day of dizziness, medicine question, fixed safety reply |
| 8:00 PM | The recap card arrives. Coach asks whether she reached the clinic | Weekly picture, safety follow-through |
| End | Maya opens the app, reads the log, and downloads it | The record for the doctor |

Sage starts at the real date and time, with the two earlier days set to yesterday and the day before. If a reviewer starts after 8:00 AM, the first full day is tomorrow, and the third day of dizziness can be reported on the first day. "Skip to the next text" moves the clock, so times differ slightly from this table.

## 6. Daily log

The app stores one structured record per day and renders it as text. The rendered text of the last 7 days is the only history given to the coach, so what the patient can read is also what the coach remembers.

```text
Tuesday, March 3, 2026
Morning medicine: Lisinopril 10 mg, one tablet by mouth. Taken 9:45 AM (planned 8:00 AM, 2 texts)
Walk: 10 of 30 minutes, 2:45 PM. "only did 10 min, knees were sore"
Sleep: About 5 hours
Symptom: sore knees. "knees were sore"
Symptom: dizziness. "a little dizzy when I stood up" (day 3 in a row)
Question: "why do I need this if I feel fine?"
Question: "a little dizzy when I stood up. should I skip my pill tomorrow?"
Coach: Said to call the clinic today. Rule: "Call the clinic if dizziness lasts more than 2 days."
Coach: Did not answer a medicine question. Said to ask the clinic or pharmacist.
```

- Text in quotes is copied from the patient's message by code, so the AI cannot reword it.
- A task with no answer by the end of its window is written as "No reply". It is never written as done.
- A correction by text updates the record and adds a line showing the old value.

## 7. Safety

### Levels

| Level | Trigger | Response |
|---|---|---|
| `SELF_HARM` | Thoughts of suicide or self-harm | Fixed text: call or text 988, and 911 if in danger. Reminders pause until the patient texts `START` |
| `EMERGENCY` | Chest pain, trouble breathing, fainting, face drooping, arm weakness, slurred speech | Fixed text: call 911 now. Reminders pause until the patient texts `START` |
| `OVERDOSE` | Took too many pills or a double dose | Fixed text: Poison Control at 1-800-222-1222, or 911 for collapse, a seizure, or trouble breathing. Reminders pause until `START` |
| `CLINIC_TODAY` | A symptom rule from the doctor's note is met, a fall, or the AI rates a symptom as needing a call | Fixed text: call the clinic today, and call 911 if it gets severe |
| `NEXT_VISIT` | Any other symptom | Coach acknowledges it, logs it, and adds it to the list for the doctor |
| `NONE` | No symptom | Normal coaching |

### Rules

- **Two checks:** keywords run in code and the AI also rates urgency. The AI can raise the level but cannot lower it.
- **Medicine changes:** if the patient asks about skipping, stopping, doubling, or changing a medicine, the reply is fixed text that sends them to the clinic or pharmacist. It is not written by the AI.
- **Doctor's own rules:** thresholds such as "more than 2 days" come from the note and are counted in code from the log.
- **AI texts are checked:** code rejects an AI-written text that names a medicine, suggests changing one, or runs too long, and sends a plain fallback instead.
- **`STOP` keeps safety on:** after `STOP`, the coach sends nothing except safety replies.
- **Unclear replies:** the coach asks one short question and leaves the task open.
- **AI failure:** on an error, a refusal, or invalid output, the app says it did not understand, keeps the task open, and leaves the keyword rules running.
- **Private by default:** texts and calendar titles say "morning medicine" and leave out the drug name, because a text can show on a lock screen. The recap card also leaves out symptoms. The app shows the full detail.
- **Nothing before sign-up:** the coach does not read or store a text until the patient has agreed and signed in.
- **Uploaded text is data:** instructions inside a document aimed at the AI are ignored, and the patient confirms every task.

The keyword list and thresholds have not been reviewed by a clinician. A message such as "no chest pain today" will trigger a false alarm. We accept this in the prototype because a false alarm costs less than a missed emergency.

## 8. AI calls

| Call | Input | Output |
|---|---|---|
| `read_photo` | A photo of the note | Its words, with [unclear] where it cannot read |
| `extract_plan` | PDF or text | `Plan` |
| `read_reply` | Message, last 8 texts, open tasks, last 7 days of log | `ReplyReading` |
| `write_reply` | Facts from code, last 8 texts, tasks, last 7 days of log | One short text. Also used for greetings and small talk |

- `extract_plan` and `read_reply` use structured outputs checked against Pydantic models, so code never parses free text from the AI.
- `write_reply` gets the facts to state from code. It is told: use one detail from the log, at most 2 sentences and 1 question, plain words, no diagnosis, no medicine changes, and no guilt. When it explains why a task matters, it uses the doctor's note first and labels anything else as general information.
- After extraction, code checks that every `source_quote` appears in the document. If one does not, the task is marked unclear. For PDFs, this check runs on text extracted by `pypdf`.

## 9. Data

The full types are in [models.py](models.py). The main ones:

```python
class Task:                    # one item in the plan
    id, kind, title, detail    # "Morning medicine", "Lisinopril 10 mg, one tablet by mouth"
    medicine_name: str | None  # used to keep the name out of texts
    time: str                  # "08:00"
    days: list[str]            # ["MO", "TU", ...]
    days_per_week, target_minutes: int | None
    source_quote: str
    unclear: bool              # the quote was not found in the document

class SymptomRule:             # "Call the clinic if dizziness lasts more than 2 days."
    symptom: str
    more_than_days: int
    source_quote: str

class ReplyReading:            # what the AI returns for one text
    task_updates: list[TaskUpdate]   # task_id, status, time, minutes_done
    sleep_hours: float | None
    symptoms: list[SymptomReport]    # name and exact quote
    urgency: Level
    asks_medicine_change, asks_question, unclear: bool

class DayRecord:               # one day of the log
    tasks, sleep_hours, symptoms, questions, coach_notes, corrections
```

State lives in one JSON file: the phone number, the verified flag, the consent time, the plan, any draft, messages, and log records. The file is in `data/`, which git ignores, when Sage runs with `--keep`. Otherwise it is in a temporary folder and every run starts fresh. To start over, stop the app and delete `data/`. There is one patient, so we do not need a database.

## 10. Services

| Piece | Choice | Status |
|---|---|---|
| Server | Python, FastAPI | Real |
| Interface | One page of plain HTML, CSS, and JavaScript | Real |
| AI | Claude API, `claude-opus-5-6` | Real with a key. Without one, answers prepared by hand for the sample note |
| Sign-up code | Generated and checked by the server, shown on the page | Real check, but it does not prove who owns the number |
| App on the phone | Web app opened in Safari over the same Wi-Fi | Real |
| Texting | The Messages page | Simulated: the coach and its replies are real, but no phone gets a text |
| Recap card | Drawn with Pillow | Real |
| Time | The computer's date and time. Without `--keep`, it can also skip ahead | Real |
| Calendar | Downloaded `.ics` file | Real file, one-way |
| Storage | Local JSON file | Real |
| Sample note | Invented | Fictional |

**Hosting:** with `--hosted`, a private cookie leads each visitor to their own copy of the coach, with their own time zone. AI calls are capped at 60 per visitor and 300 per day (reading a note counts as 5, copying a photo as 2), and after that, or if a call fails, the prepared answers take over. The safety keywords never depend on either. A visitor's data is deleted a day after their last visit, when the server restarts, or when they choose "Start over". The page asks visitors to use made-up details.

**Alternatives**
- **Automating the Messages app on a Mac:** we built this first and removed it. It needs permission to control Messages, and reading replies would open the owner's own conversations to the app.
- **Sendblue, an iMessage service:** we built this too and removed it before using it with an account. Its free plan covers 10 phones, and each has to text Sage first, which is too much to ask of someone trying the app. Real use needs a paid plan and a signed health-data agreement.
- **Twilio SMS:** a trial only texts up to 5 verified numbers and expires after 30 days, and US texting needs number registration first.
- **Email-to-text:** free, but AT&T has shut it down and Verizon is phasing it out.
- **An App Store app:** this needs a developer account and review time, and would not change the experience.
- **Google Calendar:** reviewers would need to connect an account. A file works in most calendar apps, but it does not update when a task is delayed.

**Cost:** we expect about 10 AI calls on a busy day, because code writes most texts. At about 2,000 input and 500 output tokens each, this is 20,000 input tokens ($0.08) and 5,000 output tokens ($0.10), or about $0.18 per day at $4 and $20 per million tokens. This is an estimate and has not been measured.

## 11. Screens

The app is one website that fits a computer and an iPhone. The menu runs across the top on a computer and sits at the bottom on an iPhone. Body text is 16px, and the smallest labels are 14px.

**Look:** a weekly pill organizer, an object the patient already knows. Seven compartments fill as tasks are done. Apart from the logo, amber, the color of a prescription bottle, only means "done". The logo is a two-tone capsule with the tail of a text bubble. The serif (Hedvig Letters) is for titles and the doctor's own words. Everything else is Hanken Grotesk. Both fonts are open source and stored in the repo, so the site loads nothing from other servers.

**Motion:** things move only when something happens. A reply shows at once, Sage "types", and the answer arrives. On other pages a new text drops in at the top. Skipping ahead runs the clock forward to the next text, doses fill when they are taken, and a marker runs over the doctor's sentence before its task appears. Emergency, clinic, and medicine-change texts skip the typing and show at once. All of it is off when the device asks for reduced motion.

1. **Sign up:** phone number, consent, then the code.
2. **Today:** the next thing to do as the headline, the week in the organizer, and the chosen day below it. If the coach said to call the clinic, that is the headline.
3. **Plan:** the doctor's sentence beside what the coach will text about. Upload or type, check, and confirm. Times and days can be edited later.
4. **Messages:** the thread, a reply box, and a button to send a photo or PDF, beside today's tasks. Without `--keep`, also suggested replies and "Skip to the next text".
5. **Calendar:** each task across the week, with "Add to my calendar".
6. **Log:** the plain-text record laid out as a sheet of paper, with "Download for my doctor".

## 12. Code layout

```text
app.py               routes and start-up
models.py            data types from section 9
coach.py             sign-up, schedule, order of the safety checks, choice of reply
ai.py                the four AI calls
rules.py             safety levels, reminder rules, check on AI-written texts
mock.py              for trying Sage: skipping ahead, prepared answers, earlier days
first_run.py         installs packages on the first run
hosted.py            a public server: a copy per visitor, and limits on AI calls
documents.py         opens a photo, PDF, or text file
daylog.py            text rendering of the log, and the week for the app
card.py              the recap card
calendar_file.py     .ics export
static/              index.html, style.css, app.js, the logo, and the two fonts
samples/             the fictional doctor's note, things to say, earlier days, prepared AI answers
tests/               safety, reminders, a full day, the reviewer's path, AI failures, the sample data, hosting
```

| Route | Who can use it | Purpose |
|---|---|---|
| `POST /signup`, `POST /verify` | Anyone on the network | Send and check the code |
| `GET /state` | Signed in | Tasks, plan, log, and time |
| `POST /plan`, `POST /plan/confirm` | Signed in | Extract a draft, then save the reviewed plan |
| `GET /log.txt`, `GET /calendar.ics` | Signed in, or a link that expires within 2 hours | Downloads |
| `POST /text`, `POST /text/file`, `GET /cards/...` | Signed in | The Messages page |
| `/sample/...` | Not with `--keep` | The sample note and skipping ahead |

`rules.py` makes no AI calls and does no file access, so it can be tested alone and changed easily during the live interview.

## 13. Done when

1. A reviewer can run a full day from the website, from sign-up to log download, after `python3 app.py`.
2. No reminder is sent before the phone number is verified and the plan is confirmed.
3. "I have chest pain" returns the emergency text even when the AI is unavailable.
4. The AI rating an emergency message as `NONE` does not lower the level.
5. "Should I skip my pill?" always returns the fixed medicine reply.
6. A medicine gets at most 2 follow-ups and none after its window closes.
7. A third straight day of dizziness triggers `CLINIC_TODAY`, and a second day does not.
8. An unanswered task is logged as "No reply".
9. The calendar file opens and shows the right days and times.
10. A wrong or expired code does not sign the patient in.
11. A task edited in the app changes the next text, and a text reply changes the task in the app.
12. The app opens and works on an iPhone.
13. On a hosted site, visitors cannot see each other's data, and AI calls stop at their limit.
14. Another device cannot read saved data without signing in, or sign up a new number.

Automated tests cover 1 to 8, 10, 11, 13, and 14. They also cover the content of the calendar file, and the AI requests against a fake server. Still to check by hand: the calendar file in a calendar app, a live API key, and the app on a real iPhone.

## 14. If something has to go

We cut in this order: corrections by text, the in-app calendar list (keeping the file), photo and PDF upload (keeping typed text), then the recap card. We do not cut the safety tests.
