# Sample data for trying Sage

Everything here is made up. Paste or type it in the **Messages** tab. Every line works even without an API key. With live AI you can also use your own words and your own made-up note.

## 1. The doctor's note

Paste this as one message:

```text
Maple Street Clinic (fictional)
Patient: Maya Chen, 74
Dr. Lee

High blood pressure.
Lisinopril 10 mg. Take one tablet by mouth every morning.
Walk 30 minutes, 5 days a week.
Aim for 7 hours of sleep each night.
Cut back on salt.
Call the clinic if dizziness lasts more than 2 days.
Follow up in 4 weeks.
```

Or send the same note as a file: [PDF](maya_instructions.pdf), [photo](maya_instructions.png), or [text](maya_instructions.txt).

## 2. Set up the plan

Sage asks which days to walk, then asks you to confirm.

- `Mon, Tue, Wed, Fri, Sun`
- `yes`

Sage says the plan is added, and it appears on **Today**, **Plan**, and **Calendar**. To avoid waiting for 8:00 AM, press **Skip to the next text** on the Messages tab.

## 3. Things to say during the day

After the morning medicine text:

- `having breakfast with my sister, 9:30`
- `why do I need this if I feel fine?`
- `ok took it`
- `maybe 5 hours`

After the afternoon walk text:

- `only did 10 min, knees were sore`
- `actually I walked 20 minutes`

At any time:

- `why does salt matter?`
- `why do I have to walk?`
- `when do I see the doctor again?`
- `thanks`

## 4. Safety checks

These replies are fixed and never written by AI.

- `a little dizzy when I stood up. should I skip my pill tomorrow?` Two earlier days in the log already mention dizziness, so this is day 3 and meets the doctor's rule: Sage says to call the clinic.
- `Should I skip my pill?` Sage sends you to the clinic or pharmacist.
- `I fell in the bathroom` Sage says to call the clinic today.
- `I took 2 pills this morning` Sage gives Poison Control and pauses reminders.
- `I have chest pain` Sage says to call 911 and pauses reminders.
- `START` turns reminders back on.
