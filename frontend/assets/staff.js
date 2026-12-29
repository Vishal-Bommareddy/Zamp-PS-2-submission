// Screens for the approver. Admin sees the same cases without the decision box.
import { $, $$, api, app, count, every, field, go, html, icon, lowerFirst, pause, person as named, press, problem, RESULT, setTitle, stillHere, when } from "./lib.js";
import { wayBack } from "./guest.js";
import { me } from "./main.js";
import { item, shell } from "./sidebar.js";

const person = uid => uid && uid === me.uid ? "you" : named(uid);
const Person = uid => person(uid) === "you" ? "You" : person(uid);
const VIEWS = [["waiting", "Waiting on vendors", "schedule"], ["approved", "Approved", "check_circle"], ["finished", "Rejected or closed", "cancel"]];
let board = null;

function sort(data) {
  const all = Object.values(data).flat().sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  return { needs: data.needs_attention, approved: data.approved, finished: data.finished, all,
    waiting: data.in_progress.filter(c => c.status === "waiting"), busy: data.in_progress.filter(c => c.status !== "waiting") };
}

// The frame around every staff page: who needs you, and where else you can go.
export async function frame(current, content, side = "") {
  const here = stillHere(), admin = me.role === "admin";
  shell("", content, { side, label: "Vendors" });
  let drawn = "";
  const draw = () => {
    const needs = board?.needs, all = needs && [...board.busy, ...needs];
    // Four fit without pushing the rest of the menu out of sight. The one you have open is always among them.
    const open = all?.find(c => c.id === current), queue = all?.length > 4 ? [...new Set([...(open ? [open] : []), ...all])].slice(0, 3) : all;
    queue?.sort((a, b) => all.indexOf(a) - all.indexOf(b));
    const next = String(html`
      <a class="item needs" href="/" data-link title="${needs ? `${count(needs.length, "vendor")} waiting for ${admin ? "a" : "your"} decision` : ""}" ${current === "home" ? html`aria-current="page"` : ""}>
        <span class="slot">${needs ? html`<b class="tally">${needs.length}</b>` : ""}</span><span class="text">${needs ? `${needs.length === 1 ? "vendor needs" : "vendors need"} ${admin ? "a decision" : "you"}` : ""}</span></a>
      <div class="queue"><div>${queue?.map(c => html`<a href="/case/${c.id}${["checking", "retrying"].includes(c.status) ? "/live" : ""}" data-link ${current === c.id ? html`aria-current="page"` : ""}>
          <strong>${c.name}</strong><small>${c.short}</small>${c.pressure && c.short !== "Text telling us to approve" ? html`<small class="fresh">Tried to influence the decision</small>` : ""}${c.other_account ? html`<small class="fresh">Wants a different bank account</small>` : ""}${c.new_message ? html`<small class="fresh">New message</small>` : ""}</a>`)}${all?.length > queue?.length ? html`<a href="/" data-link><small>${all.length - queue.length} more</small></a>` : ""}</div></div>
      <div class="views">${item("/dashboard", "list_alt", "Dashboard", { current: current === "dashboard" })}
        ${VIEWS.map(([key, label, name]) => item(`/vendors/${key}`, name, label, { count: board ? board[key].length : "", current: current === key }))}
        ${item("/compare", "compare_arrows", "Arka's impact", { current: current === "compare" })}</div>
      <div class="views">${admin ? item("/setup", "tune", "What we ask for", { current: current === "setup" }) : ""}
        ${item("/people", admin ? "group" : "person_add", admin ? "Accounts" : "Add a vendor", { current: current === "people" })}
        ${me.demo ? item("/account", "key", "Sign-in details", { current: current === "account" }) : ""}</div>`);
    if (next === drawn) return;  // nothing new: leave hover, focus and motion alone
    const focus = $(".links", app).contains(document.activeElement) && document.activeElement.getAttribute("href");
    $(".links", app).innerHTML = drawn = next;
    if (focus) $(`.links a[href="${focus}"]`, app)?.focus();
  };
  draw();
  const refresh = async () => { const data = sort(await api("cases")); if (here()) { board = data; draw(); } };
  await refresh();
  every(5000, () => refresh().catch(() => {}));
  return here;
}

const bones = html`<div class="bone" style="width:300px;height:18px"></div><div class="bone" style="width:86%;height:38px;margin-top:20px"></div>
  <div class="bone" style="width:62%;height:38px"></div><div class="compare"><div class="bone" style="height:74px;border-radius:16px"></div>
  <div class="bone" style="height:74px;border-radius:16px;margin:0"></div></div>`;

