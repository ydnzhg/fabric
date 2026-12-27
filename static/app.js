// The whole site: sign-up, then four pages drawn from GET /state, which is checked every 2 seconds.

const DAYS = [["SU","Sunday"],["MO","Monday"],["TU","Tuesday"],["WE","Wednesday"],["TH","Thursday"],["FR","Friday"],["SA","Saturday"]];
const TABS = ["Today","Messages","Plan","Calendar","Log"];
const $ = id => document.getElementById(id), main = $("main");

let S = null;                       // the latest /state, or null when signed out
let tab = "Today", picked = null;   // the open page, and the day chosen in the organizer
let reviewing = null, draft = null; // the plan on the review page, and the patient's edits to it
let adding = false;                 // showing the "add instructions" page over a confirmed plan
let step = "phone", phone = "", last = "";
let shownCode = null, typed = "";   // the code, when there is no phone to text it to, and a reply being typed
let filled = {};                    // how full each capsule was, so a change can animate

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clock = t => { const [h,m] = t.split(":").map(Number); return `${h%12||12}:${String(m).padStart(2,"0")} ${h<12?"AM":"PM"}`; };
const dateOf = iso => new Date(iso + "T12:00");
const longDay = iso => dateOf(iso).toLocaleDateString("en-US", {weekday:"long", month:"long", day:"numeric"});
const dayNames = days => days.length === 7 ? "Every day" : DAYS.filter(([d]) => days.includes(d)).map(x => x[1]).join(", ");
const hours = n => `${n} hour${n === 1 ? "" : "s"}`;
const errorBox = `<p id="error" class="note error" role="alert" hidden></p>`;

// ---------- talking to the server ----------

async function api(path, body) {
  const isForm = body instanceof FormData;
  const r = await fetch(path, body === undefined ? {} : {
    method:"POST", body: isForm ? body : JSON.stringify(body), headers: isForm ? {} : {"Content-Type":"application/json"} });
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail;
    throw Object.assign(new Error(typeof detail === "string" ? detail : "That did not work. Please try again."), {status:r.status});
  }
  return r.json();
}

// Run a button's action: show that it is busy, and show any error next to it.
async function act(button, fn) {
  const label = button.textContent, box = $("error");
  if (box) box.hidden = true;
  button.disabled = true;
  if (button.dataset.busy) button.textContent = button.dataset.busy;
  try { await fn(); }
  catch (e) {
    const now = $("error");
    if (now) { now.textContent = e instanceof TypeError ? "Sage is not answering. Check that it is still running." : e.message; now.hidden = false; }
  }
  finally { button.disabled = false; button.textContent = label; }
}

// ---------- shared pieces ----------

// A capsule for medicine, a circle for an activity, filled by how much is done.
const dose = (t, key = "") => `<i class="dose ${t.kind} ${t.status || ""}" ${key && `data-key="${esc(key)}"`} style="--f:${t.filled || 0}" aria-hidden="true"></i>`;

function animateDoses() {
  const next = {};
  document.querySelectorAll(".dose[data-key]").forEach(el => {
    const key = el.dataset.key, to = Number(el.style.getPropertyValue("--f"));
    next[key] = to;
    if (key in filled && filled[key] !== to) {
      el.style.setProperty("--f", filled[key]);
      el.getBoundingClientRect();
      requestAnimationFrame(() => el.style.setProperty("--f", to));
    }
  });
  filled = {...filled, ...next};
}

const alsoInNote = p => p.sleep_goal_hours || p.notes.length || p.symptom_rules.length ? `
  <section class="also"><h2>Also in your note</h2><ul>
    ${p.sleep_goal_hours ? `<li>Sleep goal: ${hours(p.sleep_goal_hours)}</li>` : ""}
    ${p.symptom_rules.map(r => `<li>${esc(r.source_quote)}</li>`).join("")}
    ${p.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></section>` : "";

const quote = t => t.unclear ? `<blockquote class="unclear">I could not find this in your document. Please check it.</blockquote>`
                             : `<blockquote>\u201C${esc(t.source_quote)}\u201D</blockquote>`;

