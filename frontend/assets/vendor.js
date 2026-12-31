// What a vendor sees: one form, then one page that says where things stand.
import { $, $$, api, count, deliver, every, field, go, html, icon, pause, press, problem, select, setTitle, stillHere } from "./lib.js";
import { demoNotice, leaving } from "./guest.js";
import { me, setMe } from "./main.js";
import { bubbles, openFile, picture, stepList } from "./staff.js";
import { item, shell } from "./sidebar.js";

const TYPES = [["proprietorship", "Sole owner (proprietorship)"], ["partnership", "Partnership"], ["llp", "LLP"], ["private_company", "Private limited company"], ["public_company", "Public limited company"], ["other", "Something else"]];
const SIZES = [["micro", "Micro"], ["small", "Small"], ["medium", "Medium"], ["none", "Not registered as an MSME"]];
const PROOF = {
  gstin: { name: "gstin", label: "GSTIN", hint: "15 characters", file: ["gst_certificate", "GST certificate, every page"], without: "a GSTIN" },
  company: { name: "company_number", label: "Company or LLP number", hint: "CIN or LLPIN", without: "a company or LLP number" },
  udyam: { name: "udyam", label: "Udyam number", hint: "UDYAM-MH-01-0000001", without: "a Udyam number" },
  shop_licence: { label: "Shop licence", file: ["shop_licence", "Shop licence"], without: "a shop licence" },
};

const PROOF_NAME = { gstin: "GSTIN", company_number: "company or LLP number", udyam: "Udyam number" };

// ---------- what a value must look like ----------
const code = extra => v => v.toUpperCase().replace(extra ? /[^A-Z0-9-]/g : /[^A-Z0-9]/g, "");
// The last character of a GSTIN is worked out from the other 14, so a typing mistake shows at once.
function lastOfGstin(v) {
  const letters = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  const total = [...v.slice(0, 14)].reduce((sum, c, i) => { const n = letters.indexOf(c) * (i % 2 ? 2 : 1); return sum + Math.floor(n / 36) + n % 36; }, 0);
  return letters[(36 - total % 36) % 36];
}
const FORMAT = {
  email: { ok: /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)*\.[A-Za-z]{2,}$/, say: "This isn't a valid email." },
  pan: { ok: /^[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]$/, max: 10, tidy: code(), say: "This isn't a valid PAN." },
  gstin: { ok: { test: v => /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(v) && v[14] === lastOfGstin(v) }, max: 15, tidy: code(), say: "This isn't a valid GSTIN." },
  ifsc: { ok: /^[A-Z]{4}0[A-Z0-9]{6}$/, max: 11, tidy: code(), say: "This isn't a valid IFSC." },
  account_number: { ok: /^\d{9,18}$/, max: 18, tidy: v => v.replace(/\D/g, ""), say: "This isn't a valid account number." },
  company_number: { ok: /^([LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}|[A-Z]{3}-?\d{4})$/, max: 21, tidy: code(true), say: "This isn't a valid company or LLP number." },
  account_abroad: { ok: /^[A-Z0-9]{5,34}$/, max: 34, tidy: code(), say: "This isn't a valid account number or IBAN." },
  swift: { ok: /^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$/, max: 11, tidy: code(), say: "This isn't a valid SWIFT code." },
  tax_id: { ok: /./, max: 30, tidy: code(true) },  // the agent checks it against the country
  udyam: { ok: /^UDYAM-[A-Z]{2}-\d{2}-\d{7}$/, max: 19, tidy: code(true), say: "This isn't a valid Udyam number." },
};
const badFormat = (name, value) => value && FORMAT[name] && !FORMAT[name].ok.test(value) ? FORMAT[name].say : "";

// Tidy while typing, never allow extra characters, and point out a wrong format on leaving the field.
function watch(form) {
  form.addEventListener("input", e => {
    const rule = FORMAT[e.target.name];
    if (!rule?.tidy) return;
    const box = e.target, before = box.value, at = rule.tidy(before.slice(0, box.selectionStart)).length;
    const after = rule.tidy(before).slice(0, rule.max);
    if (after !== before) { box.value = after; box.setSelectionRange(at, at); }
  });
  form.addEventListener("focusout", e => { const text = badFormat(e.target.name, e.target.value?.trim()); if (text) problem(e.target.name, text, form); });
}

export function page(content, current = "home", side = "") {
  shell(html`${item("/", "description", "Your application", { current: current === "home" })}
        ${me.demo ? html`${item("/account", "key", "Sign-in details", { current: current === "account" })}
          ${me.uid.startsWith("guest-") ? "" : html`<button type="button" class="item" data-new title="Start as a new vendor"><span class="slot">${icon("add")}</span><span class="text">Start as a new vendor</span></button>`}` : ""}`, content, { side, kind: "visitor" });
  const fresh = $("[data-new]"); if (fresh) fresh.onclick = () => leaving("new");
}
const upload = (slot, label, types = ".pdf,.jpg,.jpeg,.png") => html`<div class="field upload" data-field="file:${slot}" data-slot="${slot}"><span>${label}</span><label class="drop"><input type="file" accept="${types}"><b>Choose a file</b><em>${allowed(types)}, up to 5 MB</em></label></div>`;
const allowed = types => types === ".pdf" ? "PDF" : "PDF, JPG or PNG";
const tick = (name, label) => html`<label class="tick"><input type="checkbox" name="${name}"><span>${label}</span></label>`;
const shown = box => !box.closest("[hidden]");

