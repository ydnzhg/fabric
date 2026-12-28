// The whole site: sign-up, then four pages drawn from GET /state, which is checked every 2 seconds.

const DAYS = [["SU","Sunday"],["MO","Monday"],["TU","Tuesday"],["WE","Wednesday"],["TH","Thursday"],["FR","Friday"],["SA","Saturday"]];
const TABS = ["Today","Messages","Plan","Calendar","Log"];
const $ = id => document.getElementById(id), main = $("main");

let S = null;                       // the latest /state, or null when signed out
let tab = "Today", picked = null;   // the open page, and the day chosen in the organizer
let reviewing = null, draft = null; // the plan on the review page, and the patient's edits to it
let adding = false;                 // showing the "add instructions" page over a confirmed plan
let step = "phone", phone = "", last = "";      // the sign-up step: phone or code
let shownCode = null, typed = "";   // the sign-in code, and a reply being typed
let filled = {}, said = {};         // how full each capsule was, and what each line said, so a change can animate
let seen = 0;                       // how many messages have been shown
let sending = null, delivered = false, waited = 0;      // the reply on its way to the server, and how long it took
let typing = false, timer = null, rolling = null;       // Sage is typing, the next text, and the clock while it runs forward

const calm = () => matchMedia("(prefers-reduced-motion:reduce)").matches;       // the patient asked for no motion

const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clock = t => { const [h,m] = t.split(":").map(Number); return `${h%12||12}:${String(m).padStart(2,"0")} ${h<12?"AM":"PM"}`; };
const dateOf = iso => new Date(iso + "T12:00");
const longDay = iso => dateOf(iso).toLocaleDateString("en-US", {weekday:"long", month:"long", day:"numeric"});
const dayNames = days => days.length === 7 ? "Every day" : DAYS.filter(([d]) => days.includes(d)).map(x => x[1]).join(", ");
const hours = n => `${n} hour${n === 1 ? "" : "s"}`;
const isPublic = "public" in document.body.dataset;      // hosted for anyone to try
const errorBox = `<p id="error" class="note error" role="alert" hidden></p>`;

// ---------- talking to the server ----------