// ---------- sign-up ----------

function signUp() {
  $("bar").hidden = true;
  const box = DAYS.map(([d], i) => ["medicine","activity"].map(kind =>
    `<div class="${i > 3 ? "ahead" : ""}">${kind === "medicine" || i % 3 !== 1 ? `<i class="dose ${kind} ${i > 3 ? "" : "done"}" style="--i:${i}"></i>` : ""}</div>`).join("")).join("");
  main.innerHTML = `<div class="welcome"><div class="box" aria-hidden="true">${box}</div><div><span class="brand"><img src="/static/logo.svg" alt="">Sage</span>${step === "phone" ? `
    <h1>Your doctor's instructions, one text at a time</h1>
    <p class="lede">Add the note from your visit. I'll text you when each thing is due, and keep a log for your next appointment.</p>
    <form id="f">
      <label for="phone">Your phone number</label>
      <input id="phone" type="tel" autocomplete="tel" value="${esc(phone)}" required>
      <label class="check"><input id="consent" type="checkbox"> <span>Send me daily texts from Sage. I can text STOP at any time.</span></label>
      ${errorBox}
      <button class="btn main" data-busy="Sending your code">Text me a code</button>
    </form>
    <p class="fine">Sage is an AI, not a doctor. In an emergency, call 911.</p>` : `
    <h1>Check your messages</h1>
    <p class="lede">${shownCode ? "Your texts show up on this website, so here is the code." : `I sent a 6-digit code to ${esc(phone)}. It works for 10 minutes.`}</p>
    ${shownCode ? `<div class="thread solo"><p class="bubble coach">Your Sage code is ${esc(shownCode)}. It works for 10 minutes.</p></div>` : ""}
    <form id="f">
      <label for="code">Your code</label>
      <input id="code" class="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
      ${errorBox}
      <button class="btn main" data-busy="Checking">Sign in</button>
      <button type="button" class="btn plain" id="back">Change the number or get a new code</button>
    </form>`}</div></div>`;
  $("f").onsubmit = e => {
    e.preventDefault();
    act(e.target.querySelector(".main"), async () => {
      if (step === "phone") {
        phone = $("phone").value;
        shownCode = (await api("/signup", {phone, consent:$("consent").checked})).code;
        step = "code"; signUp(); $("code").focus();
      } else {
        await api("/verify", {code:$("code").value});
        step = "phone"; last = ""; tab = "Today"; await load();
      }
    });
  };
  if ($("back")) $("back").onclick = () => { step = "phone"; signUp(); };
}

// ---------- today ----------

function headline() {
  const open = S.tasks.filter(t => ["planned","reminded","delayed"].includes(t.status));
  const asked = open.find(t => t.status === "reminded"), next = open.filter(t => t.next_text).sort((a,b) => a.next_text.localeCompare(b.next_text))[0];
  if (S.paused) return "Your texts are paused";
  if (S.call_clinic) return `Please call ${S.plan.clinic_name} today`;     // safety before everything else
  if (!S.tasks.length) return "Nothing is planned for today";
  if (asked) return `Have you ${asked.kind === "medicine" ? "taken" : "done"} your ${asked.title.toLowerCase()}?`;
  if (next) return `Your ${next.title.toLowerCase()} is next, at ${clock(next.next_text)}`;
  return S.tasks.every(t => t.status === "done") ? "Everything is done for today" : "That's all for today";
}

function organizer() {
  return `<div class="organizer" role="group" aria-label="This week. Choose a day to see it.">${S.week.map((d, i) => {
    const said = d.tasks.map(t => `${t.title}: ${t.outcome}`).join(". ") || "Nothing recorded";
    return `<button id="day${i}" class="${d.when}" aria-pressed="${d.date === picked.date}" aria-label="${esc(longDay(d.date))}. ${esc(said)}">
      <span class="doses">${d.tasks.map(t => dose(t, d.date + t.task_id)).join("")}</span>
      <span class="day"><span class="long">${DAYS[i][1].slice(0,3)}</span><span class="short">${DAYS[i][1][0]}</span><small>${dateOf(d.date).getDate()}</small></span></button>`; }).join("")}</div>`;
}

