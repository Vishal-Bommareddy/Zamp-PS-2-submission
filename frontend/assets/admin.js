// Accounts, and what the form asks for.
import { $, $$, api, count, field, go, html, icon, pause, press, problem, setTitle } from "./lib.js";
import { frame } from "./staff.js";
import { me } from "./main.js";
import { ROLE } from "./sidebar.js";

export async function people() {
  const isAdmin = me.role === "admin";
  setTitle(isAdmin ? "Accounts" : "Add a vendor");
  const here = await frame("people", "");
  const users = isAdmin ? await api("users") : [];
  if (!here()) return;
  $("main").innerHTML = html`<div class="split"><div><h1>${isAdmin ? "Who can sign in" : "Add a vendor"}</h1>
    <p class="after">They get a user ID and a temporary password, which they change the first time they sign in.</p>
    ${me.private ? html`<p class="notice">This vendor will only be in your copy of Arka. To add one everyone can see, sign in with the login you were given.</p>` : ""}</div>
    <div><form class="panel narrow" id="add" novalidate>${field("uid", "User ID", { hint: "For example, verma.signs" })}
      ${isAdmin ? html`<div class="choice" role="group" aria-label="Role">${["vendor", "approver", "admin"].map((r, i) => html`<button type="button" data-role="${r}" aria-pressed="${i === 0}">${ROLE[r]}</button>`)}</div>` : ""}
      <button class="button fit">Create account</button></form><div id="made"></div></div></div>
    ${isAdmin ? html`<section><h2 id="total"></h2><table class="table"><thead><tr><th>User ID</th><th>Role</th><th></th></tr></thead><tbody id="users"></tbody></table></section>
      <section><h2>Start the demo again</h2><p>This deletes every application, including visitors' own copies, and puts the sample cases back. Accounts and your form setup stay.</p>
        <button type="button" class="plain" id="wipe">Start again</button></section>` : ""}`;

  let role = "vendor";
  $$("[data-role]").forEach(b => b.onclick = () => { role = b.dataset.role; $$("[data-role]").forEach(o => o.setAttribute("aria-pressed", o === b)); });
  const made = answer => { $("#made").innerHTML = html`<div class="panel narrow secret" role="status"><h2>Send these to them now</h2><dl><dt>User ID</dt><dd>${answer.uid}</dd><dt>Temporary password</dt><dd class="code">${answer.temporary_password}</dd></dl><p class="small">The password won't be shown again.</p></div>`; $("#made").scrollIntoView({ block: "nearest", behavior: "smooth" }); };
  const drawUsers = all => {
    if (!isAdmin) return;
    $("#total").textContent = count(all.length, "account");
    $("#users").innerHTML = html`${all.map(u => html`<tr><td>${u.uid}</td><td>${ROLE[u.role]}</td><td class="right">${u.uid === me.uid ? "You" : html`<button type="button" class="link" data-reset="${u.uid}">Reset password</button>`}</td></tr>`)}`;
    $$("[data-reset]").forEach(b => b.onclick = async () => { b.disabled = true; try { made(await api(`users/${encodeURIComponent(b.dataset.reset)}/reset-password`, {})); } catch (error) { b.textContent = error.message; } });
  };
  drawUsers(users);
  const form = $("#add");
  form.onsubmit = async e => {
    e.preventDefault();
    if (form.uid.value.trim().length < 3) return problem("uid", "Use at least 3 letters.", form);
    const button = $(".button", form);
    const answer = await press(button, "Creating", "Created", () => isAdmin ? api("users", { uid: form.uid.value, role }) : api("vendors", { uid: form.uid.value }));
    if (!answer) return;
    made(answer); form.uid.value = "";
    if (isAdmin) api("users").then(drawUsers).catch(() => {});
    await pause(1200); button.className = "button fit"; button.disabled = false; button.textContent = "Create account";
  };
  const wipe = $("#wipe");
  if (wipe) wipe.onclick = async () => {
    if (!wipe.dataset.sure) { wipe.dataset.sure = "1"; wipe.textContent = "Yes, delete and start again"; wipe.classList.add("danger"); return; }
    if (await press(wipe, "Deleting", "Deleted", () => api("reset-demo", {}))) { await pause(800); go("/"); }
  };
}

const HELP = { gstin: "Looked up in the GST registry", company: "Looked up in the company registry", udyam: "Looked up, but self-declared, so it needs one more proof", shop_licence: "A document only, with nothing to look it up in" };

// Two ready-made forms. Changing any proof below makes it Custom.
const START = {
  standard: ["Standard", "GSTIN is required. Other proofs are optional."],
  flexible: ["Flexible", "No single proof is required. Vendors choose at least one."],
  custom: ["Custom", "You decide. Set each proof below."],
};
const typeOf = setup => ({ Standard: "standard", Flexible: "flexible" }[setup.name] || "custom");