export async function home() {
  setTitle("Your application");
  const here = stillHere();
  page(html`<div class="bones"><div class="bone" style="width:70%;height:40px"></div><div class="bone" style="width:50%;height:18px"></div><div class="bone" style="height:220px;margin-top:40px"></div></div>`);
  const [mine, setup] = await Promise.all([api("vendor/case"), api("vendor/form")]);
  if (!here()) return;
  mine ? status(mine, setup) : apply(setup, draft.of === me.id ? draft : {});
}

// ---------- applying ----------
// What was typed, so another page or a reload doesn't lose it. It goes with the tab. Files have to be chosen again.
let draft = (() => { try { return JSON.parse(sessionStorage.getItem("draft")) || {}; } catch { return {}; } })();
export const forgetDraft = () => { draft = {}; sessionStorage.removeItem("draft"); };
// A document everyone must send sits with the others at the top. One they choose to add stays beside its number.
const proofBlock = (p, must) => html`<div class="proof" data-proof="${p}">${PROOF[p].name ? field(PROOF[p].name, PROOF[p].label, { hint: PROOF[p].hint }) : ""}
  ${PROOF[p].file && !must ? upload(...PROOF[p].file) : ""}${must ? "" : html`<button type="button" class="link" data-drop="${p}">Remove</button>`}</div>`;