function sleep(n) {
  const goal = S.plan.sleep_goal_hours, slots = Math.max(Math.ceil(goal || 0), Math.ceil(n || 0));
  if (n === null && !goal) return "";
  return `<section><h2>Sleep</h2>
    <div class="hours" aria-hidden="true">${Array.from({length:slots}, (_, i) => `<i style="--h:${Math.min(Math.max((n || 0) - i, 0), 1)}"></i>`).join("")}</div>
    <p>${n === null ? `Not recorded. Your goal is ${hours(goal)}.` : `About ${hours(n)}${goal ? ` of your ${goal}-hour goal` : ""}`}</p></section>`;
}

const taskList = day => `<ol class="times">${day.tasks.map(t => `<li><time>${clock(t.planned)}</time>${dose(t, "list" + day.date + t.task_id)}
  <div><h3>${esc(t.title)}</h3><p class="quiet">${esc(t.detail)}</p>${day.when === "ahead" ? "" : `<p class="outcome">${esc(t.outcome)}</p>`}</div></li>`).join("")}</ol>`;

function today() {
  if (!S.plan.confirmed) return `<h1>Start with your doctor's note</h1>
    <p class="lede">Upload the paper from your visit or type what it says. I'll turn it into a daily plan for you to check.</p>
    <div class="actions"><button class="btn main" id="go">Add my instructions</button></div>`;
  picked = S.week.find(d => picked && d.date === picked.date) || S.week.find(d => d.when === "today");
  const now = picked.when === "today";
  return `<h1>${esc(headline())}</h1>
    <p class="lede">${esc(S.today.split(",").slice(0,2).join(","))}, ${esc(S.time)}. ${S.paused ? "Text START to turn them back on." : "Answer my texts and this page keeps up."}</p>
    ${S.texts_problem ? `<p class="note error" role="alert">${esc(S.texts_problem)}</p>` : ""}
    ${organizer()}
    <div class="dayview">
      <section><h2>${now ? "Today" : esc(longDay(picked.date))}</h2>
        ${picked.tasks.length ? taskList(picked)
        : `<p class="lede">${picked.when === "past" ? "There is no record for this day." : "No texts are planned. Your next ones come on your next planned day."}</p>`}</section>
      <div class="side">${picked.when === "ahead" ? "" : sleep(picked.sleep_hours)}
        ${now && S.for_doctor.length ? `<section><h2>To tell ${esc(S.plan.doctor_name)}</h2><ul class="tell">${S.for_doctor.map(x => `<li>${esc(x)}</li>`).join("")}</ul></section>` : ""}</div>
    </div>`;
}

// ---------- messages ----------

function messages() {
  const day = S.week.find(d => d.when === "today"); let at = "";
  return `<h1>Messages</h1>
    <p class="lede">${S.to_phone ? `Sage also texts ${esc(S.phone)}. Reply there or here.` : "This is where Sage texts you. Reply here."}</p>
    <div class="dayview">
      <section>
        <div class="thread" id="thread" role="log" tabindex="0" aria-label="Messages with Sage">${S.messages.map(x => {
          const when = x.at === at ? "" : `<p class="when">${new Date(x.at).toLocaleString("en-US", {weekday:"short", hour:"numeric", minute:"2-digit"})}</p>`; at = x.at;
          return `${when}${x.image ? `<img class="card" src="/cards/${esc(x.image)}" alt="Recap card: your week so far">` : ""}<p class="bubble ${x.sender}">${esc(x.text)}</p>`; }).join("")}</div>
        ${S.replies.length ? `<div class="chips" aria-label="Suggested replies">${S.replies.map(r => `<button class="chip" data-say="${esc(r)}">${esc(r)}</button>`).join("")}</div>` : ""}
        <form class="say" id="say"><input id="text" type="text" aria-label="Your reply" placeholder="Reply" autocomplete="off" value="${esc(typed)}"><button class="btn main">Send</button></form>
        ${errorBox}${S.texts_problem ? `<p class="note error">${esc(S.texts_problem)}</p>` : ""}
        ${S.live_ai ? "" : `<p class="fine">Without an API key, Sage only understands the suggested replies. Its safety rules work on anything you type.</p>`}
      </section>
      <div class="side"><section><h2>${esc(S.today.split(",")[0])}, ${esc(S.time)}</h2>
          ${S.sample ? `<p class="lede">${S.sample.skipped ? "You skipped ahead. Restart Sage to come back to the real time." : "This is the real time. Texts arrive when they are due, or you can skip ahead."}</p>
          <div class="actions" style="margin-top:12px"><button class="btn" id="skip" data-busy="Skipping">Skip to the next text</button></div>` : ""}</section>
        <section><h2>Today</h2>${day.tasks.length ? taskList(day) : `<p class="lede">${S.plan.confirmed ? "Nothing is planned." : "Add your plan to begin."}</p>`}</section></div>
    </div>`;
}

