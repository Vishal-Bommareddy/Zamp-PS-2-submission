// For people trying Arka: their sign-in details, and what happens to their copy when they leave.
import { $, api, go, html, pause, press, setTitle, stillHere } from "./lib.js";
import { endSession, me, setMe } from "./main.js";
import { frame } from "./staff.js";
import { page } from "./vendor.js";

const details = d => html`<dl><dt>User ID</dt><dd>${d.uid}</dd><dt>Password</dt><dd class="code">${d.password}</dd></dl>
  <button type="button" class="plain" data-copy="User ID: ${d.uid}\nPassword: ${d.password}">Copy both</button>`;
function wireCopy(root) {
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
  $("main").innerHTML = html`<div class="split"><div><h1>Your sign-in details</h1><p class="after">Use these to come back from any browser.${d.named || me.role !== "vendor" ? "" : " Your user ID changes to your business name when you send your application."}</p>
    <section><h2>${d.kept ? "Your copy is kept" : "Your copy is temporary"}</h2><p>${d.kept ? "Everything in it stays, for you and the vendors you made." : "Everything in it is deleted a day after you last used it, unless you keep it."}</p>
      ${d.kept ? "" : html`<button type="button" class="plain" data-keep>Keep my copy</button>`}</section></div>
    <div class="panel secret narrow own-details">${details(d)}</div></div>`;
  wireCopy($("main"));
  const keep = $("[data-keep]");
  if (keep) keep.onclick = async () => { if (await press(keep, "Keeping", "", () => api("account/keep", {})) && here()) account(); };
}

// Someone trying Arka alone is both the vendor and the approver, so the demo notice lets them change sides.
// Only after pressing Try: whoever signs in with a user ID and password came as that one person.
const BACK = "vendor-side", TRYING = "trying";
export const cameByTry = yes => yes ? localStorage.setItem(TRYING, "1") : localStorage.removeItem(TRYING);
const bothSides = () => me.demo && localStorage.getItem(TRYING);
export function demoNotice(c) {
  const mine = me.demo && me.role === "vendor", sides = mine && bothSides(), d = c.demo, unknown = d && !d.known;
  if (!sides && !unknown && !d?.fix) return "";
  return html`<div class="notice"><p><strong>This is a demo.</strong>${unknown ? ` Only the sample vendors are in its registry.${mine ? "" : " Pick one in the form to see a full run."}` : ""}</p>
    <p class="links">${unknown && mine ? html`<button type="button" class="link" data-another>Start again with a sample vendor</button>` : ""}
      ${d?.fix ? html`<button type="button" class="link" data-fix>${d.fix.label}</button>` : ""}
      ${sides ? html`<button type="button" class="link" data-side="approver" data-case="${c.id}">See what the approver sees</button>` : ""}</p></div>`;
}
export const wayBack = () => {
  const uid = bothSides() && me.role === "approver" && sessionStorage.getItem(BACK);
  return uid ? html`<p class="notice"><strong>This is a demo.</strong> You're the approver now. <button type="button" class="link" data-side="vendor">Go back to ${uid}</button></p>` : "";
};
addEventListener("click", async e => {
  if (e.target.closest?.("[data-another]")) return leaving("new");
  const b = e.target.closest?.("[data-side]"); if (!b || b.disabled) return;
  const watch = b.dataset.side === "approver", uid = watch ? me.uid : sessionStorage.getItem(BACK);
  b.disabled = true;
  try {
    const user = await api("demo", watch ? { role: "approver" } : { role: "vendor", back: uid });
    watch ? sessionStorage.setItem(BACK, uid) : sessionStorage.removeItem(BACK);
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
  const [title, text, main, other] = !out ? ["Start as a new vendor", `${d.uid} stays in your copy of Arka. To come back to it, sign in with these details.`, "Start as a new vendor", "Delete this one and start again"]
    : [d.kept ? "Before you sign out" : vendor ? `Keep ${d.uid}?` : "Keep your changes?",
      d.kept ? "Your copy of Arka is kept. Sign in again with these details, from any device." : "Keep them and you can sign in again with these details, from any device. Otherwise your copy of Arka is deleted a day after you last used it.",
      d.kept ? "Sign out" : "Keep and sign out", vendor ? "Delete it and sign out" : "Reset the sample cases and sign out"];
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