function apply(setup, last = {}, before = 0) {  // `before`: their earlier application, if there was one
  const { accept, must } = setup.business_proof, extra = accept.filter(p => !must.includes(p));
  const least = Math.max(setup.business_proof.at_least, must.length);
  const without = must.length === 1 ? `I don't have ${PROOF[must[0]].without}` : must.length ? "I don't have all of these" : "I don't have any of these";
  const cannot = html`${tick("none", without)}<div id="why">${field("no_proof_reason", "Reason")}</div>`, reads = setup.reads_files;
  page(html`<h1>Apply to become a vendor</h1>
    ${me.private && !setup.samples.length ? html`<p class="notice"><strong>This is a demo.</strong> Please use made-up details and files.</p>` : ""}
    <form class="rows" novalidate>
      ${setup.samples.length ? html`<section class="samples"><div class="say"><h2>Use a sample vendor</h2><p>Real GSTINs won't be found in this demo. Please don't enter real details.</p></div>
        <div><div class="picks">${setup.samples.map((s, i) => html`<button type="button" data-sample="${i}" aria-pressed="false"><strong>${s.title}</strong><span>${s.about}</span></button>`)}</div><p class="picked" role="status"></p></div></section>` : ""}
      <div class="early">${tick("abroad", "My business is outside India")}<div class="india">${tick("together", "All my documents are in one PDF")}</div></div>
      <section id="foreign"><div class="say"><h2>Documents</h2><p>We check these by hand.</p></div><div>${upload("abroad", "Proof of registration or bank document (optional)")}</div></section>
      <section class="india" id="papers"><div class="say"><h2>Your documents</h2>${reads ? html`<p>We'll copy your GSTIN, PAN and IFSC from these.</p>` : ""}</div>
        <div>${upload("combined", "One PDF with all your documents", ".pdf")}${must.filter(p => PROOF[p].file).map(p => html`<div data-proof="${p}">${upload(...PROOF[p].file)}</div>`)}
        ${upload("pan_card", "PAN card")}${upload("bank_proof", "Cancelled cheque or bank letter")}${must.length ? cannot : ""}</div></section>
      <section><div class="say"><h2>Your business</h2>${reads ? html`<p class="india">Fix anything we copied wrong.</p>` : ""}</div><div><div class="grid">${field("business_name", "Business name")}${select("business_type", "Type of business", TYPES)}
        ${field("business_type_other", "Which type", { hint: "For example, a trust or society" })}
        ${field("supplies", "What you'll supply", { hint: "For example, shop signboards" })}${field("email", "Contact email", { type: "email", extra: "email", hint: "name@company.com" })}
        ${select("state", "State", setup.states.map(s => [s, s]))}${select("country_pick", "Country", [...setup.countries.map(c => [c.name, c.name]), ["other", "Another country"]])}${field("country", "Which country")}${field("tax_id", "Tax number")}</div></div></section>
      <section class="india" id="registered"><div class="say"><h2>Proof of registration</h2>${must.length ? html`<p id="others" hidden>Add any other proof you have.</p>` : html`<p>Choose ${least === 2 ? "at least two" : "at least one"}.</p>`}</div>
        <div><div id="proofs">${must.map(p => proofBlock(p, true))}</div>
        <div id="adders"><div class="adders">${extra.map(p => html`<button type="button" class="plain" data-add="${p}">${icon("add")}${PROOF[p].label}</button>`)}</div></div>
        <div data-field="proof"></div>${must.length ? "" : cannot}</div></section>
      <section class="india"><div class="say"><h2>Tax</h2></div><div><div class="grid">${field("pan", "PAN", { hint: "10 characters" })}${select("enterprise_size", "MSME size (optional)", SIZES)}</div></div></section>
      <section class="india"><div class="say"><h2>Bank account</h2><p>It has to be in the business's name. Sole owners can use their own account.</p></div>
        <div><div class="grid">${field("account_number", "Account number", { hint: "9 to 18 digits", note: reads ? "We don't copy this one. Please type it." : "" })}${field("ifsc", "IFSC", { hint: "11 characters" })}</div></div></section>
      <section id="bank-abroad"><div class="say"><h2>Bank account</h2><p>It has to be in the business's name.</p></div>
        <div><div class="grid">${field("account_abroad", "Account number or IBAN")}${field("swift", "SWIFT code", { hint: "8 or 11 characters" })}</div></div></section>
      ${setup.custom.length ? html`<section class="india"><div class="say"><h2>Also needed</h2></div><div>${setup.custom.map(c => html`${upload(`custom:${c.id}`, c.label + (c.required ? "" : " (optional)"))}<p class="small rule">${c.rule}</p>`)}</div></section>` : ""}
      <button class="button">Send application</button></form>`);

  const form = $("form");
  const keepDraft = () => { draft = { ...read(form), of: me.id }; try { sessionStorage.setItem("draft", JSON.stringify(draft)); } catch { /* storage is full or off */ } };
  const reader = reads ? readAhead(form, () => { arrange(); keepDraft(); }) : { chosen() {}, sampled() {}, busy: new Set(), filled: () => ({}) };
  files(form, reader.chosen); watch(form);
  ["input", "change"].forEach(kind => form.addEventListener(kind, keepDraft));
  FIELDS.forEach(n => { if (last[n] && form[n]) form[n].value = last[n]; });
  if (last.country && last.country !== "India") { form.abroad.checked = true; form.country_pick.value = setup.countries.some(c => c.name === last.country) ? last.country : "other"; }

  // One place decides what is visible. Hidden things are never required and never sent.
  const arrange = () => {
    const abroad = form.abroad.checked, none = form.none.checked, together = form.together.checked;
    $("[data-field=business_type_other]", form).hidden = form.business_type.value !== "other";
    $("[data-field=country_pick]", form).hidden = $("[data-field=tax_id]", form).hidden = $("#foreign").hidden = $("#bank-abroad").hidden = !abroad;
    $("[data-field=country]", form).hidden = !abroad || form.country_pick.value !== "other";
    const local = setup.countries.find(c => c.name === form.country_pick.value);  // each country has its own name for it
    $("[data-field=tax_id] span", form).textContent = local?.label || "Tax number"; form.tax_id.placeholder = local?.hint || "";
    $("[data-field=state]", form).hidden = abroad;
    $$(".india", form).forEach(s => { s.hidden = abroad; });
    // With one required proof, or none, "I don't have it" clears the whole question.
    // Other proofs can still be added, because they help the person who decides.
    $("#proofs").hidden = $("#adders").hidden = none && !must.length;
    if (must.length === 1) $$(`[data-proof="${must[0]}"]`, form).forEach(part => { part.hidden = none; });
    $("#registered").hidden = abroad || !(extra.length || must.some(p => PROOF[p].name));
    if ($("#others")) $("#others").hidden = !none || !extra.length;
    $("#why").hidden = !none;
    $$("[data-slot]", form).forEach(box => { if (!/^(combined|abroad|custom:)/.test(box.dataset.slot)) box.hidden = together; });
    $("[data-slot=combined]", form).hidden = !together;
  };
  form.addEventListener("change", e => { arrange(); if (e.target.name === "none") problem("proof", "", form); });
  $$("[data-add]", form).forEach(b => b.onclick = () => {
    b.hidden = true; problem("proof", "", form);
    $("#proofs").insertAdjacentHTML("beforeend", html`${proofBlock(b.dataset.add, false)}`);
    const added = $("#proofs").lastElementChild; files(added, reader.chosen); arrange();
    $("[data-drop]", added).onclick = () => { added.remove(); b.hidden = false; };
    $("input", added).focus();
  });
  arrange();

  $$("[data-sample]", form).forEach(b => b.onclick = async () => {
    const s = setup.samples[b.dataset.sample], all = $$("[data-sample]", form), note = $(".picked", form);
    all.forEach(o => { o.disabled = true; o.setAttribute("aria-pressed", o === b); });
    note.innerHTML = html`<span class="spin"></span>${reads ? "Reading the documents" : "Filling in the form"}`;
    try {
      ["abroad", "none", "together"].forEach(n => { form[n].checked = false; });
      $$("[data-field]", form).forEach(box => problem(box.dataset.field, "", form));
      // What the documents say is read from them, like any vendor's. The rest was typed for this sample.
      const typed = left => FIELDS.forEach(n => { if (form[n] && (!left || !form[n].value)) form[n].value = !left && reads && FROM_FILES.includes(n) ? "" : s.form[n] || ""; });
      typed(false); reader.sampled();
      if (must.length !== 1 || must[0] !== "gstin") $('[data-add="gstin"]:not([hidden])', form)?.click();  // a client who doesn't insist on a GSTIN
      arrange();
      await Promise.all(Object.entries(s.files).map(([slot, name]) => attach(form, slot, s.vendor, name)));
      await Promise.all(reader.busy);
      typed(true); arrange(); keepDraft();
      note.innerHTML = html`Filled in as <strong>${s.form.business_name}</strong>.${s.used ? " This one has applied before, so it will come up as a duplicate." : ""} <button type="button" class="link">Go to Send</button>`;
      $("button", note).onclick = () => { const send = $("form>.button"); send.scrollIntoView({ block: "center", behavior: "smooth" }); send.focus({ preventScroll: true }); };
    } catch (error) { note.textContent = error.message || "We couldn't fill it in. Please try again."; b.setAttribute("aria-pressed", "false"); }
    all.forEach(o => { o.disabled = false; });
  });

  const check = () => {
    const none = form.none.checked && shown(form.none), softProof = none && must.length >= 2;
    const need = { business_name: "Enter your business name.", business_type: "Choose a type.", business_type_other: "Tell us which type.", supplies: "Tell us what you'll supply.", email: "Enter an email.",
      state: "Choose a state.", country_pick: "Choose a country.", country: "Enter your country.", tax_id: "Enter your tax number.", no_proof_reason: "Tell us why.", pan: "Enter your PAN.", account_number: "Enter the account number.", ifsc: "Enter the IFSC.", account_abroad: "Enter the account number or IBAN.", swift: "Enter the SWIFT code." };
    $$("[data-field]", form).forEach(box => problem(box.dataset.field, "", form));
    Object.entries(need).forEach(([name, text]) => { const box = form[name]; if (shown(box)) problem(name, box.value.trim() ? badFormat(name, box.value.trim()) : text, form); });
    $$("[data-proof] input:not([type=file])", form).filter(shown).forEach(box => {
      const v = box.value.trim(), optional = softProof || !must.includes(box.closest("[data-proof]").dataset.proof);
      problem(box.name, v ? badFormat(box.name, v) : softProof ? "" : optional ? `Enter the ${PROOF_NAME[box.name]}, or remove it.` : `Enter the ${PROOF_NAME[box.name]}.`, form);
    });
    $$("[data-slot]", form).filter(shown).forEach(box => {
      const proof = box.closest("[data-proof]")?.dataset.proof, number = proof && $(`[data-proof="${proof}"] input:not([type=file])`, form);
      const optional = box.textContent.includes("(optional)") || softProof && !number?.value.trim();
      problem(box.dataset.field, optional || $("input", box).files[0] ? "" : "Add this file.", form);
    });
    if (shown(form.country) && /^(india|bharat)$/i.test(form.country.value.trim())) problem("country", "Untick “My business is outside India” instead.", form);
    const given = new Set($$("[data-proof]", form).filter(shown).map(part => part.dataset.proof)).size;
    if (shown($("#proofs")) && !form.abroad.checked && !none && given < least) problem("proof", least === 2 ? "Add at least two of these." : "Add at least one of these.", form);
    return !$$("[data-problem]", form).some(shown);
  };
  form.onsubmit = async e => {
    e.preventDefault();
    if (!check() && reader.busy.size) {  // a file we're still reading may fill the gap
      const send = $("form>.button"), words = send.innerHTML;
      send.disabled = true; send.innerHTML = html`<span class="spin"></span>Reading your files`;
      await Promise.all(reader.busy);
      send.disabled = false; send.innerHTML = words;
      if (check()) {  // filled in just now, so they see it before it goes
        $(".form-problem", form)?.remove();
        send.insertAdjacentHTML("beforebegin", html`<p class="form-note" role="status">We've filled in the rest from your files. Check it, then press Send.</p>`);
        return;
      }
    }
    $(".form-note", form)?.remove();
    if (stopAtProblem(form)) return;
    const data = { country: "India", ...read(form) };
    if (form.abroad.checked && form.country_pick.value !== "other") data.country = form.country_pick.value;
    if (await press($("form>.button"), "Sending", "Sent", () => deliver("vendor/case", pack({ form: JSON.stringify(data), filled: JSON.stringify(reader.filled()) }, form), async () => ((await api("vendor/case"))?.id || 0) !== before))) { forgetDraft(); if (me.demo) setMe(await api("me")); await pause(700); go("/"); }
  };
}