function wireMessages() {
  const thread = $("thread"), bottom = () => thread.scrollTop = thread.scrollHeight;
  bottom(); thread.querySelectorAll("img").forEach(i => i.onload = bottom);
  const send = (button, text) => act(button, async () => { await api("/text", {text}); typed = ""; last = ""; await load(); });
  $("text").oninput = e => typed = e.target.value;
  $("say").onsubmit = e => { e.preventDefault(); if (typed.trim()) send(e.target.querySelector("button"), typed); };
  main.querySelectorAll(".chip").forEach(b => b.onclick = () => send(b, b.dataset.say));
  if ($("skip")) $("skip").onclick = e => act(e.target, async () => { await api("/sample/skip", {}); last = ""; await load(); });
}

// ---------- plan ----------

function plan() {
  return `<h1>Your plan</h1><p class="lede">From ${esc(S.plan.doctor_name)}, ${esc(S.plan.clinic_name)}</p>
    <div class="pairs"><div class="heads"><span>What your doctor wrote</span><span>What I text you about</span></div>
      ${S.plan.tasks.map(t => `<section class="pair">${quote(t)}<div class="what">${dose({...t, status:"set"})}<div><h3>${esc(t.title)} at ${clock(t.time)}</h3>
        <p>${esc(t.detail)}</p><p class="quiet">${dayNames(t.days)}</p></div></div></section>`).join("")}</div>
    ${alsoInNote(S.plan)}
    <div class="actions"><button class="btn main" id="edit">Change times or days</button><button class="btn" id="add">Add new instructions</button></div>
    <p class="lede">Signed in as ${esc(S.phone)}</p>`;
}

function addPlan() {
  main.innerHTML = `<h1>Add your doctor's instructions</h1>
    <p class="lede">You'll check every item before I text you.</p>
    <form class="add" id="f">
      <div class="drop"><b id="name">Choose a PDF or text file</b><span class="quiet" id="hint">or drop it here</span>
        <input id="file" type="file" aria-label="PDF or text file" accept=".pdf,.txt,application/pdf,text/plain"></div>
      <div><label for="text">Or type what it says</label>
        <textarea id="text" placeholder="Walk 30 minutes, 5 days a week."></textarea></div>
      ${errorBox}
      <div class="actions" style="margin-top:0"><button class="btn main" data-busy="Reading your note">Make my plan</button>
      ${S.sample ? `<button type="button" class="btn" id="sample" data-busy="Reading the sample note">Use the sample note</button>` : ""}
      ${S.plan.confirmed ? `<button type="button" class="btn plain" id="cancel">Cancel</button>` : ""}</div>
    </form>`;
  $("file").onchange = e => { const f = e.target.files[0]; $("name").textContent = f ? f.name : "Choose a PDF or text file"; $("hint").textContent = f ? "Ready to read" : "or drop it here"; };
  const read = async (file, text) => {
    const form = new FormData();
    if (file) form.append("file", file, file.name || "sample.pdf"); else form.append("text", text);
    reviewing = S.draft = await api("/plan", form);
    draft = structuredClone(reviewing.tasks); adding = false; review();
  };
  $("f").onsubmit = e => { e.preventDefault(); act(e.target.querySelector(".main"), () => read($("file").files[0], $("text").value)); };
  if ($("sample")) $("sample").onclick = e => act(e.target, async () => read(await (await fetch("/sample/note")).blob()));
  if ($("cancel")) $("cancel").onclick = () => { adding = false; render(); };
}

