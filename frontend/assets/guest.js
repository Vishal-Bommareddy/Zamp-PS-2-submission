// For people trying Arka: their sign-in details, and what happens to their copy when they leave.
import { $, api, go, html, pause, press, setTitle, stillHere } from "./lib.js";
import { endSession, me, setMe } from "./main.js";
import { frame } from "./staff.js";
import { page } from "./vendor.js";

export const details = d => html`<dl><dt>User ID</dt><dd>${d.uid}</dd><dt>Password</dt><dd class="code">${d.password}</dd></dl>
  <button type="button" class="plain" data-copy="User ID: ${d.uid}\nPassword: ${d.password}">Copy both</button>`;
export function wireCopy(root) {
  const b = $("[data-copy]", root);
  b.onclick = async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = "Copied"; } catch { b.textContent = "Select and copy them instead"; }
    await pause(1600); b.textContent = "Copy both";
  };
}

export async function account() {
  setTitle("Sign-in details");
  let here;
  if (me.role === "vendor") { here = stillHere(); page("", "account"); } else here = await frame("account", "");
  const d = await api("account");
  if (!here()) return;
  $("main").innerHTML = html`<div class="split"><div><h1>Your sign-in details</h1><p class="after">These work in any browser.${d.named || me.role !== "vendor" ? "" : " Once you apply, your user ID becomes your business name."}</p>
    <section><h2>Your demo data</h2><p>${d.kept ? "Kept. It won't be deleted." : "Deleted a day after you last use it."}</p>
      ${d.kept ? "" : html`<button type="button" class="plain" data-keep>Keep it</button>`}</section></div>
    <div class="panel secret narrow own-details">${details(d)}</div></div>`;
  wireCopy($("main"));
  const keep = $("[data-keep]");
  if (keep) keep.onclick = async () => { if (await press(keep, "Keeping", "", () => api("account/keep", {})) && here()) account(); };
}

// Someone trying Arka alone is both the vendor and the approver, so the demo notice lets them change sides.
// Only after pressing Try: whoever signs in with a user ID and password came as that one person.
const TRYING = "trying";
export const cameByTry = yes => yes ? localStorage.setItem(TRYING, "1") : localStorage.removeItem(TRYING);
const bothSides = () => me.demo && localStorage.getItem(TRYING);
export function demoNotice(c) {
  const mine = me.demo && me.role === "vendor", sides = mine && bothSides(), d = c.demo, unknown = d && !d.known;
  if (!sides && !unknown && !d?.fix) return "";
  return html`<div class="notice"><p><strong>This is a demo.</strong>${unknown ? ` Only the sample vendors can be looked up.${mine ? "" : " Use one of those to see a full check."}` : ""}</p>
    <p class="links">${unknown && mine ? html`<button type="button" class="link" data-another>Start again with a sample vendor</button>` : ""}
      ${d?.fix ? html`<button type="button" class="link" data-fix>${d.fix.label}</button>` : ""}
      ${sides ? html`<button type="button" class="link" data-side="approver" data-case="${c.id}">See what the approver sees</button>` : ""}</p></div>`;
}
// A vendor this visitor made, seen from the approver's side.
export const wayBack = c => me.role === "approver" && c.other_side && bothSides()
  ? html`<p class="notice"><strong>This is a demo.</strong> <button type="button" class="link" data-side="vendor" data-uid="${c.other_side}">See what ${c.form.business_name || c.other_side} sees</button></p>` : "";
addEventListener("click", async e => {
  if (e.target.closest?.("[data-another]")) return leaving("new");
  const b = e.target.closest?.("[data-side]"); if (!b || b.disabled) return;
  const watch = b.dataset.side === "approver";
  b.disabled = true;
  try {
    const user = await api("demo", watch ? { role: "approver" } : { role: "vendor", back: b.dataset.uid });
    setMe(user); go(watch ? `/case/${b.dataset.case}/live` : "/");
  } catch (error) { b.textContent = error.message; }
});

// Signing out, or starting as another vendor: say what stays and what goes, before anything happens.
export async function leaving(to) {
  const vendor = me.role === "vendor", out = to === "out";
  const next = async () => {
    if (out) return endSession();
    setMe(await api("demo", { role: "vendor" })); cameByTry(true); go("/");
  };
  let d;
  try {
    if (vendor && !await api("vendor/case")) return out ? endSession() : go("/");  // nothing was sent, so nothing to keep
    d = await api("account");
  } catch { return endSession(); }
  const [title, text, main, other] = !out ? ["Start as a new vendor", `You'll need these to get back to ${d.uid}.`, "Start as a new vendor", "Delete this one and start again"]
    : [d.kept ? "Before you sign out" : vendor ? `Keep ${d.uid}?` : "Keep your changes?",
      d.kept ? "You'll need these to sign in again." : `You'll need these to sign in again. ${vendor ? "If you don't keep it, it's deleted after a day." : "If you don't keep them, they're deleted after a day. Resetting puts the sample cases back as they were."}`,
      d.kept ? "Sign out" : "Keep and sign out", vendor ? "Delete it and sign out" : "Reset and sign out"];
  const box = document.createElement("dialog");
  box.className = "small-box"; box.setAttribute("aria-labelledby", "leaving");
  box.innerHTML = html`<h2 id="leaving">${title}</h2><p>${text}</p>
    <div class="panel secret">${details(d)}</div>
    <div class="acts"><button type="button" class="button" data-go>${main}</button></div>
    <div class="acts"><button type="button" class="plain" data-other>${other}</button></div>
    <button type="button" class="link" data-stay>Stay here</button>`;
  const leave = async () => { box.close(); await next(); };
  $("[data-go]", box).onclick = async e => {
    if (!out || d.kept) return leave();
    if (await press(e.currentTarget, "Keeping", "Kept", () => api("account/keep", {}))) { await pause(500); await leave(); }
  };
  $("[data-other]", box).onclick = async e => {
    const b = e.currentTarget;
    if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = vendor ? "Yes, delete it for good" : "Yes, undo my decisions on them"; b.classList.add("danger"); return; }
    if (await press(b, vendor ? "Deleting" : "Resetting", vendor ? "Deleted" : "Reset", () => vendor ? api("vendor/account", undefined, "DELETE") : api("samples/reset", {}))) { await pause(600); await leave(); }
  };
  $("[data-stay]", box).onclick = () => box.close();
  box.onclick = e => { if (e.target === box) box.close(); };
  box.onclose = () => box.remove();
  document.body.append(box); box.showModal(); wireCopy(box);
}