async function api(path, body) {
  const isForm = body instanceof FormData;
  const r = await fetch(path, body === undefined ? {} : {
    method:"POST", body: isForm ? body : JSON.stringify(body), 
    headers: {...(isForm ? {} : {"Content-Type":"application/json"}), "X-Time-Zone":Intl.DateTimeFormat().resolvedOptions().timeZone || ""} });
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

// Move only what changed since the last drawing: doses fill up, and new words fade in.
function animate() {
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
  document.querySelectorAll("[data-was]").forEach(el => {
    const key = el.dataset.was, words = el.textContent;
    if (key in said && said[key] !== words) el.classList.add("fresh");
    said[key] = words;
  });
}

const alsoInNote = p => p.sleep_goal_hours || p.notes.length || p.symptom_rules.length ? `
  <section class="also"><h2>Also in your note</h2><ul>
    ${p.sleep_goal_hours ? `<li>Sleep goal: ${hours(p.sleep_goal_hours)}</li>` : ""}
    ${p.symptom_rules.map(r => `<li>${esc(r.source_quote)}</li>`).join("")}
    ${p.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></section>` : "";

const quote = t => t.unclear ? `<blockquote class="unclear">I could not find this in your document. Please check it.</blockquote>`
                             : `<blockquote><span>\u201C${esc(t.source_quote)}\u201D</span></blockquote>`;

// ---------- sign-up ----------

const signUpSteps = {
  phone: () => `
    <h1>Your doctor's instructions, one text at a time</h1>
    <p class="lede">Add the note from your visit. I'll text you when each thing is due, and keep a log for your next appointment.</p>
    ${isPublic ? `<p class="note">Anyone can try Sage here. Please use a made-up doctor's note, not your own health information. What you type is sent to an AI service.</p>` : ""}
    <form id="f">
      <label for="phone">Your phone number</label>
      <input id="phone" type="tel" autocomplete="tel" value="${esc(phone)}" aria-describedby="where" required>
      <p class="fine" id="where" style="margin-top:6px">Your texts appear here on the website. Nothing is sent to your phone, so any 10-digit number works.</p>
      <label class="check"><input id="consent" type="checkbox"> <span>Send me daily texts on the Messages page. I can reply STOP at any time.</span></label>
      ${errorBox}
      <button class="btn main" data-busy="One moment">Get my code</button>
    </form>
    <p class="fine">Sage is an AI, not a doctor. In an emergency, call 911.</p>`,

  code: () => `
    <h1>Check your messages</h1>
    <p class="lede">${shownCode ? "Your texts show up on this website, so here is the code." : "Your code is on the Messages page of the computer that runs Sage. It works for 10 minutes."}</p>
    ${shownCode ? `<div class="thread solo"><p class="bubble coach new">Your Sage code is ${esc(shownCode)}. It works for 10 minutes.</p></div>` : ""}
    <form id="f">
      <label for="code">Your code</label>
      <input id="code" class="code" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required>
      ${errorBox}
      <button class="btn main" data-busy="Checking">Sign in</button>
      <button type="button" class="btn plain" id="back">Change the number or get a new code</button>
    </form>`,
};

function signUp() {
  $("bar").hidden = true;
  const box = DAYS.map(([d], i) => ["medicine","activity"].map(kind =>
    `<div class="${i > 3 ? "ahead" : ""}">${kind === "medicine" || i % 3 !== 1 ? `<i class="dose ${kind} ${i > 3 ? "" : "done"}" style="--i:${i}"></i>` : ""}</div>`).join("")).join("");
  main.innerHTML = `<div class="welcome"><div class="box" aria-hidden="true">${box}</div><div><span class="brand"><img src="/static/logo.svg" alt="">Sage</span>${signUpSteps[step]()}</div></div>`;
  const go = next => { step = next; signUp(); $("code")?.focus(); };
  const enter = async code => { await api("/verify", {code}); step = "phone"; last = ""; tab = "Today"; await load(); };
  const register = async () => {
    phone = $("phone").value;
    shownCode = (await api("/signup", {phone, consent: $("consent").checked})).code;
    go("code");
  };
  $("f").onsubmit = e => { e.preventDefault(); act(e.target.querySelector(".main"), () => step === "phone" ? register() : enter($("code").value)); };
  if ($("back")) $("back").onclick = () => go("phone");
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
  return `<section data-was="sleep${picked.date}"><h2>Sleep</h2>
    <div class="hours" aria-hidden="true">${Array.from({length:slots}, (_, i) => `<i style="--i:${i};--h:${Math.min(Math.max((n || 0) - i, 0), 1)}"></i>`).join("")}</div>
    <p>${n === null ? `Not recorded. Your goal is ${hours(goal)}.` : `About ${hours(n)}${goal ? ` of your ${goal}-hour goal` : ""}`}</p></section>`;
}

const taskList = day => `<ol class="times">${day.tasks.map(t => `<li><time>${clock(t.planned)}</time>${dose(t, "list" + day.date + t.task_id)}
  <div><h3>${esc(t.title)}</h3><p class="quiet">${esc(t.detail)}</p>${day.when === "ahead" ? "" : `<p class="outcome" data-was="${esc(day.date + t.task_id)}">${esc(t.outcome)}</p>`}</div></li>`).join("")}</ol>`;

function today() {
  if (!S.plan.confirmed && S.draft) return `<h1>Is your plan right?</h1>
    <p class="lede">I read your doctor's note. Check each item, and then I'll start texting you.</p>
    <div class="actions"><button class="btn main" id="go">Check my plan</button></div>`;
  if (!S.plan.confirmed) return `<h1>Start with your doctor's note</h1>
    <p class="lede">Upload it or type what it says, here or in Messages. I'll turn it into a daily plan for you to check.</p>
    <div class="actions"><button class="btn main" id="go">Add my instructions</button></div>`;
  picked = S.week.find(d => picked && d.date === picked.date) || S.week.find(d => d.when === "today");
  const now = picked.when === "today";
  return `<h1 data-was="headline">${esc(headline())}</h1>
    <p class="lede">${esc(S.today.split(",").slice(0,2).join(","))}, ${esc(S.time)}. ${S.paused ? "Text START to turn them back on." : "Answer my texts and this page keeps up."}</p>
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

const DOTS = `<p class="bubble coach typing" aria-label="Sage is typing"><i></i><i></i><i></i></p>`;
const dayAndTime = at => `${at.toLocaleDateString("en-US", {weekday:"long"})}, ${at.toLocaleTimeString("en-US", {hour:"numeric", minute:"2-digit"})}`;

const bubble = (m, before, isNew = "") => `${before && before.at === m.at ? "" : `<p class="when">${new Date(m.at).toLocaleString("en-US", {weekday:"short", hour:"numeric", minute:"2-digit"})}</p>`}
  ${m.image ? `<img class="card ${isNew}" src="/cards/${esc(m.image)}" alt="Recap card: your week so far">` : ""}<p class="bubble ${m.sender} ${isNew}">${esc(m.text)}</p>`;

function messages() {
  const day = S.week.find(d => d.when === "today"), list = S.messages.slice(0, seen);
  return `<h1>Messages</h1>
    <p class="lede">This is where Sage texts you. Reply here, or send your doctor's note.</p>
    <div class="dayview">
      <section id="talk">
        <div class="thread" id="thread" role="log" tabindex="0" aria-label="Messages with Sage">${list.map((m, i) => bubble(m, list[i-1])).join("")}${
          sending ? `<p class="bubble patient">${esc(sending)}</p>` : ""}${sending || typing ? DOTS : ""}</div>
        ${S.replies.length ? `<div class="chips" aria-label="Suggested replies">${S.replies.map(r => `<button class="chip" data-say="${esc(r)}">${r.includes("\n") ? "Send the sample doctor's note" : esc(r)}</button>`).join("")}</div>` : ""}
        <form class="say" id="say"><label class="btn attach" title="Send a photo or PDF"><input id="photo" type="file" accept="image/*,.heic,.pdf,.txt" aria-label="Send a photo, PDF, or text file"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4v12M4 10h12"/></svg></label>
          <textarea id="text" rows="1" aria-label="Your reply" placeholder="${S.plan.confirmed || S.draft ? "Reply" : "Type or paste your doctor's note"}" autocomplete="off" maxlength="20000">${esc(typed)}</textarea><button class="btn main">Send</button></form>
        ${errorBox}
        ${S.live_ai ? "" : `<p class="fine">${isPublic ? "Live AI has reached its limit for now, so" : "Without an API key,"} Sage only understands the suggested replies. Its safety rules work on anything you type.</p>`}
      </section>
      <div class="side"><section><h2 id="clock">${dayAndTime(rolling || new Date(S.now))}</h2>
          ${S.sample ? `<p class="lede">${S.sample.skipped ? isPublic ? "You skipped ahead. Start over to come back to the real time." : "You skipped ahead. Restart Sage to come back to the real time." : "This is the real time. Texts arrive when they are due, or you can skip ahead."}</p>
          <div class="actions" style="margin-top:12px"><button class="btn" id="skip" data-busy="Skipping">Skip to the next text</button>${isPublic ? `<button class="btn plain" id="over">Start over</button>` : ""}</div>` : ""}</section>
        <section><h2>Today</h2>${day.tasks.length ? taskList(day) : `<p class="lede">${S.plan.confirmed ? "Nothing is planned." : "Add your plan to begin."}</p>`}</section></div>
    </div>`;
}

const toBottom = smooth => $("thread").scrollTo({top:$("thread").scrollHeight, behavior: smooth && !calm() ? "smooth" : "instant"});

function wireMessages(scrolledUpTo) {
  if (scrolledUpTo === null) toBottom(); else $("thread").scrollTop = scrolledUpTo;      // never pull a reader back down
  $("thread").querySelectorAll("img").forEach(i => i.onload = () => scrolledUpTo === null && toBottom());
  const box = $("text"), grow = () => { box.style.height = "auto"; box.style.height = Math.min(box.scrollHeight + 2, 160) + "px"; };
  grow();
  box.oninput = () => { typed = box.value; grow(); };
  box.onkeydown = e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("say").requestSubmit(); } };
  $("photo").onchange = e => e.target.files[0] && send($("say").querySelector("button"), "", e.target.files[0]);
  $("say").onsubmit = e => { e.preventDefault(); if (typed.trim()) send(e.target.querySelector("button"), typed); };
  main.querySelectorAll(".chip").forEach(b => b.onclick = () => send(b, b.dataset.say));
  if ($("skip")) $("skip").onclick = e => act(e.target, async () => { await api("/sample/skip", {}); last = ""; await load(); });
  if ($("over")) $("over").onclick = e => act(e.target, async () => { await api("/start-over", {}); location.reload(); });
  showNext();
}