function stopAtProblem(form) {
  const wrong = $$("[data-problem]", form).find(shown);
  if (!wrong) return false;
  wrong.scrollIntoView({ block: "center", behavior: "smooth" });
  $("input,select,textarea", wrong)?.focus({ preventScroll: true });
  return true;
}

// ---------- reading a file as soon as it's chosen ----------
const FROM_FILES = ["business_name", "business_type", "state", "pan", "gstin", "ifsc"];
const SOURCE = { gst_certificate: "From your GST certificate", pan_card: "From your PAN card", bank_proof: "From your cheque or bank letter" };

// Fills in empty boxes only. Anything the vendor typed or corrected is theirs, and stays.
function readAhead(form, changed) {
  const filled = {}, latest = {}, busy = new Set(), bank = {};  // bank: which file holds the cheque
  const forget = name => { delete filled[name]; $(`[data-field="${name}"] .from`, form)?.remove(); };
  form.addEventListener("input", e => { if (filled[e.target.name]) forget(e.target.name); });
  // They type the account number, so it can be compared with the cheque. We say if it differs, never what the cheque shows.
  const account = form.account_number, note = $(".from", account.closest(".field")), usual = note.textContent;
  let given = false;  // the number came with a sample vendor, so nobody has to type it
  const plain = () => { note.textContent = given ? "Filled in for this sample. A real vendor types it." : usual; note.classList.remove("differs"); };
  note.setAttribute("role", "status");
  async function compare() {
    const number = account.value.trim(), file = form.together.checked ? bank.combined : bank.bank_proof;
    if (!file || !number || badFormat("account_number", number)) return plain();
    const { same } = await api("vendor/account", { file, number }).catch(() => ({}));
    if (account.value.trim() !== number || !form.isConnected) return;  // they are still changing it
    if (same !== false) return plain();
    note.textContent = "This doesn't match the number on your cheque or bank letter. Please check it."; note.classList.add("differs");
  }
  account.addEventListener("input", () => { given = false; plain(); });
  account.addEventListener("change", compare);
  form.together.addEventListener("change", compare);
  async function look(slot, file, sample, say) {
    say(html`<span class="spin"></span>Reading this file`);
    const data = new FormData(); data.append("slot", slot); data.append("file", file);
    const found = await api("vendor/read", data).catch(() => null);
    if (latest[slot] !== file || !form.isConnected) return;  // they have chosen another one since
    if (!found?.read) return say(sample ? "" : "We couldn't read this file. Please type the details.");
    bank[slot] = found.account_file;
    let added = 0;
    Object.entries(found.fields).forEach(([name, { value, from }]) => {
      const box = form[name];
      if (slot !== "combined" && from !== slot) return;  // the wrong document for this box
      if (!box || filled[name] || box.value.trim() && box.value.trim() !== value) return;
      box.value = value;
      if (!box.value) return;  // not one of the choices in this list
      filled[name] = { from, slot }; added++; problem(name, "", form);
      $(`[data-field="${name}"]`, form).insertAdjacentHTML("beforeend", html`<small class="from">${SOURCE[from]}</small>`);
    });
    say(found.note && !sample ? found.note : added ? `${count(added, "detail")} copied` : "", !!found.note && !sample);
    changed(); compare();
  }
  return {
    busy,
    sampled() { given = true; plain(); },
    filled: () => Object.fromEntries(Object.entries(filled).filter(([name]) => shown(form[name])).map(([name, f]) => [name, f.from])),
    chosen(input) {
      const box = input.closest("[data-slot]"), slot = box.dataset.slot, file = input.files[0], sample = input.sample;
      input.sample = false;
      if (slot === "abroad" || slot.startsWith("custom:")) return;
      // What came from the file that was here goes with it.
      Object.keys(filled).filter(name => filled[name].slot === slot).forEach(name => { form[name].value = ""; forget(name); });
      latest[slot] = file; delete bank[slot]; plain();
      $(".heard", box)?.remove();
      if (!file) return changed();
      box.insertAdjacentHTML("beforeend", html`<p class="heard" role="status"></p>`);
      const line = $(".heard", box), job = look(slot, file, sample, (text, look) => { line.innerHTML = html`${text}`; line.classList.toggle("look", !!look); }).finally(() => busy.delete(job));
      busy.add(job);
    },
  };
}

