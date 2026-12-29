// Sign-in, and which screen belongs to which address and role.
import { $, $$, arrive, signInFirst, api, app, field, go, html, logo, press, setRoutes, setTitle, show, stillHere } from "./lib.js";
import * as staff from "./staff.js";
import * as admin from "./admin.js";
import * as vendor from "./vendor.js";
import * as guest from "./guest.js";

export let me = null;

export const setMe = user => { me = user; };
export async function signOut() {
  if (me?.demo) return guest.leaving("out");  // their way back is worth seeing first
  await endSession();
}
export async function endSession() {
  await api("sign-out", {}).catch(() => {});
  vendor.forgetDraft(); me = null; go("/sign-in");
}

const alone = content => { app.innerHTML = html`<main class="door"><p class="brand">${logo}</p>${content}</main>`; };
// The sign-in page is the front door, so it introduces the product too.
const welcome = content => { app.innerHTML = html`<main class="welcome"><div class="poster">${logo}<p>Vendor onboarding</p></div><div class="door">${content}</div></main>`; };

async function signIn() {
  setTitle("Sign in");
  const here = stillHere(), demo = await api("demo").catch(() => ({ on: false }));
  if (!here()) return;
  // Someone who was sent the link has no account, so the way in comes first.
  welcome(html`${demo.on ? html`<h1>Try the demo</h1><p class="does">Arka checks a new vendor's documents, GSTIN and bank account, and asks them to fix what's wrong.</p><div class="try"><button type="button" class="button" data-try="approver">Try as approver</button><button type="button" class="button second" data-try="vendor">Try as vendor</button></div>${demo.back?.length ? html`<p class="back">${demo.back.map(uid => html`<button type="button" class="link" data-back="${uid}">Go back to ${uid}</button>`)}</p>` : ""}<h2>Or sign in</h2>` : html`<h1>Sign in</h1>`}<form class="panel" novalidate>${field("uid", "User ID", { extra: "username" })}${field("password", "Password", { type: "password", extra: "current-password" })}
    <button class="button ${demo.on ? "second" : ""} fit">Sign in</button></form>`);
  const form = $("form"); if (!demo.on) form.uid.focus();
  $$("[data-try],[data-back]").forEach(b => b.onclick = async () => {
    const user = await press(b, "Opening", "", () => api("demo", { role: b.dataset.try || "vendor", back: b.dataset.back || "" }));
    if (user) { me = user; guest.cameByTry(true); arrive(); }
  });
  form.onsubmit = async e => {
    e.preventDefault();
    const user = await press($(".button", form), "Signing in", "", () => api("sign-in", { uid: form.uid.value, password: form.password.value }));
    if (user) { me = user; guest.cameByTry(false); user.must_change ? go("/password") : arrive(); }
  };
}

async function password() {
  setTitle("Change password");
  alone(html`<h1>${me.must_change ? "Choose your own password" : "Change your password"}</h1><form class="panel" novalidate>
    ${field("current", me.must_change ? "The password you were sent" : "Current password", { type: "password", extra: "current-password" })}
    ${field("fresh", "New password", { type: "password", hint: "At least 10 characters", extra: "new-password" })}
    <button class="button fit">Save password</button></form>${me.must_change ? "" : html`<p class="small"><a href="/" data-link>Go back</a></p>`}`);
  const form = $("form");
  form.onsubmit = async e => {
    e.preventDefault();
    const fresh = form.fresh.value;
    const ok = await press($(".button"), "Saving", "", async () => {
      await api("password", { current: form.current.value, new: fresh });
      me = await api("sign-in", { uid: me.uid, password: fresh });
    });
    if (ok) arrive();
  };
}

// Every page except sign-in needs an account with the right role. The server checks this again.
const only = (roles, page) => async (...parts) => {
  if (!me) try { me = await api("me"); } catch { return signInFirst(); }
  if (me.must_change && location.pathname !== "/password") return go("/password", true);
  if (!roles.includes(me.role)) return go("/", true);
  return page(...parts);
};
const everyone = ["vendor", "approver", "admin"], team = ["approver", "admin"];

setRoutes([
  [/^\/sign-in$/, signIn],
  [/^\/password$/, only(everyone, password)],
  [/^\/$/, only(everyone, () => me.role === "vendor" ? vendor.home() : staff.home())],
  [/^\/case\/(\d+)$/, only(team, id => staff.show(id))],
  [/^\/case\/(\d+)\/live$/, only(team, id => staff.live(id))],
  [/^\/dashboard$/, only(team, () => staff.dashboard())],
  [/^\/vendors\/(waiting|approved|finished)$/, only(team, view => staff.list(view))],
  [/^\/compare$/, only(team, () => staff.compare())],
  [/^\/account$/, only(["vendor", "approver"], () => me.demo ? guest.account() : go("/", true))],
  [/^\/people$/, only(team, () => admin.people())],
  [/^\/setup$/, only(["admin"], () => admin.setup())],
]);
show();