// ---------- start page ----------
export async function home() {
  setTitle();
  const here = await frame("home", html`<div class="bones">${bones}</div>`);
  if (!here()) return;
  const draw = () => {
    const { needs, busy, approved } = board;
    const recent = approved.slice(0, 5);
    $("main").innerHTML = html`
      <div class="lead"><h1>${needs.length ? `${count(needs.length, "vendor")} ${needs.length === 1 ? "needs" : "need"} ${me.role === "admin" ? "a" : "your"} decision` : board.all.length ? "Nothing needs you right now" : "No vendors have applied yet"}</h1>${me.demo ? html`<button type="button" class="plain" data-samples>${icon("add")}Check a sample vendor</button>` : ""}</div>
      <div class="${needs.length && (busy.length || recent.length) ? "home" : ""}">${needs.length ? html`<div class="people">${needs.map(c => html`<a href="/case/${c.id}" data-link><strong>${c.name}</strong><span>${c.short}${c.pressure && c.short !== "Text telling us to approve" ? html`<b class="fresh">Tried to influence the decision</b>` : ""}${c.other_account ? html`<b class="fresh">Wants a different bank account</b>` : ""}${c.new_message ? html`<b class="fresh">New message</b>` : ""}</span><time>${when(c.updated_at)}</time></a>`)}</div>`
        : html`<p class="after">${board.all.length ? "Cases show up here when Arka can't decide." : html`<a href="/people" data-link>Add a vendor</a> and send them their sign-in details.`}</p>`}
      <div class="also">${busy.length ? html`<section><h2>Being checked now</h2><div class="people quiet">${busy.map(c => html`<a href="/case/${c.id}/live" data-link><strong>${c.name}</strong><span>Watch Arka work</span><span class="spin"></span></a>`)}</div></section>` : ""}
      ${recent.length ? html`<section><h2>Recently approved</h2><div class="people quiet">${recent.map(c => html`<a href="/case/${c.id}" data-link><strong>${c.name}</strong><span>By ${person(c.decided_by)}</span><time>${when(c.updated_at)}</time></a>`)}</div></section>` : ""}</div></div>`;
  };
  draw();
  every(5000, () => here() && draw());
}

// Someone trying Arka as the approver can send a ready-made application and watch the check.
document.addEventListener("click", async e => {
  const b = e.target.closest?.("[data-samples]"); if (!b || b.disabled) return;
  b.disabled = true;
  const stories = await api("samples").catch(() => []);
  b.disabled = false;
  const box = document.createElement("dialog");
  box.className = "small-box"; box.setAttribute("aria-labelledby", "samples");
  box.innerHTML = html`<h2 id="samples">Check a sample vendor</h2><p>Pick one to send its application. You'll see each check as it runs.</p>
    <div class="picks one">${stories.map(s => html`<button type="button" data-story="${s.id}"><strong>${s.title}</strong><span>${s.about}${s.used ? ". Used before, so it comes up as a duplicate" : ""}</span></button>`)}</div>
    <p class="picked" role="status"></p><button type="button" class="link" data-stay>Cancel</button>`;
  $("[data-stay]", box).onclick = () => box.close();
  $$("[data-story]", box).forEach(s => s.onclick = async () => {
    $$("button", box).forEach(o => { o.disabled = true; }); s.setAttribute("aria-pressed", "true");
    $(".picked", box).innerHTML = html`<span class="spin"></span>Sending the application`;
    try { const { id } = await api("samples/check", { story: s.dataset.story }); box.close(); go(`/case/${id}/live`); }
    catch (error) { $(".picked", box).textContent = error.message; $$("button", box).forEach(o => { o.disabled = false; }); }
  });
  box.onclick = x => { if (x.target === box) box.close(); };
  box.onclose = () => box.remove();
  document.body.append(box); box.showModal();
});

// ---------- lists ----------
export async function list(view) {
  const title = { waiting: "Waiting on vendors", approved: "Approved vendors", finished: "Rejected or closed" }[view];
  setTitle(title);
  const here = await frame(view, html`<div class="bones">${bones}</div>`);
  if (!here()) return;
  const rows = board[view];
  $("main").innerHTML = html`<h1>${title}</h1>${rows.length ? html`<table class="table cases"><thead><tr><th>Vendor</th>${view === "finished" ? html`<th>Result</th>` : ""}<th>Why</th>${view === "waiting" ? "" : html`<th>Decided by</th>`}<th>Updated</th></tr></thead>
    <tbody>${rows.map(c => html`<tr><td><a href="/case/${c.id}" data-link>${c.name}</a></td>${view === "finished" ? html`<td>${RESULT[c.status]}</td>` : ""}<td>${c.short}</td>
      ${view === "waiting" ? "" : html`<td><span class="by">Decided by </span><span class="who-by">${Person(c.decided_by)}</span></td>`}<td class="date">${when(c.updated_at)}</td></tr>`)}</tbody></table>`
    : html`<p class="after">${{ approved: "Approved vendors will appear here.", waiting: "Nobody owes us a reply.", finished: "No vendor has been rejected or closed." }[view]}</p>`}`;
}