function files(root, chosen = () => {}) {
  $$(".drop input", root).forEach(input => {
    const box = input.closest(".drop"), where = input.closest("[data-field]");
    const draw = () => {
      const f = input.files[0]; box.classList.toggle("has", !!f);
      $("b", box).textContent = f ? f.name : "Choose a file"; $("em", box).textContent = f ? "Choose a different file" : `${allowed(input.accept)}, up to 5 MB`;
    };
    input.onchange = () => {
      const f = input.files[0];
      const wrong = !f ? "" : f.size > 5 * 1024 * 1024 ? "This file is larger than 5 MB." : !input.accept.split(",").some(t => f.name.toLowerCase().endsWith(t)) ? `Choose a ${allowed(input.accept)}.` : "";
      if (wrong) input.value = "";
      draw(); problem(where.dataset.field, wrong, where.parentElement); chosen(input);
    };
    box.ondragover = e => { e.preventDefault(); box.classList.add("over"); };
    box.ondragleave = () => box.classList.remove("over");
    box.ondrop = e => { e.preventDefault(); box.classList.remove("over"); if (!e.dataTransfer.files.length) return; input.files = e.dataTransfer.files; input.dispatchEvent(new Event("change", { bubbles: true })); };
  });
}

// Put one of the sample documents into its upload box, as if it had been chosen from the device.
async function attach(root, slot, vendor, name) {
  const answer = await fetch(`/api/vendor/samples/${vendor}/${name}`);
  if (!answer.ok) throw new Error("We couldn't get the sample documents. Please try again.");
  const input = $(`[data-slot="${slot}"] input`, root), list = new DataTransfer();
  list.items.add(new File([await answer.blob()], name));
  input.sample = true; input.files = list.files; input.dispatchEvent(new Event("change", { bubbles: true }));
}

const FIELDS = ["business_name", "business_type", "business_type_other", "supplies", "email", "country", "tax_id", "state", "pan", "gstin", "no_proof_reason", "company_number", "udyam", "enterprise_size", "account_number", "ifsc", "account_abroad", "swift"];
const read = form => Object.fromEntries(FIELDS.filter(n => form[n] && shown(form[n])).map(n => [n, form[n].value.trim()]));
function pack(values, root) {
  const data = new FormData(), slots = [];
  Object.entries(values).forEach(([k, v]) => data.append(k, v));
  $$("[data-slot]", root).filter(shown).forEach(box => { const f = $("input", box).files[0]; if (f) { data.append("files", f); slots.push(box.dataset.slot === "abroad" ? "combined" : box.dataset.slot); } });
  data.append("slots", JSON.stringify(slots));
  return data;
}