function review(keepScroll) {
  const p = reviewing, editing = p.confirmed;
  main.innerHTML = `<h1>${editing ? "Change your plan" : "Is this right?"}</h1>
    <p class="lede">${editing ? "Your next texts will follow these times." : "Check each item against your doctor's words. I won't text you until you say yes."}</p>
    ${p.questions.length && !editing ? `<p class="note">${p.questions.map(esc).join("<br>")}${S.sample ? `<br>Include ${DAYS.find(([d]) => d === S.sample.walk_day)[1]} to see a walk soon.` : ""}</p>` : ""}
    <div class="pairs"><div class="heads"><span>What your doctor wrote</span><span>What I'll text you about</span></div>
    ${draft.map((t,i) => `<section class="pair" data-i="${i}">${quote(t)}
      <div><div class="what">${dose({...t, status:"set"})}<div><h3>${esc(t.title)}</h3><p>${esc(t.detail)}</p></div></div>
        <div class="fields"><div><label for="time${i}">Text me at</label><input id="time${i}" type="time" value="${esc(t.time)}"></div>
          <div><span class="label" id="days${i}">On these days${t.days_per_week && t.days_per_week < 7 ? ` (pick ${t.days_per_week}, <span class="n">${t.days.length}</span> chosen)` : ""}</span>
            <div class="days" role="group" aria-labelledby="days${i}">${DAYS.map(([d,name]) => `<button type="button" data-d="${d}" aria-label="${name}" aria-pressed="${t.days.includes(d)}">${name[0]}</button>`).join("")}</div></div></div>
        ${draft.length > 1 ? `<button type="button" class="btn plain" data-remove>Leave this out</button>` : ""}</div></section>`).join("")}</div>
    ${alsoInNote(p)}${errorBox}
    <div class="actions"><button class="btn main" id="ok" data-busy="Saving">${editing ? "Save changes" : "Yes, this is my plan"}</button>
      <button class="btn plain" id="cancel">${editing ? "Cancel" : "Start over"}</button></div>`;
  main.querySelectorAll(".pair").forEach(el => {
    const t = draft[el.dataset.i];
    el.querySelector("input[type=time]").onchange = e => t.time = e.target.value;
    el.querySelectorAll(".days button").forEach(b => b.onclick = () => {
      t.days = t.days.includes(b.dataset.d) ? t.days.filter(d => d !== b.dataset.d) : [...t.days, b.dataset.d];
      b.setAttribute("aria-pressed", t.days.includes(b.dataset.d));
      const n = el.querySelector(".n"); if (n) n.textContent = t.days.length;
      $("error").hidden = true;
    });
    const remove = el.querySelector("[data-remove]");
    if (remove) remove.onclick = () => { draft.splice(el.dataset.i, 1); review(true); };
  });
  $("ok").onclick = e => act(e.target, async () => {
    await api("/plan/confirm", {tasks:draft, new:!editing});
    draft = reviewing = picked = null; last = "";
    if (!editing) tab = "Messages";
    await load(); scrollTo(0,0);
  });
  $("cancel").onclick = () => { draft = reviewing = null; S.draft = null; adding = !editing; render(); scrollTo(0,0); };
  if (!keepScroll) scrollTo(0,0);
}

// ---------- calendar and log ----------