export async function setup() {
  setTitle("What we ask for");
  const here = await frame("setup", "");
  const { current, presets, proof_labels } = await api("setup");
  if (!here()) return;
  let draft = structuredClone(current), mine = typeOf(current) === "custom" ? structuredClone(current.business_proof) : null;
  const draw = () => {
    const proof = draft.business_proof, state = p => proof.must.includes(p) ? "must" : proof.accept.includes(p) ? "may" : "no";
    $("main").innerHTML = html`<h1>What we ask vendors for</h1><p class="after">Changes apply to new applications. Open ones keep the form they started with.</p><div class="rows">
      <section><div class="say"><h2>Form type</h2><p>${START[typeOf(draft)][1]}</p></div><div><div class="choice" role="group" aria-label="Form type">${Object.keys(START).map(key => html`<button type="button" data-preset="${key}" aria-pressed="${typeOf(draft) === key}">${START[key][0]}</button>`)}</div></div></section>
      <section><div class="say"><h2>Proof of business</h2></div><ul class="asks">${Object.entries(proof_labels).map(([p, label]) => html`<li><div><strong>${label}</strong><small>${HELP[p]}</small></div>
        <div class="choice" role="group" aria-label="${label}">${[["must", "Required"], ["may", "Accepted"], ["no", "Don't ask"]].map(([s, text]) => html`<button type="button" data-proof="${p}" data-state="${s}" aria-pressed="${state(p) === s}">${text}</button>`)}</div></li>`)}</ul></section>
      <section><div class="say"><h2>Always asked</h2></div><ul class="fine"><li>${icon("check_circle", "match")}<span>PAN and PAN card</span><span>Shows who is legally behind the business</span></li>
        <li>${icon("check_circle", "match")}<span>Bank account and cheque</span><span>Decides who gets paid, so it can't be turned off</span></li></ul></section>
      <section><div class="say"><h2>Business activity</h2><p>Arka compares what they offer with what they're registered for.</p></div><div><div class="choice" role="group" aria-label="Check their business activity">${[[true, "Check it"], [false, "Don't check"]].map(([v, text]) => html`<button type="button" data-activity="${v}" aria-pressed="${draft.check_activity === v}">${text}</button>`)}</div></div></section>
      <section><div class="say"><h2>Your own requirements</h2>
        <p>Name a document and write the rule in plain English. Arka reads it and checks.</p></div><div>
        ${draft.custom.map((c, i) => html`<div class="panel own" data-own="${i}"><div class="grid">${field(`label${i}`, "Document", { value: c.label, hint: "ISO certificate" })}${field(`rule${i}`, "Rule", { value: c.rule, hint: "Must not be expired" })}</div>
          <div class="field"><span>If it doesn't meet the rule</span><div class="choice" role="group">${[["vendor", "Ask the vendor"], ["review", "Send it to an approver"]].map(([v, text]) => html`<button type="button" data-fail="${v}" aria-pressed="${c.if_it_fails === v}">${text}</button>`)}</div></div>
          <button type="button" class="link" data-remove>Remove</button></div>`)}
        <button type="button" class="plain" id="more">${icon("add")}Add a document</button></div></section>
      <button class="button wide" id="save">Save what we ask for</button></div>`;
    const keep = () => { draft.custom.forEach((c, i) => { c.label = $(`[name=label${i}]`).value; c.rule = $(`[name=rule${i}]`).value; }); };
    const redraw = change => { const y = scrollY; keep(); change(); draw(); scrollTo(0, y); };
    $$("[data-preset]").forEach(b => b.onclick = () => redraw(() => { const key = b.dataset.preset;
      if (typeOf(draft) === "custom") mine = draft.business_proof;  // so switching away and back loses nothing
      draft = { ...draft, name: START[key][0], business_proof: structuredClone(key === "custom" ? mine || draft.business_proof : presets[key].business_proof) }; }));
    $$("[data-proof]").forEach(b => b.onclick = () => redraw(() => {
      const p = b.dataset.proof, s = b.dataset.state;
      proof.must = proof.must.filter(x => x !== p); proof.accept = proof.accept.filter(x => x !== p);
      if (s !== "no") proof.accept.push(p); if (s === "must") proof.must.push(p);
      draft.name = "Custom";
    }));
    $$("[data-activity]").forEach(b => b.onclick = () => redraw(() => { draft.check_activity = b.dataset.activity === "true"; }));
    $$("[data-fail]").forEach(b => b.onclick = () => redraw(() => { draft.custom[b.closest("[data-own]").dataset.own].if_it_fails = b.dataset.fail; }));
    $$("[data-remove]").forEach(b => b.onclick = () => redraw(() => { draft.custom.splice(Number(b.closest("[data-own]").dataset.own), 1); }));
    $("#more").onclick = () => { redraw(() => { draft.custom.push({ id: "", label: "", rule: "", required: true, if_it_fails: "vendor" }); }); $(`[name=label${draft.custom.length - 1}]`).focus(); };
    $("#save").onclick = async () => {
      keep();
      draft.custom.forEach((c, i) => { problem(`label${i}`, c.label.trim().length < 2 ? "Name the document." : c.label.length > 60 ? "Use 60 characters or fewer." : ""); problem(`rule${i}`, c.rule.trim().length < 3 ? "Write the rule." : c.rule.length > 300 ? "Use 300 characters or fewer." : ""); });
      const wrong = $("[data-problem] input"); if (wrong) return wrong.focus();
      const used = new Set();
      draft.custom.forEach((c, i) => { let id = c.id || c.label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 26) || `item_${i}`; if (id.length < 2) id = `item_${id}`; while (used.has(id)) id += "2"; used.add(id); c.id = id; });
      const task = async () => { if (!proof.accept.length) throw new Error("Accept at least one proof that the business is real."); return api("setup", draft, "PUT"); };
      if (await press($("#save"), "Saving", "Saved", task)) { await pause(1100); draw(); }
    };
  };
  draw();
}