// ---------- after applying ----------
const TITLES = { "Checking your details": "We're checking your details", "Under review": "Your application is under review", Approved: "You're approved", "Not approved": "We couldn't approve your application", Closed: "This application is closed" };
const NOTES = { "Checking your details": "This usually takes less than a minute.", "Under review": "A person will check it.", Approved: "You don't need to do anything else." };

// Which field or file answers which request. Everything else stays one click away.
const FIX = [
  ["business_name", "Business name", /business name/], ["business_type", "Type of business", /business type/], ["business_type_other", "Which type", /^$/],
  ["supplies", "What you'll supply", /supply/], ["email", "Contact email", /email/], ["country", "Country", /country|business is in/], ["tax_id", "Tax number", /tax number/], ["state", "State", /\bstate\b/], ["pan", "PAN", /\bpan\b(?! card\.)/], ["gstin", "GSTIN", /gstin/],
  ["company_number", "Company or LLP number", /company or llp/], ["udyam", "Udyam number", /udyam/], ["account_number", "Account number", /\baccount\b/], ["ifsc", "IFSC", /ifsc|account details/], ["account_abroad", "Account number or IBAN", /iban/], ["swift", "SWIFT code", /swift/],
];
const PAPERS = [["bank_proof", "Cancelled cheque or bank letter", /cheque|bank letter/], ["pan_card", "PAN card", /pan card/], ["gst_certificate", "GST certificate", /gst certificate/], ["shop_licence", "Shop licence", /shop licence/]];

