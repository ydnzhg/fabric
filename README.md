# Sage

A daily health coach that turns a doctor's instructions into daily texts, follows up until each task is settled, and keeps a plain-text log for the next visit. Track A, patient-facing. All patient data is fictional.

## Run it

```sh
python3 app.py
```

Then open **http://localhost:8000**. That is all: the first run installs its packages into `.venv`. It needs Python 3.11 or later, and works without an API key, an account, or a phone. It never opens Messages or any other app on your computer.

1. Sign up with any 10-digit number. The code appears on the page.
2. On **Plan**, choose "Use the sample note", pick 5 walking days, and confirm.
3. On **Messages**, press "Skip to the next text" and answer with the suggested replies. **Today** and **Log** fill in as you go. Try "I have chest pain" too.

**What is real and what is not.** The website, coach, safety rules, log, calendar file, and recap card are the real code. Sage starts at the real date and time, and texts arrive when they are due. To save you the wait, you can skip ahead, and two earlier days are made up. Without a key, the AI answers were prepared by hand. Restart to begin again.

| Extra, all optional | How |
|---|---|
| Live AI, for your own note and free-form replies | `cp .env.example .env` and set `ANTHROPIC_API_KEY`, then restart |
| Texts on a real phone | Set the three `SENDBLUE` lines in `.env`. [Sendblue](https://www.sendblue.com/pricing) is a messaging service with a free plan. Each phone has to be added there and text the Sage number once |
| Remember everything between runs | Add `--keep`. No made-up days and no skipping |
| Open the site on a phone | Add `--phone` and use the printed address on the same Wi-Fi |
| Tests | `.venv/bin/python -m pytest` |

## Problem

Older patients leave a visit with instructions to follow every day. A reminder app asks once, cannot understand "later, I'm at breakfast", and cannot say why a pill matters to someone who feels fine. Symptoms that come back day after day may go unmentioned until the next appointment.

## Solution

The patient uploads the note and checks each task beside the doctor's own sentence. The coach then works by text. It reminds, reschedules, answers questions, and logs what the patient says in their own words. Each evening it sends a card of the week so far. When a symptom meets the doctor's own rule, such as "call if dizziness lasts more than 2 days", it says to call that day.

## Technical approach

Python and FastAPI, one JSON file for storage, and plain HTML, CSS, and JavaScript. Texts appear on the website. With keys, they also go to a phone through the Sendblue API, and Sage checks there for replies every 3 seconds.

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
- **Reminder windows are starting values.** A pharmacist would need to set them for each medicine.
- **Privacy.** The app uses plain HTTP on the local network and an unencrypted file, and it sends the note and texts to the Claude API. With Sendblue on, texts pass through that service too, and can arrive as SMS if the phone has no iMessage. Real use needs encryption, accounts, and signed health-data agreements.
- **`STOP` on a real phone stops everything.** Sendblue then blocks all texts to that phone, so a safety reply only shows on the website.
- **One patient, one computer.** Texts only go out while Sage is running. The Sendblue path is tested against a fake server, not yet with a real account.
- **English only,** and a task the AI misses cannot be added by hand yet.

## Next steps

With two more weeks: review the safety rules with a clinician, build a test set of realistic replies to measure misreadings, move to a hosted server with a dedicated texting number, send clinic alerts, and try it with a few older adults.

## Time spent

<!-- TODO: your honest total, including planning, the recording, and this README. -->