function calendar() {
  if (!S.plan.confirmed) return `<h1>Your week</h1><p class="lede">Your week appears here once you confirm your plan.</p>`;
  return `<h1>Your week</h1><p class="lede">The same every week until you change your plan.</p>
    <div class="sched">${[...S.plan.tasks].sort((a,b) => a.time.localeCompare(b.time)).map(t => `<div>
      <div><h3>${esc(t.title)}</h3><p class="quiet">${clock(t.time)}</p></div>
      <div class="cells">${DAYS.map(([d,name]) => { const on = t.days.includes(d);
        return `<div class="cell ${on ? "on" : ""}" role="img" aria-label="${name}: ${on ? "yes" : "no"}"><span>${name.slice(0,3)}</span><span class="slot">${on ? dose({...t, status:"set"}) : ""}</span></div>`; }).join("")}</div></div>`).join("")}</div>
    <div class="actions"><a class="btn main" target="_blank" href="/calendar.ics?key=${S.file_key}">Add to my calendar</a></div>
    <p class="lede">If you change your plan, add it again. Your calendar does not update by itself.</p>`;
}

function log() {
  if (!S.log) return `<h1>Your log</h1><p class="lede">Your log starts with your first day. It keeps what you tell me, in your own words.</p>`;
  return `<h1>Your log</h1><p class="lede">What you told me each day, ready for your next visit.</p>
    <div class="actions"><a class="btn main" target="_blank" href="/log.txt?key=${S.file_key}">Download for my doctor</a></div>
    <div class="sheet">${S.log.split("\n\n").reverse().map(day => { const [date, ...lines] = day.split("\n");
      return `<section><h2>${esc(date.split(",")[0])}, <span style="white-space:nowrap">${esc(date.split(",")[1].trim())}</span></h2><div>${lines.map(l => { const at = l.indexOf(": ");
        return `<p class="${l.startsWith("Coach:") ? "coach" : ""}"><b>${esc(l.slice(0, at))}</b> ${esc(l.slice(at + 2))}</p>`; }).join("")}</div></section>`; }).join("")}</div>`;
}

// ---------- drawing the current page ----------

function openTab(name) { tab = name; draft = reviewing = picked = null; adding = false; render(); scrollTo(0,0); }

function render() {
  if (!S) return signUp();
  $("bar").hidden = false;
  if (!$("nav").children.length) {
    $("nav").innerHTML = TABS.map(t => `<button><span>${t}</span></button>`).join("");
    [...$("nav").children].forEach((b,i) => b.onclick = () => openTab(TABS[i]));
  }
  [...$("nav").children].forEach((b,i) => TABS[i] === tab ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  if (tab === "Plan") {
    if (!S.plan.confirmed && !adding && S.draft) reviewing = reviewing || S.draft;
    if (reviewing) { draft = draft || structuredClone(reviewing.tasks); return review(); }
    if (adding || !S.plan.confirmed) return addPlan();
  }
  const focused = document.activeElement?.id;
  main.innerHTML = {Today:today, Messages:messages, Plan:plan, Calendar:calendar, Log:log}[tab]();
  if (focused && $(focused)) $(focused).focus({preventScroll:true});
  animateDoses();
  if (tab === "Messages") wireMessages();
  const on = (id, fn) => { if ($(id)) $(id).onclick = fn; };
  on("go", () => openTab("Plan"));
  on("edit", () => { reviewing = S.plan; draft = null; render(); });
  on("add", () => { adding = true; render(); scrollTo(0,0); });
  if (tab === "Today" && S.plan.confirmed) S.week.forEach((d,i) => on("day" + i, () => { picked = d; render(); }));
}

async function load() {
  try {
    const next = await api("/state"), key = JSON.stringify(next);
    if (key === last) return;
    const busy = S && tab === "Plan" && (reviewing || adding || !S.plan.confirmed);     // never redraw over an edit
    last = key;
    if (busy) { S = {...next, draft:S.draft}; return; }
    S = next; render();
  } catch (e) {
    if (e.status === 401 && (S || !main.innerHTML)) { S = null; draft = reviewing = null; last = ""; step = "phone"; signUp(); }
  }
}
load(); setInterval(load, 2000);
