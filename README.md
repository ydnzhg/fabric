# Daily Health Coach

A coach that turns a doctor's instructions into daily texts, follows up until each task is settled, and keeps a plain-text log for the next visit. Track A, patient-facing. All patient data is fictional.

## Run it

Needs Python 3.11 or later. No API key or iPhone is needed for the demo script.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python app.py          # then open http://localhost:8000/demo
.venv/bin/python -m pytest       # tests
```

Sign up with any 10-digit number, upload `samples/maya_instructions.pdf`, and pick 5 walking days including Tuesday. "Next event" moves the clock. The replies to type are in [SPEC.md, section 5](SPEC.md#5-demo-script).

| Option | How |
|---|---|
| Live AI, for your own notes and replies | `cp .env.example .env` and set `ANTHROPIC_API_KEY`. Or run `ant auth login` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)) and set `COACH_AI=live` |
| App on an iPhone | `app.py --phone`, then open the printed address in Safari on the same Wi-Fi |
| Real iMessages, Mac only | `brew install steipete/tap/imsg`, set `PATIENT_PHONE` in `.env`, give your terminal Full Disk Access, then `app.py --phone --imessage` |

**What is simulated:** time (a demo clock), texting (unless `--imessage` is on), the two earlier log days, and the AI (unless you add a key). Saved responses replay what the real calls would return for the demo script, and any other message gets "I did not understand that".

## Problem

Older patients leave a visit with instructions to follow every day. A reminder app asks once, cannot understand "later, I'm at breakfast", and cannot say why a pill matters to someone who feels fine. Symptoms that come back day after day may go unmentioned until the next appointment.

## Solution

The patient uploads the note and checks each task beside the doctor's own sentence. The coach then works by text. It reminds, reschedules, answers questions, and logs what the patient says in their own words. Each evening it sends a card of the week so far. When a symptom meets the doctor's own rule, such as "call if dizziness lasts more than 2 days", it says to call that day.

## Technical approach

Python and FastAPI, one JSON file for storage, and plain HTML. The iMessage channel uses the `imsg` tool on a Mac.

Claude (`claude-opus-5-6`) does three jobs: extract the plan, read each reply into fields, and write replies to questions, symptoms, and partly done tasks. Code does everything where a mistake could hurt someone:

- Keyword rules run before the AI and still work when it is down. The AI can raise the urgency of a message but cannot lower it.
- Emergency, clinic, and medicine-change replies are fixed text.
- Every extracted task must quote the document, and nothing is sent until the patient confirms.
- AI-written texts are checked before sending. One that names a medicine or suggests changing it is replaced.

`rules.py` holds the safety and reminder rules with no AI calls.

## How you built with AI

<!-- TODO, in your own words: the tools you used, where they helped most, and one place you corrected or overrode the AI. -->

## Impact

- **Main measure:** the share of planned tasks with a confirmed outcome by the end of the day, compared with a single daily reminder.
- **Earlier symptom reports:** days between a symptom's first mention and a call to the clinic.
- **Safety:** missed emergencies (target zero), false alarms per patient per month, and misread replies found by checking logs by hand.
- **Trust:** how many patients text `STOP`, and whether doctors use the log at the visit.

## Limitations and risks

- **Missed or false alarms.** The keyword list is short and no clinician has reviewed it. "No chest pain today" sets off a false alarm. It needs clinical review and testing on real messages.
- **Self-reported.** "Took it" may not be true. The log records what the patient said, not proof.
- **No human is watching.** The coach tells the patient to call but does not alert anyone. A real version needs a clinic contact and a plan for unanswered alerts.
- **Reminder windows are demo values.** A pharmacist would need to set them for each medicine.
- **Privacy.** The app uses plain HTTP on the local network and an unencrypted file, and live mode sends the note and texts to the Claude API. Real use needs encryption, accounts, and signed health-data agreements.
- **iMessage from a Mac suits one demo patient.** A real version would use a registered texting service.
- **English only,** and a task the AI misses cannot be added by hand yet.

## Next steps

With two more weeks: review the safety rules with a clinician, build a test set of realistic replies to measure misreadings, run on the real clock with a registered texting service, send clinic alerts, and try it with a few older adults.

## Time spent

<!-- TODO: your honest total, including planning, the recording, and this README. -->