// Show the patient's own text right away, then dots until the server has really answered.
const send = (button, text, file) => sending ? null : act(button, async () => {
  const began = Date.now();
  sending = file ? "Sent a photo or file" : text.trim(); typed = $("text").value = "";
  $("thread").querySelector(".typing")?.remove();
  $("thread").insertAdjacentHTML("beforeend", `<p class="bubble patient new">${esc(sending)}</p>${DOTS}`);
  toBottom(true); showNext();
  const form = new FormData();
  if (file) form.append("file", file, file.name || "photo");
  try { await (file ? api("/text/file", form) : api("/text", {text})); }
  catch (e) { typed = text; sending = null; render(); throw e; }
  delivered = true; waited = Date.now() - began;
  last = ""; await load();
});

// Bring in new texts one at a time. Sage "types" first, except for safety texts, which never wait.
function showNext() {
  const left = S && tab === "Messages" ? S.messages.slice(seen) : [], hurry = calm() || left.some(m => m.safety);
  const wait = !left.length || hurry || left[0].sender === "patient" ? 0 : Math.min(500 + 9 * left[0].text.length, 1500) - waited;
  if (tab === "Messages" && $("talk")) $("talk").classList.toggle("waiting", !!(sending || rolling || left.length));
  if (!left.length || sending || rolling && !hurry || timer && !hurry) return;
  clearTimeout(timer);
  const show = () => {
    timer = null; typing = false;
    if (tab !== "Messages" || !S) return;
    $("thread").querySelector(".typing")?.remove();
    if (seen < S.messages.length) {
      $("thread").insertAdjacentHTML("beforeend", bubble(S.messages[seen], S.messages[seen-1], "new"));
      seen++; waited = 0;
      $("thread").querySelectorAll("img").forEach(i => i.onload = () => toBottom(true));
      toBottom(true);
    }
    showNext();
  };
  if (wait <= 0) return show();
  if (!typing) { typing = true; $("thread").insertAdjacentHTML("beforeend", DOTS); toBottom(true); }
  timer = setTimeout(show, wait);
}