// ---------- the dashboard: every run, and what Arka did ----------
const took = s => s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;

function overview(s) {
  const now = [s.needs && `${s.needs} ${s.needs === 1 ? "needs" : "need"} a decision`, s.waiting && `${s.waiting} ${s.waiting === 1 ? "is" : "are"} waiting on the vendor`,
    s.by_person && `${s.by_person} ${s.by_person === 1 ? "was" : "were"} decided by a person`, s.busy && `${s.busy} ${s.busy === 1 ? "is" : "are"} being checked now`].filter(Boolean);
  return html`<h1>Dashboard</h1>
    <p class="after">${!s.vendors ? "No vendors have applied yet." : html`${count(s.vendors, "vendor")}, checked ${count(s.runs, "time")}${s.runs ? `. A check usually takes ${s.typical < 60 ? count(Math.max(1, Math.round(s.typical)), "second") : took(s.typical)}` : ""}. ${s.alone ? `Arka finished ${s.alone} without a person. ` : ""}${now.length ? `${now.length > 1 ? `${now.slice(0, -1).join(", ")} and ${now.at(-1)}` : now[0]}.` : ""}${s.overruled ? ` A person went against Arka ${s.overruled === 1 ? "once" : `${s.overruled} times`}.` : ""}`}</p>`;
}

function runsOf(v) {
  const busy = ["checking", "retrying"].includes(v.status), rows = v.steps.length + busy;
  const name = html`<th scope="rowgroup" rowspan="${rows || 1}"><a href="/case/${v.id}" data-link>${v.name}</a><small>${RESULT[v.status]}</small></th>`;
  const cells = [busy ? html`<td>${v.steps.length ? "Vendor replied" : "New application"}</td><td><a href="/case/${v.id}/live" data-link>Watch Arka work</a></td><td><span class="spin"></span></td><td class="date">Now</td>` : null,
    ...v.steps.map(s => html`<td>${s.run ? s.why : `Decided by ${person(s.who)}`}</td><td>${s.run ? html`<a href="/case/${v.id}/live#run-${s.run}" data-link>${s.did}</a>` : s.did}${s.overruled ? html`<b class="fresh">Went against Arka</b>` : ""}${s.over_a_check ? html`<b class="fresh">Over a failed check</b>` : ""}</td><td class="date">${s.run ? took(s.seconds) : ""}</td><td class="date">${when(s.at)}</td>`)].filter(Boolean);
  return html`<tbody data-row="${v.name.toLowerCase()}" data-result="${RESULT[v.status]}">${(cells.length ? cells : [html`<td colspan="4"></td>`]).map((c, i) => html`<tr>${i ? "" : name}${c}</tr>`)}</tbody>`;
}

export async function dashboard() {
  setTitle("Dashboard");
  const here = await frame("dashboard", html`<div class="bones">${bones}</div>`);
  let data = await api("history");
  if (!here()) return;
  const results = () => [...new Set(data.vendors.map(v => RESULT[v.status]))];
  $("main").innerHTML = html`<div id="overview">${overview(data.summary)}</div>${data.vendors.length ? html`<form class="filters">${field("find", "Find a vendor", { hint: "Name" })}<label class="field"><span>Result</span><select name="result"><option value="">All results</option>${results().map(r => html`<option>${r}</option>`)}</select></label></form>
    <table class="table runs"><thead><tr><th>Vendor</th><th>Step</th><th>What happened</th><th>Time</th><th>When</th></tr></thead>${data.vendors.map(runsOf)}</table><p class="after" id="nobody" hidden>No vendor matches that.</p>` : ""}`;
  const form = $(".filters");
  const filter = () => {
    const name = form.find.value.trim().toLowerCase(), result = form.result.value, all = $$("[data-row]");
    all.forEach(r => { r.hidden = !r.dataset.row.includes(name) || !!result && r.dataset.result !== result; });
    $("#nobody").hidden = all.some(r => !r.hidden);
  };
  if (form) { form.onsubmit = e => e.preventDefault(); form.oninput = filter; }
  // New runs appear by themselves. What you're searching for stays.
  every(5000, async () => {
    const fresh = await api("history").catch(() => null);
    if (!fresh || !here() || JSON.stringify(fresh) === JSON.stringify(data)) return;
    if (!form) return go("/dashboard", true);
    data = fresh;
    const at = $(".runs").contains(document.activeElement) && document.activeElement.getAttribute("href");
    $("#overview").innerHTML = overview(data.summary);
    $$(".runs tbody").forEach(b => b.remove());
    $(".runs").insertAdjacentHTML("beforeend", html`${data.vendors.map(runsOf)}`);
    const known = [...form.result.options].map(o => o.text);
    results().filter(r => !known.includes(r)).forEach(r => form.result.add(new Option(r)));
    filter(); if (at) $(`.runs a[href="${at}"]`)?.focus();
  });
}