// Make the document or detail in a request easy to spot. Only the first mention, or nothing would stand out.
const THINGS = ["cancelled cheque or bank letter", "account number and IFSC", "PAN and GSTIN", "company or LLP number", "business name", "GST certificate", "cancelled cheque", "account details", "account number", "Udyam number", "business type", "shop licence", "bank letter", "tax number", "PAN card", "GSTIN", "IFSC", "email", "state", "PAN"];
function named(text, custom) {
  const safe = [...custom.map(c => c.label), ...THINGS].map(t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const found = text.match(new RegExp(`(?<![A-Za-z])(?:${safe.join("|")})(?![A-Za-z])`, "i"));
  return found ? html`${text.slice(0, found.index)}<strong>${found[0]}</strong>${text.slice(found.index + found[0].length)}` : text;
}

// Only that a step is finished, never how it went.
function drawSteps(steps, at) {
  $(".steps").innerHTML = stepList(steps, at);
}

const fileLabel = (c, slot, foreign) => slot === "supporting" ? "Supporting document" : slot === "combined" ? foreign ? "Your document" : "All documents"
  : PAPERS.find(p => p[0] === slot)?.[1] || c.custom.find(x => `custom:${x.id}` === slot)?.label || "Document";

// The right side: what they gave us, and which file we couldn't use.
function sent(c, foreign, taxLabel) {
  const redo = new Set(c.can_insist.map(i => i.issue.split(".")).filter(([check]) => ["D1", "D2", "C"].includes(check)).map(([check, item]) => check === "C" ? `custom:${item}` : item));
  const files = [...new Map(c.files.map(f => [f.slot === "supporting" ? f.id : f.slot, f])).values()];  // the newest of each
  const row = f => {
    const name = fileLabel(c, f.slot, foreign), wrong = c.can_edit && redo.has(f.slot);
    return html`<li><strong>${name}</strong>${wrong ? html`<span>${f.filename}</span>` : html`<button type="button" class="link" data-file="${f.id}" aria-label="Open ${name}">${f.filename}</button>`}
      ${wrong ? html`<em>Needs replacing</em><button type="button" class="paper" data-file="${f.id}" aria-label="Enlarge ${name}">${picture(`/api/vendor/files/${f.id}`, f)}</button>`
        : c.can_edit && f.slot !== "supporting" ? html`<button type="button" class="link swap" data-replace="${f.slot}" aria-label="Replace ${name}">Replace</button>` : ""}</li>`;
  };
  const typed = [["Business name", "business_name"], ["Supplies", "supplies"], ["GSTIN", "gstin"], ["Company or LLP number", "company_number"], ["Udyam number", "udyam"], ["PAN", "pan"], [taxLabel || "Tax number", "tax_id"], ["Account number", "account_number"], ["IFSC", "ifsc"], ["Account number or IBAN", "account_abroad"], ["SWIFT code", "swift"]].filter(([, n]) => c.form[n]);
  return html`<div class="stay"><div class="panel sent"><h2>What you've sent</h2>
    ${files.length ? html`<ul>${files.map(row)}</ul>` : ""}
    ${typed.length ? html`<dl>${typed.map(([l, n]) => html`<div><dt>${l}</dt><dd>${c.form[n]}</dd></div>`)}</dl>` : ""}</div></div>`;
}

// The conversation redraws by itself, so a half-written message is never lost.
function talk(messages, reviewing) {
  const last = messages.at(-1), waiting = reviewing && last.sender === "you" && Date.now() - new Date(last.created_at) < 60000;
  $(".talk").innerHTML = html`${bubbles(messages.map(m => ({ ...m, sender: m.sender === "you" ? "agent" : "vendor" })))}${waiting ? html`<div class="vendor typing" role="status"><span class="spin"></span>Replying</div>` : ""}`;
}

function status(c, setup) {
  const local = setup.countries.find(x => x.name === c.form.country);  // each country has its own name for a tax number
  const here = stillHere(), reviewing = c.can_reply && !c.can_edit, asks = c.to_do, wanted = asks.join(" ").toLowerCase();
  const input = ([n, label]) => n === "business_type" ? select(n, label, TYPES, c.form[n]) : n === "state" ? select(n, label, setup.states.map(s => [s, s]), c.form[n])
    : n === "country" ? select(n, label, [...new Set(["India", ...setup.countries.map(x => x.name), c.form.country])].filter(Boolean).map(x => [x, x]), c.form[n]) : field(n, n === "tax_id" && local?.label || label, { value: c.form[n] || "", hint: n === "tax_id" && local?.hint || "" });
  // A vendor outside India never sees the Indian fields, and the other way round.
  const foreign = c.form.country && c.form.country !== "India", abroad = ["business_name", "business_type", "business_type_other", "supplies", "email", "country", "tax_id", "account_abroad", "swift"];
  const fits = ([n]) => foreign ? abroad.includes(n) : !["tax_id", "account_abroad", "swift"].includes(n);
  const papers = foreign ? [] : [...PAPERS, ...c.custom.map(x => [`custom:${x.id}`, x.label, new RegExp(x.label.toLowerCase().replace(/[^a-z0-9 ]/g, "."))])];
  // Don't offer a proof this client never asked for.
  const asked = { gstin: "gstin", company_number: "company", udyam: "udyam" };
  const useful = n => !asked[n] || c.form[n] || c.business_proof.accept.includes(asked[n]);
  // The boxes come in the same order as the numbered requests above them.
  const now = list => list.filter(i => i[2].test(wanted)).sort((a, b) => wanted.search(a[2]) - wanted.search(b[2])), later = list => list.filter(i => !i[2].test(wanted) && useful(i[0])), fixes = FIX.filter(fits);
  // While a person has the case this is a chat: newest message last, box to write in below it.
  const conversation = c.messages.length ? html`<section><h2>Messages</h2><div class="talk"></div></section>` : "";
  page(html`<h1>${asks.length ? asks.length === 1 ? "We need one more thing from you" : `We need ${count(asks.length, "thing")} from you` : c.can_edit ? "We have a question for you" : TITLES[c.status]}</h1>${demoNotice(c)}
    ${asks.length ? html`<ol class="todo">${asks.map(a => { const sure = c.can_insist.find(i => i.ask === a); return html`<li>${named(a, c.custom)}${sure ? html`<div class="sure"><button type="button" class="link" data-insist="${sure.issue}" aria-pressed="false">What I sent is correct</button></div>` : ""}</li>`; })}</ol>` : NOTES[c.status] ? html`<p class="after"><span id="wait">${NOTES[c.status]}</span></p>` : ""}${c.busy ? html`<ol class="steps" aria-live="polite"></ol>` : ""}
    ${reviewing ? conversation : ""}
    ${c.can_reply ? html`<form class="panel reply" novalidate>
      ${c.can_edit && now(fixes).length ? html`<div class="grid">${now(fixes).map(input)}</div>` : ""}${c.can_edit ? now(papers).map(([s, l]) => upload(s, l)) : ""}
      ${field("text", asks.length ? "Message (optional)" : "Your message", { rows: 3, hint: asks.length ? "Ask a question or explain" : "Anything we should know" })}
      ${c.can_edit ? html`<div id="swaps"></div><div class="grid" id="details" hidden>${later(fixes).map(input)}</div>` : ""}
      <div id="extra" hidden>${upload("supporting", "Supporting document")}<p class="small rule">A letter, for example.${asks.length ? " We still need what's listed above." : ""}</p></div>
      <div class="adders">${c.can_edit ? html`<button type="button" class="plain" data-open="details">${icon("add")}Correct something else</button>` : ""}<button type="button" class="plain" data-open="extra">${icon("add")}Add a supporting document</button></div>
      <button class="button fit">Send</button></form>` : ""}
    ${c.can_apply_again ? html`<button type="button" class="button wide" id="again">Apply again</button>` : ""}
    ${reviewing ? "" : conversation}`, "home", sent(c, foreign, local?.label));
  if (c.messages.length) talk(c.messages, reviewing);
  if (c.can_apply_again) $("#again").onclick = () => { writing = true; apply(setup, c.form, c.id); scrollTo(0, 0); };
  if (c.busy) setTimeout(() => { if (here()) $("#wait").textContent = "This is taking longer than usual. You can come back later."; }, Math.max(0, 60 - c.busy_for) * 1000);
  if (c.busy) {
    // Steps tick one after another, and never before the server says they're finished.
    let at = Math.max(0, c.steps.findIndex(s => s.state !== "done")), steps = c.steps;
    let walking = false;
    const walk = async upTo => {
      if (walking) return;
      walking = true;
      for (; here(); at++, await pause(400)) { drawSteps(steps, at); if (at >= upTo()) break; }
      walking = false;
    };
    const real = () => steps.findIndex(s => s.state !== "done");
    walk(real);
    every(1500, async () => { const fresh = await api("vendor/case").catch(() => null); if (!fresh || !here()) return; if (fresh.busy) { steps = fresh.steps; return walk(real); } if (walking) return; await walk(() => steps.length); if (here()) go("/", true); });
  }
  // An approver can step in at any time, so this page keeps itself current unless something is being written.
  let writing = false;
  if (!c.busy && !reviewing) every(5000, async () => {
    const fresh = writing ? null : await api("vendor/case").catch(() => null);
    if (fresh && here() && !writing && (fresh.status !== c.status || fresh.messages.length !== c.messages.length)) go("/", true);
  });
  if (reviewing) {
    let shownCount = c.messages.length;
    const toEnd = () => $(".reply")?.scrollIntoView({ block: "end", behavior: "smooth" });
    if (c.messages.some(m => m.sender === "you")) setTimeout(toEnd, 60);  // after the page has scrolled to its top
    every(2500, async () => {
      const fresh = await api("vendor/case").catch(() => null);
      if (!fresh || !here()) return;
      if (fresh.status !== c.status && !$(".reply [name=text]")?.value) return go("/", true);
      if (fresh.messages.length !== shownCount || $(".typing")) { const more = fresh.messages.length > shownCount; shownCount = fresh.messages.length; talk(fresh.messages, true); if (more) toEnd(); }
    });
  }
  $$("[data-file]").forEach(b => b.onclick = () => { const f = c.files.find(x => x.id === Number(b.dataset.file)); openFile(`/api/vendor/files/${f.id}`, f, fileLabel(c, f.slot, foreign)); });
  const form = $(".reply"); if (!form) return;
  files(form); watch(form);
  // A file that was fine can still be swapped. One we already ask for has its box in the form.
  $$("[data-replace]").forEach(b => {
    const slot = b.dataset.replace, box = () => $(`[data-slot="${slot}"]`, form);
    b.hidden = !!box();
    b.onclick = () => {
      const added = box(); writing = true;
      b.textContent = added ? "Replace" : "Keep this one";
      if (added) return added.remove();
      $("#swaps").insertAdjacentHTML("beforeend", html`${upload(slot, fileLabel(c, slot, foreign))}`);
      files(box()); box().scrollIntoView({ block: "center", behavior: "smooth" }); $("input", box()).focus({ preventScroll: true });
    };
  });
  const ready = $("[data-fix]");
  if (ready) ready.onclick = async () => {
    const fix = c.demo.fix;
    ready.disabled = writing = true;
    $$('[data-insist][aria-pressed="true"]').forEach(b => b.click());  // otherwise the box it goes into stays hidden
    try {
      Object.entries(fix.form).forEach(([n, v]) => { if (form[n]) form[n].value = v; });
      await Promise.all(Object.entries(fix.files).map(([slot, name]) => attach(form, slot, fix.vendor, name)));
      ready.replaceWith("Added below. Press Send.");
      $(".button", form).scrollIntoView({ block: "center", behavior: "smooth" });
    } catch (error) { ready.disabled = false; ready.textContent = error.message; }
  };
  $$("[data-open]", form).forEach(b => b.onclick = () => { $("#" + b.dataset.open).hidden = false; b.hidden = true; if (c.can_edit) arrange(); $("input,select", $("#" + b.dataset.open)).focus(); });
  const arrange = () => { const other = $("[data-field=business_type_other]", form); if (other) other.hidden = form.business_type.value !== "other"; };
  form.addEventListener("change", arrange); if (c.can_edit) arrange();
  ["input", "change"].forEach(kind => form.addEventListener(kind, () => { writing = true; }));
  // Our reading could be wrong. The vendor can stand by what they sent, and a person looks at it.
  const insisted = new Set();
  $$("[data-insist]").forEach(b => b.onclick = () => {
    const issue = b.dataset.insist, on = !insisted.has(issue), [check, item] = issue.split(".");
    on ? insisted.add(issue) : insisted.delete(issue);
    writing = true;
    b.setAttribute("aria-pressed", on); b.textContent = on ? "Undo" : "What I sent is correct";
    $$(".sure-note,.upload", b.parentElement).forEach(x => x.remove());
    if (on) {
      b.insertAdjacentHTML("beforebegin", html`<span class="sure-note">A person will check it after you press Send. </span>`);
      b.insertAdjacentHTML("afterend", html`${upload("supporting", "Add anything that helps prove it (optional)")}`);
      files(b.parentElement);
    }
    const place = check === "C" ? `custom:${item}` : item, box = ["D1", "D2", "C"].includes(check) && $(`[data-slot="${place}"]`, form);
    if (box) box.hidden = on;
    problem("text", "", form);
  });
  form.onsubmit = async e => {
    e.preventDefault();
    const changes = c.can_edit ? Object.fromEntries(Object.entries(read(form)).filter(([k, v]) => v !== (c.form[k] || ""))) : {};
    Object.entries(changes).forEach(([k, v]) => problem(k, v ? badFormat(k, v) : "This can't be empty.", form));
    if (form.business_type?.value === "other" && shown(form.business_type_other) && !form.business_type_other.value.trim()) problem("business_type_other", "Tell us which type.", form);
    if (stopAtProblem(form)) return;
    const task = async () => {
      if (!form.text.value.trim() && !Object.keys(changes).length && !insisted.size && !$$("input[type=file]", form).some(i => shown(i) && i.files[0])) throw new Error(c.can_edit ? "Correct a detail, add a file or write a message." : "Write a message or add a file.");
      const arrived = async () => { const now = await api("vendor/case"); return now.status !== c.status || now.messages.length !== c.messages.length; };
      return deliver(`vendor/case/${c.id}/reply`, pack({ text: form.text.value, changes: JSON.stringify(changes), insist: JSON.stringify([...insisted]) }, $("main")), arrived);
    };
    if (await press($(".button", form), "Sending", "Sent", task)) { await pause(700); go("/", true); }
  };
}