// After "Skip to the next text", the clock runs forward to the new time, and then the text arrives.
function rollClock(from, to) {
  const began = Date.now(), a = new Date(from), gap = new Date(to) - a;
  rolling = a;
  const tick = setInterval(() => {
    const t = Math.min((Date.now() - began) / 1100, 1);
    rolling = t < 1 ? new Date(+a + gap * (1 - (1 - t) ** 3)) : null;
    if ($("clock")) $("clock").textContent = dayAndTime(rolling || new Date(S ? S.now : to));
    if (!rolling) { clearInterval(tick); showNext(); }
  }, 40);
}

// On any other page, a new text drops in at the top, as it would on a phone.
function notify(m) {
  const box = $("notice");
  box.innerHTML = `<img src="/static/logo.svg" alt=""><span><b>Sage</b>${esc(m.text)}</span>`;
  box.hidden = false;
  box.onclick = () => openTab("Messages");
  clearTimeout(notify.timer);
  notify.timer = setTimeout(() => box.hidden = true, 7000);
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
    <p class="lede">You'll check every item before I text you.${isPublic ? " Please use a made-up note." : ""}</p>
    <form class="add" id="f">
      <div class="drop"><b id="name">Choose a photo, PDF, or text file</b><span class="quiet" id="hint">or drop it here</span>
        <input id="file" type="file" aria-label="Photo, PDF, or text file" accept="image/*,.heic,.pdf,.txt"></div>
      <div><label for="text">Or type what it says</label>
        <textarea id="text" placeholder="Walk 30 minutes, 5 days a week."></textarea></div>
      ${errorBox}
      <div class="actions" style="margin-top:0"><button class="btn main" data-busy="Reading your note">Make my plan</button>
      ${S.sample ? `<button type="button" class="btn" id="sample" data-busy="Reading the sample note">Use the sample note</button>` : ""}
      ${S.plan.confirmed ? `<button type="button" class="btn plain" id="cancel">Cancel</button>` : ""}</div>
    </form>`;
  $("file").onchange = e => { const f = e.target.files[0]; $("name").textContent = f ? f.name : "Choose a photo, PDF, or text file"; $("hint").textContent = f ? "Ready to read" : "or drop it here"; };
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
    <div class="pairs ${keepScroll || editing ? "" : "reading"}"><div class="heads"><span>What your doctor wrote</span><span>What I'll text you about</span></div>
    ${draft.map((t,i) => `<section class="pair" data-i="${i}" style="--i:${i}">${quote(t)}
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

function openTab(name) {
  const draw = () => {
    tab = name; draft = reviewing = picked = null; adding = false; $("notice").hidden = true;
    if (tab === "Messages" && !sending) seen = S.messages.length;       // these arrived earlier, so do not replay them
    render(); scrollTo(0,0);
  };
  if (document.startViewTransition && !calm() && S) document.startViewTransition(draw); else draw();
}

function render() {
  if (!S) return signUp();
  $("bar").hidden = false;
  if (!$("nav").children.length) {
    $("nav").innerHTML = TABS.map(t => `<button><span>${t}</span></button>`).join("");
    [...$("nav").children].forEach((b,i) => b.onclick = () => openTab(TABS[i]));
  }
  [...$("nav").children].forEach((b,i) => TABS[i] === tab ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current"));
  const unread = tab === "Messages" ? 0 : S.messages.slice(seen).filter(m => m.sender === "coach").length;
  const badge = $("nav").children[1];
  badge.classList.toggle("unread", unread > 0);
  badge.setAttribute("aria-label", unread ? `Messages, ${unread} new` : "Messages");
  if (tab === "Plan") {
    if (!S.plan.confirmed && !adding && S.draft) reviewing = reviewing || S.draft;
    if (reviewing) { draft = draft || structuredClone(reviewing.tasks); return review(); }
    if (adding || !S.plan.confirmed) return addPlan();
  }
  const focused = document.activeElement?.id, thread = $("thread");
  const scrolledUpTo = thread && thread.scrollHeight - thread.scrollTop - thread.clientHeight > 80 ? thread.scrollTop : null;
  main.innerHTML = {Today:today, Messages:messages, Plan:plan, Calendar:calendar, Log:log}[tab]();
  if (focused && $(focused)) $(focused).focus({preventScroll:true});
  animate();
  if (tab === "Messages") wireMessages(scrolledUpTo);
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
    const before = S, news = before ? next.messages.slice(before.messages.length).filter(m => m.sender === "coach") : [];
    if (!before) seen = next.messages.length;
    if (delivered) {                // the reply we sent is now part of the thread
      const i = next.messages.findLastIndex(m => m.sender === "patient" && sending.startsWith(m.text));
      if (i >= 0) { seen = Math.max(seen, i + 1); sending = null; delivered = false; }
    }
    if (news.length && tab !== "Messages") notify(news.at(-1));
    if (before && tab === "Messages" && !rolling && !calm() && new Date(next.now) - new Date(before.now) > 120000) rollClock(before.now, next.now);
    if (busy) { S = {...next, draft:S.draft}; return; }
    S = next; render();
  } catch (e) {
    if (e.status === 401 && (S || !main.innerHTML)) { S = null; draft = reviewing = null; $("notice").hidden = true; last = ""; step = "phone"; signUp(); }
  }
}
load(); setInterval(load, 2000);