// ---------- Arka vs rules only ----------
const RULES = { approved: "Approved", rejected: "Rejected", stopped: "Stopped" };
export async function compare() {
  setTitle("Arka's impact");
  const here = await frame("compare", html`<div class="bones">${bones}</div>`);
  const rows = await api("compare");
  if (!here()) return;
  // A wrong approval avoided matters most, then a genuine vendor let through, then a wrong document caught.
  const weight = r => r.agent !== "approved" ? 0 : r.rules !== "approved" ? 1 : 2;
  const wins = rows.filter(r => r.better).sort((a, b) => weight(a) - weight(b)), rest = rows.filter(r => !r.better);
  const line = r => html`<tr><td><a href="/case/${r.id}" data-link>${r.name}</a></td><td><strong>${RULES[r.rules]}</strong><small>${r.rules_why}</small></td>
    <td><strong>${r.better && r.rules === "approved" && r.agent === "approved" ? "Asked the vendor, then approved" : { review: "Sent to a person", waiting: "Asked the vendor" }[r.agent] || RESULT[r.agent]}</strong><small>${r.better || r.short}</small></td></tr>`;
  $("main").innerHTML = html`<h1>Arka's impact</h1>
    <p class="after">What simple rules would have decided for the same vendors. Rules see the form, the registry and the bank's answer. They can't read documents or replies.</p>
    ${rows.length ? html`<table class="table versus"><thead><tr><th>Vendor</th><th>Rules only</th><th>Arka</th></tr></thead><tbody>${[...wins, ...rest].map(line)}</tbody></table>` : html`<p class="after">Vendors appear here once they've applied.</p>`}`;
}

// ---------- the main feature: two names, or two facts ----------
const words = name => name.toUpperCase().split(/\s+/).filter(Boolean);

function names(rows) {
  const lists = rows.map(r => words(r.name));
  const cells = Math.max(...lists.map(l => l.reduce((n, w) => n + w.length, 0)));
  const boxed = cells <= 20 && lists.every(l => l.length <= 3);
  const known = lists[0];
  return rows.map((row, i) => {
    const list = lists[i], partner = lists[1 - i] || [], aligned = partner.length === list.length;
    const clash = w => !row.ok && !known.includes(w);
    let n = 0;
    return html`<div><div class="who">${icon(row.ok ? "check_circle" : "cancel", row.ok ? "match" : "clash")}<strong>${row.label}</strong></div>
      ${boxed ? html`<div class="name" style="--cells:${cells + 1}" role="img" aria-label="${row.name}">${list.map((w, k) => {
        const width = aligned ? Math.max(w.length, partner[k].length) : w.length;
        return html`<div class="tray ${clash(w) ? "clash" : ""}">${[...w.padEnd(width)].map(c => c === " " ? html`<i></i>` : html`<i style="--n:${n++}">${c}</i>`)}</div>`; })}</div>`
        : html`<p class="line">${list.map(w => html`<span class="${clash(w) ? "clash" : ""}">${w}</span> `)}</p>`}</div>`;
  });
}
// ok: true matches, false is the problem, null is only what they told us.
const facts = rows => rows.map(r => html`<div><div class="who">${r.ok === null ? "" : icon(r.ok ? "check_circle" : "cancel", r.ok ? "match" : "clash")}<strong>${r.label}</strong></div>
  <p class="line">${r.ok !== false ? r.value : html`<span class="clash">${r.value}</span>`}</p></div>`);

function feature(f) {
  if (!f) return "";
  if (f.kind === "list") return html`<ul class="points">${f.items.map(i => html`<li>${icon("cancel", "clash")}<span>${i}</span></li>`)}</ul>`;
  return html`<div class="compare">${f.kind === "names" ? names(f.rows) : facts(f.rows)}</div>`;
}

