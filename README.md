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

From what I know, a lot of a doctor's advice is about stopping some habits, like drinking soda or going to bed late, and starting healthier ones, like taking a walk after eating, avoiding salty foods, or taking a medicine after every meal. I think much of how well this works comes down to being consistent. However, adults with busy lives get distracted by other tasks, and elderly people may forget. A health coach that is very easy to reach can help them keep up with it.

## Solution

Sage is a coach that checks in with patients about their medicine, healthy habits, and symptoms to keep them on track. The patient sends in the doctor's note and confirms the plan. Sage then texts them at each time, follows up if there is no answer, and keeps a daily log they can bring to the next visit. If a symptom meets the doctor's own rule, such as "call if dizziness lasts more than 2 days", Sage tells them to call the clinic that day.

I designed it around text messages because people check their phones many times a day, so a text is easily seen. In this version the texting is simulated in the website's Messages tab.

## Technical approach

I first brainstormed which app I wanted to build, then refined the spec and its capabilities before building it with Claude. It uses Python and FastAPI, one JSON file for storage, and plain HTML, CSS, and JavaScript.

The AI (Claude, `claude-opus-5-6`) has two roles: it interprets the doctor's note, and it is the chatbot that talks with the patient. Code handles the parts where a mistake could hurt someone:

- Keyword rules check every message before the AI does, so "I have chest pain" gets a 911 reply even when the AI is down. The AI can make a message more urgent, but never less.
- Emergency, clinic, and medicine-change replies are fixed text.
- Every task is checked against the words in the note, and no reminders start until the patient confirms the plan.
- AI-written texts are checked before they are sent. One that names a medicine or suggests changing it is replaced.

## How you built with AI

I used Cursor with Claude Code. They helped the most with building the UI, and with thinking of cases and parts of the user experience I would have forgotten.

I also had to correct it. I told Claude that I had to demo the app and that reviewers had to be able to use it, and it built the demo as a separate site with fake phone frames. This is not part of the workflow at all, so I had Claude delete it and make the real website the thing reviewers use.

## Impact

I would know this is working from each patient's daily logs: are their habits on a positive trend since they started using the app? The main number is the share of planned tasks they finish each week. For example, a patient who goes from 4 of 7 days of medicine in the first week to 6 of 7 in the fourth is improving. I would also track missed emergencies, where the target is zero.

## Limitations and risks

- **It is not their personal doctor.** Sage only knows the note and the log, so it can miss a lot of details and context about the person.
- **AI answers vary.** The urgent replies are fixed, but the rest of the conversation is not, and no clinician has reviewed the rules. Medicine questions go to the clinic or pharmacist, and emergencies go to 911.
- **No human is watching.** Sage tells the patient to call, but it does not alert anyone.
- **Some advice gets no check-in.** Advice with no schedule, like "cut back on salt", is kept in the plan, but Sage does not text about it.
- **Logs are self-reported.** "Took it" may not be true.
- **Privacy.** Notes and texts go to the Claude API and are stored unencrypted. Real use needs encryption and signed health-data agreements.

## Next steps

With two more weeks, I would build out the iMessage service, since I could not find a free one in the time I had that reviewers could use without extra setup. I would also add more guardrails and review them with a clinician, add check-ins for habits like avoiding soda or salt, and customize the coach with the patient's personal details, stored securely.

I would also add connectors to the clinic's systems, so that logs and summaries can be sent to the doctor quickly with the patient's permission, and the clinic gets an alert when a patient reports something serious. Finally, I would build a test set of realistic replies to measure how often Sage misreads a message, and try it with a few older adults to see where they get stuck.

## Time spent

About 2 hours 15 minutes.
