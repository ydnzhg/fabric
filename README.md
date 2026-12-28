# Sage

A daily health coach that turns a doctor's instructions into daily texts, follows up until each task is settled, and keeps a plain-text log for the next visit. Track A, patient-facing. All patient data is fictional.

## Try it

**[Open Sage: sage-uzug.onrender.com](https://sage-uzug.onrender.com)** (the first load can take about a minute if nobody has visited recently)

1. **Sign up** with any 10-digit phone number. Your code appears on the page, because nothing is sent to a real phone.
2. **Send the doctor's note** in the **Messages** tab: typed, a photo, or a PDF. Sage texts back what it read, asks which days to walk, and waits for your "yes". You can also add it in the **Plan** tab.
3. **Sage confirms by text** that the plan is added, and the website shows it on **Today**, **Plan**, and **Calendar**.
4. **Have a conversation** in the **Messages** tab. To avoid waiting for the next reminder, press "Skip to the next text".

**Use the [sample data](samples/README.md):** a fictional doctor's note and things to say, ready to paste into the Messages tab. Please don't use real health information.

**Or run it yourself** with Python 3.11 or later, then open **http://localhost:8000**. It needs no keys or accounts, and prepared answers cover all of the sample data.

```sh
python3 app.py
```

**What is real and what is not.** The website, coach, safety rules, log, calendar file, and recap card are the real code, on the real date and time. The texting is simulated: the whole conversation happens in the Messages tab, and no phone gets a text. Two earlier days in the log are made up, and you can skip ahead. Without an AI key, the AI answers were prepared by hand.

| To add | How |
|---|---|
| Live AI | Copy `.env.example` to `.env` and add an Anthropic key |
| Saved data between runs | `--keep`: no made-up days and no skipping |
| Your own public link | On [Render](https://render.com/docs/free), choose New > Blueprint, pick this repo, and paste the Anthropic key. Each visitor gets a separate copy (`hosted.py`), with 60 AI calls each and 300 a day in total. The free plan sleeps after 15 minutes with no visitors. The next visit then takes about a minute to load and starts fresh |
| Tests | `.venv/bin/python -m pytest` |

## Where everything is

**On the website**

| Tab | What you find there |
|---|---|
| Today | What is due now, this week's progress, and what to tell the doctor |
| Messages | The whole text conversation, a box to reply or send the note, and "Skip to the next text" |
| Plan | Each task beside the doctor's own sentence. Add, check, or change the plan here |
| Calendar | The weekly schedule, with a calendar file to download |
| Log | What the patient said each day, with a text file to download for the doctor |

**In this repo**

| Looking for | Open |
|---|---|
| Sample note and things to say | [samples/README.md](samples/README.md), and the note as a [PDF](samples/maya_instructions.pdf), [photo](samples/maya_instructions.png), or [text](samples/maya_instructions.txt) |
| Full spec: workflow, safety, data, choices | [SPEC.md](SPEC.md) |
| Safety and reminder rules | [rules.py](rules.py) |
| The coach: what happens to each text | [coach.py](coach.py) |
| Claude prompts and calls | [ai.py](ai.py) |
| Web server and pages | [app.py](app.py), [static/](static/) |
| Prepared answers used without a key | [mock.py](mock.py), [samples/saved_responses.json](samples/saved_responses.json) |
| Public hosting and AI limits | [hosted.py](hosted.py), [render.yaml](render.yaml) |
| Tests | [tests/](tests/) |

## Problem

Older patients leave a visit with instructions to follow every day. A reminder app asks once, cannot understand "later, I'm at breakfast", and cannot say why a pill matters to someone who feels fine. Symptoms that come back day after day may go unmentioned until the next appointment.

## Solution

The patient uploads the note and checks each task beside the doctor's own sentence. The coach then works by text. It reminds, reschedules, answers questions, and logs what the patient says in their own words. Each evening it sends a card of the week so far. When a symptom meets the doctor's own rule, such as "call if dizziness lasts more than 2 days", it says to call that day.

## Technical approach

Python and FastAPI, one JSON file for storage, and plain HTML, CSS, and JavaScript. The page checks the server every 2 seconds, so new texts show up on their own.

Claude (`claude-opus-5-6`) does four jobs: copy out a photo of the note, extract the plan, read each reply into fields, and write replies to questions, symptoms, and partly done tasks. Code does everything where a mistake could hurt someone:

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
- **Privacy.** The app uses plain HTTP on the local network and an unencrypted file, and it sends the note and texts to the Claude API. Real use needs encryption, accounts, and signed health-data agreements.
- **No real texts yet.** A patient has to have the website open to see a reminder. Free texting plans need every phone approved or registered first, so reviewers could not just sign up.
- **One patient per copy.** Reminders only go out while Sage is running.
- **English only,** and a task the AI misses cannot be added by hand yet.

## Next steps

With two more weeks: review the safety rules with a clinician, build a test set of realistic replies to measure misreadings, connect a texting service so reminders reach a real phone, send clinic alerts, and try it with a few older adults.

## Time spent

<!-- TODO: your honest total, including planning, the recording, and this README. -->