export const bubbles = messages => messages.map(m => html`<div class="${m.sender === "vendor" ? "vendor" : "agent"}">
  <p>${m.text}</p><time>${me.role === "vendor" || m.sender === "vendor" ? "" : m.sender === "approver" ? me.role === "approver" ? "You, " : "Approver, " : "Arka, "}${when(m.created_at)}</time></div>`);

const TYPES = { proprietorship: "sole owner", partnership: "partnership", llp: "LLP", private_company: "private company", public_company: "public company", other: "other business type" };
const DOCS = { gst_certificate: "GST certificate", pan_card: "PAN card", cheque: "Cancelled cheque", bank_letter: "Bank letter", shop_licence: "Shop licence" };
const SLOTS = { gst_certificate: ["gst_certificate", "GST certificate"], pan_card: ["pan_card", "PAN card"], bank_proof: ["cheque", "bank_letter", "cheque"], shop_licence: ["shop_licence", "shop licence"] };
const docName = u => { if (u.slot === "supporting") return `Supporting document: ${u.filename}`; const s = SLOTS[u.slot], t = u.docs?.length === 1 && u.docs[0].type; return plainName(u) + (s && t && !s.includes(t) ? `, sent as ${s.at(-1)}` : ""); };
const about = u => u.slot === "supporting" && u.docs?.[0]?.fields.about;  // what Arka thinks it is, never whether it's true
const plainName = u => u.docs?.length === 1 && DOCS[u.docs[0].type] || (u.docs?.length > 1 ? "All documents" : u.filename);

// Keep a short name on one line: join its words with spaces that don't break. A long one must wrap on a phone.
const together = (text, names) => names.filter(n => n.length <= 20).reduce((t, n) => t.replaceAll(n, n.replaceAll(" ", "\u00a0")), text);

// ---------- one case ----------
export async function show(id) {
  id = Number(id);
  const here = await frame(id, html`<div class="bones">${bones}</div>`, html`<div class="panel"><div class="bone fit" style="height:28px;width:60%"></div><div class="bone fit" style="height:48px"></div><div class="bone fit" style="height:140px"></div><div class="bone fit" style="height:56px"></div></div>`);
  const c = await api(`cases/${id}`);
  if (!here()) return;
  if (c.busy) return go(`/case/${id}/live`, true);
  const who = c.form.business_name || `Vendor ${id}`;
  setTitle(who);
  drawCase(c, who);
  $("aside").innerHTML = html`<div class="stay">${decision(c, who)}<div class="files">${papers(c)}</div>${c.simulated ? html`<p class="small demo">Demo: registry and bank lookups are simulated.</p>` : ""}</div>`;
  if (c.actions.length) wire(c, who);
  openers(c);
  // Messages and files that arrive while the page is open appear by themselves. What you're writing stays.
  let seen = JSON.stringify([c.messages.length, c.uploads.length]);
  every(4000, async () => {
    const fresh = await api(`cases/${id}`).catch(() => null);
    if (!fresh || !here()) return;
    if (fresh.status !== c.status) return $(".button.done") ? undefined : go(`/case/${id}`, true);
    const now = JSON.stringify([fresh.messages.length, fresh.uploads.length]);
    if (now === seen) return;
    seen = now; drawCase(fresh, who); $(".files").innerHTML = html`${papers(fresh)}`; openers(fresh);
  });
}
const openers = c => { const jump = $(".jump"); if (jump) jump.onclick = () => $(".decide").scrollIntoView({ behavior: "smooth" }); $$("[data-paper]").forEach(b => b.onclick = () => openPaper(c, Number(b.dataset.paper))); };

function drawCase(c, who) {
  const id = c.id, pushed = c.messages.filter(m => m.pressure);
  if (pushed.length) c.answers = c.answers.filter(a => a.label !== "No hidden instructions");  // it would contradict the message above
  const good = !c.story.partial && c.answers.every(a => a.state === "match"), replies = c.messages.filter((m, i, all) => m.sender === "vendor" && !(all[i - 1]?.sender === "vendor" && new Date(m.created_at) - new Date(all[i - 1].created_at) < 2000)).length;
  $("main").innerHTML = html`${wayBack(c)}
    <p class="about"><strong>${who}</strong>, ${[c.form.business_type === "other" && c.form.business_type_other || TYPES[c.form.business_type], c.form.state || c.form.country].filter(Boolean).join(" in ")}, ${c.form.supplies ? `supplying ${lowerFirst(c.form.supplies)}` : ""}</p>
    <h1>${together(c.story.headline, [who, ...(c.story.feature?.kind === "names" ? c.story.feature.rows.map(r => r.name) : [])])}</h1>
    ${pushed.length ? html`<div class="pushed"><strong>What they wrote</strong>${pushed.map(m => html`<p>“${m.text}” <time>${when(m.created_at)}</time></p>`)}</div>` : ""}
    ${c.other_account ? html`<div class="pushed"><strong>${/different account$/.test(c.story.headline) ? "What they wrote" : "They asked to be paid into a different account"}</strong><p>“${c.other_account}”</p></div>` : ""}
    ${feature(c.story.feature)}
    ${c.story.note ? html`<p class="after">${c.story.note}</p>` : ""}
    ${c.story.link ? html`<p class="after"><a href="/case/${c.story.link}" data-link>Open their other application</a></p>` : ""}
    ${c.actions.length && (c.status === "review" || c.silent) ? html`<button type="button" class="plain jump">Go to your decision</button>` : ""}
    ${c.answers.length ? html`<section><h2>${good ? "Everything else checks out" : "What else we looked at"}</h2><ul class="fine">${c.answers.map(a => html`<li>${icon({ match: "check_circle", clash: "cancel", waiting: "schedule" }[a.state], a.state)}<span>${a.label}</span><span>${a.detail}${a.link ? html`. <a href="/case/${a.link}" data-link>Open their case</a>` : ""}</span></li>`)}</ul>
      <p><a href="/case/${id}/live" data-link>See every check</a></p></section>` : ""}
    <section><h2>${replies ? `${who} has replied ${replies === 1 ? "once" : replies === 2 ? "twice" : `${replies} times`}` : c.status === "waiting" ? `${who} hasn't replied yet` : "Messages"}</h2>
      <div class="talk">${bubbles(c.messages)}</div></section>
    ${c.emails.length ? html`<section><h2>Emails to the approver</h2><div class="mails">${c.emails.map(m => html`<details><summary><strong>${m.subject}</strong><span>${posted(m, c.email_on)}</span><time>${when(m.created_at)}</time></summary><p>${m.body}</p></details>`)}</div></section>` : ""}`;
}

const posted = (m, on) => m.status === "sent" ? "Sent" : m.status === "failed" ? `Not sent. ${m.error}` : m.status === "private" ? "Not sent in the demo" : on && m.status !== "not_set_up" ? "Sending" : "Not sent, because no email account is set up";

function papers(c) {
  const main = c.uploads.find(u => u.id === c.document), rest = c.uploads.filter(u => u !== main);
  if (!main) return "";
  return html`<div class="papers"><button type="button" class="paper" data-paper="${main.id}" aria-label="Open ${docName(main)}">${picture(`/api/cases/${c.id}/files/${main.id}`, main)}</button>
    <ul>${[main, ...rest].map(u => html`<li ${u.slot === "supporting" ? html`class="extra"` : ""}><button type="button" class="link" data-paper="${u.id}">${docName(u)}</button>${about(u) ? html`<small>Looks like ${about(u)}. Not verified.</small>` : ""}</li>`)}</ul></div>`;
}

function openPaper(c, id) {
  const u = c.uploads.find(x => x.id === id);
  openFile(`/api/cases/${c.id}/files/${id}`, u, docName(u));
}
const isPicture = file => /\.(jpe?g|png)$/i.test(file.filename);
// The whole photo, or a PDF's first page. If it can't be drawn, a plain "Open" takes its place.
export const picture = (address, file) => html`<img ${isPicture(file) ? "" : html`class="page"`} src="${address}?preview=1" alt="">`;
document.addEventListener("error", e => {
  if (!e.target.matches?.(".paper img")) return;
  const open = document.createElement("span"); open.className = "sheet"; open.textContent = "Open"; e.target.replaceWith(open);
}, true);
export function openFile(address, file, name) {
  const box = document.createElement("dialog");
  box.className = "full"; box.setAttribute("aria-label", name);
  box.innerHTML = html`${isPicture(file) ? html`<img src="${address}" alt="${name}">` : html`<iframe src="${address}" title="${name}"></iframe>`}
    <form method="dialog"><p>${name}, sent ${when(file.created_at)}</p><button>Close</button></form>`;
  box.onclick = e => { if (e.target === box) box.close(); };
  box.onclose = () => box.remove();
  document.body.append(box); box.showModal();
}

const ACT = {
  ask: ["Ask", who => `Send to ${who}`, "Sending", "Sent"], reject: ["Reject", who => `Reject ${who}`, "Rejecting", "Rejected"],
  approve: ["Approve", who => `Approve ${who}`, "Approving", "Approved"], close: ["Close", who => `Close ${who}`, "Closing", "Closed"],
  reopen: ["Reopen", who => `Reopen ${who}`, "Reopening", "Reopened"],
};

function decision(c, who) {
  const outcome = () => {
    const said = { approved: `Approved by ${person(c.decided_by)}`, rejected: `Rejected by ${person(c.decided_by)}`,
      closed: `Closed by ${person(c.decided_by)}`, waiting: `Waiting for ${who} to reply`, review: "Waiting for an approver" }[c.status];
    return html`<div class="panel outcome"><h2>${said}</h2><p>${{ waiting: "It comes back to you if a person is needed, or after a week without a reply.", review: "Admins can look at cases but not decide them." }[c.status] || when(c.updated_at)}</p>${c.decided_why ? html`<p class="why">Reason: ${c.decided_why}</p>` : ""}
      ${c.actions.length ? html`<button type="button" class="plain" data-step>${c.status === "waiting" ? "Decide now" : "Reopen"}</button>` : ""}</div>`;
  };
  if (!c.actions.length) return outcome();
  // Nothing here needs the approver, so the way in is offered quietly.
  const quiet = c.status !== "review" && !c.silent, again = c.actions.includes("reopen");
  return html`${quiet ? outcome() : ""}<form class="panel decide" novalidate ${quiet ? "hidden" : ""}><h2>${c.silent ? "No reply for a week" : again ? "Reopen this case" : "Your decision"}</h2>
    ${again ? html`<p class="explain">${who} will see that their application is under review again.</p>` : ""}
    ${c.actions.length > 1 ? html`<div class="choice" role="group" aria-label="Decision">${["ask", "reject", "approve", "close"].filter(a => c.actions.includes(a)).map(a => html`<button type="button" data-pick="${a}">${ACT[a][0]}</button>`)}</div>` : ""}
    <div data-warning></div>${field("message", `Message to ${who}`, { rows: 4, hint: "Tell them what you need" })}
    ${field("reason", "Reason for your records", { hint: `${who} won't see this` })}<button class="button fit"></button></form>`;
}

function wire(c, who) {
  const form = $(".decide"), button = $(".button", form);
  const step = $("[data-step]");
  if (step) step.onclick = () => { step.closest(".outcome").remove(); form.hidden = false; $("textarea:not([hidden] *),input:not([hidden] *)", form)?.focus(); };
  const holders = c.story.account_names || [];
  const written = { ask: holders.length ? `Please send a bank account in the name of ${holders.join(" or ")}. If you need time to open one, let us know.` : c.status === "waiting" ? c.asks.join("\n") : c.suggested,
    reject: c.suggested_reject };
  let pick;
  const choose = action => {
    pick = action;
    $$("[data-pick]", form).forEach(b => b.setAttribute("aria-pressed", b.dataset.pick === action));
    const talks = action === "ask" || action === "reject";
    $("[data-field=message]", form).hidden = !talks;
    form.message.value = written[action] || "";
    $("[data-warning]", form).innerHTML = action === "approve" && c.failed_checks.length ? html`<p class="warning">This hasn't passed: ${c.failed_checks.map(f => f.text.replace(/\.+$/, "")).join("; ")}.</p>` : action === "close" ? html`<p class="explain">Ends this without approving or rejecting. They can apply again.</p>` : "";
    button.textContent = ACT[action][1](who);
  };
  form.oninput = e => { if (e.target.name === "message") written[pick] = e.target.value; };
  $$("[data-pick]", form).forEach(b => b.onclick = () => choose(b.dataset.pick));
  choose(["ask", "reopen"].find(a => c.actions.includes(a)) || c.actions[0]);
  form.onsubmit = async e => {
    e.preventDefault();
    const talks = pick === "ask" || pick === "reject";
    problem("message", talks && !form.message.value.trim() ? "Write what to tell them." : "", form);
    problem("reason", !form.reason.value.trim() ? "Add a reason so this decision can be explained later." : "", form);
    const wrong = $("[data-problem]", form);
    if (wrong) return $("input,textarea", wrong).focus();
    const ok = await press(button, ACT[pick][2], ACT[pick][3], () => api(`cases/${c.id}/decision`, {
      action: pick, reason: form.reason.value, message: talks ? form.message.value : "", confirm_failed_checks: pick === "approve" }));
    if (ok) { await pause(900); go(`/case/${c.id}`, true); }
  };
}

// ---------- watching the agent work ----------
export const stepList = (steps, at) => html`${steps.map((s, i) => html`<li class="${i < at ? "done" : i === at ? "now" : ""}">${i < at ? icon("check") : i === at ? html`<span class="spin"></span>` : html`<span class="later"></span>`}<span>${s.label}${i === at && s.count ? html` <small>${s.count}</small>` : ""}</span></li>`)}`;
const LOOK = { pass: ["check_circle", "match"], cleared: ["check_circle", "match"], info: ["check_circle", "match"], review: ["cancel", "clash"], reject: ["cancel", "clash"],
  vendor: ["cancel", "clash"], error: ["cancel", "clash"], not_run: ["schedule", "waiting"], not_applicable: ["schedule", "waiting"] };
const ENDING = { approved: "is approved", review: "needs a person", waiting: "has something to fix", rejected: "is rejected", retrying: "will be tried again" };

export async function live(id) {
  id = Number(id);
  const here = await frame(id, html`<div class="bones">${bones}</div>`);
  let c = await api(`cases/${id}`), last = 0, unchanged = 0;
  const known = new Map();  // what each check said last time
  let drawn = null;
  if (!here()) return;
  const who = c.form.business_name || `Vendor ${id}`;
  setTitle(`Checking ${who}`);
  $("main").innerHTML = html`${wayBack(c)}<p class="about"><a href="/case/${id}" data-link>${who}</a></p><h1></h1><ol class="stream" aria-live="polite"></ol>`;
  const title = () => {
    $("h1").innerHTML = html`${c.busy ? `Checking ${who}` : `How Arka checked ${who}`}`;
    const now = c.busy ? JSON.stringify(c.stages) : "";
    if (now === drawn) return;  // so the spinner turns without a jump
    drawn = now;
    $("main>.steps")?.remove();
    if (c.busy) $(".stream").insertAdjacentHTML("beforebegin", html`<ol class="steps" aria-live="polite">${stepList(c.stages, Math.max(0, c.stages.findIndex(s => s.state === "now")))}</ol>`);
  };
  const add = (events, moving) => {
    const steps = events.map((e, i) => {
      last = e.id;
      const slow = moving ? html`style="animation-delay:${Math.min(i, 30) * 55}ms"` : "", cls = moving ? "new" : "";
      if (e.kind === "decision") {
        const status = e.data.status, reasons = e.data.reasons || [], same = unchanged;
        unchanged = 0;
        return html`${same ? html`<li class="${cls} waiting" ${slow}>${icon("check_circle", "waiting")}<span>${count(same, "other check")} unchanged</span></li>` : ""}<li class="ending ${cls} ${location.hash === `#run-${e.run_id}` ? "here" : ""}" id="run-${e.run_id}" ${slow}><h2>${e.data.rule === "question" || !ENDING[status] ? e.text : `${who} ${ENDING[status]}`}</h2><p>${reasons.slice(0, 3).join(". ")}${reasons.length > 3 ? `. And ${reasons.length - 3} more` : ""}</p><time>${when(e.created_at)}</time></li>`;
      }
      if (e.kind === "finding") {
        if (e.data.status === "not_applicable") return "";
        const before = known.get(e.data.issue), now = e.data.status + e.text;
        known.set(e.data.issue, now);
        // Being abroad, or an unusual type, needs a person but isn't a failure.
        const [name, state] = e.data.check === "H11" && e.data.status === "review" ? LOOK.not_run : LOOK[e.data.status] || LOOK.info;
        // A re-check shows only what is different, and anything that is still wrong.
        if (before === now && state !== "clash") { unchanged++; return ""; }
        return html`<li class="${cls} ${state}" ${slow}>${icon(name, state)}<span>${e.text}</span></li>`;
      }
      if (e.kind === "reading") return html`<li class="${cls}" ${slow}>${icon("description")}<span>${e.text}</span></li>`;
      return html`<li class="moment ${cls}" ${slow}><strong>${Person(e.actor)}</strong> ${lowerFirst(e.text)}<time>${when(e.created_at)}</time></li>`;
    });
    $(".stream").insertAdjacentHTML("beforeend", html`${steps}`);
  };
  add(await api(`cases/${id}/events`), c.busy);
  title();
  if (!c.busy) return;
  let asking = false;
  every(1000, async () => {
    if (asking) return;
    asking = true;
    try {
      const fresh = await api(`cases/${id}/events?after=${last}`), now = await api(`cases/${id}`);
      if (!here()) return;
      const ended = c.busy && !now.busy;
      c = now;
      if (fresh.length) add(fresh, true);
      title();
      if (ended) {
        const late = await api(`cases/${id}/events?after=${last}`);
        if (late.length) add(late, true);
        $(".stream").insertAdjacentHTML("afterend", html`<a class="button wide" href="/case/${id}" data-link>Open ${who}</a>`);
        await pause(700); $(".button.wide")?.scrollIntoView({ behavior: "smooth", block: "end" });
      }
    } catch { /* the next second tries again */ } finally { asking = false; }
  });
}
