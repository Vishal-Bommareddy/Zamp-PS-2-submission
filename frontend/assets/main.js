// Sign-in, and which screen belongs to which address and role.
import { $, $$, api, app, field, go, html, logo, press, setRoutes, setTitle, show, stillHere } from "./lib.js";
import * as staff from "./staff.js";
import * as admin from "./admin.js";
import * as vendor from "./vendor.js";

export let me = null;

export async function signOut() {
  await api("sign-out", {}).catch(() => {});
  me = null; go("/sign-in");
}

const alone = content => { app.innerHTML = html`<main class="door"><p class="brand">${logo}</p>${content}</main>`; };
// The sign-in page is the front door, so it introduces the product too.
const welcome = content => { app.innerHTML = html`<main class="welcome"><div class="poster">${logo}<p>Vendor onboarding</p></div><div class="door">${content}</div></main>`; };

async function signIn() {
  setTitle("Sign in");
  const here = stillHere(), demo = await api("demo").catch(() => ({ on: false }));
  if (!here()) return;
  // Someone who was sent the link has no account, so the way in comes first.
  welcome(html`${demo.on ? html`<h1>Try the demo</h1><div class="try"><button type="button" class="button" data-try="approver">Try as approver</button><button type="button" class="button second" data-try="vendor">Try as vendor</button></div><h2>Or sign in</h2>` : html`<h1>Sign in</h1>`}<form class="panel" novalidate>${field("uid", "User ID", { extra: "username" })}${field("password", "Password", { type: "password", extra: "current-password" })}
    <button class="button ${demo.on ? "second" : ""} fit">Sign in</button></form>`);
  const form = $("form"); if (!demo.on) form.uid.focus();
  $$("[data-try]").forEach(b => b.onclick = async () => {
    const user = await press(b, "Opening", "", () => api("demo", { role: b.dataset.try }));
    if (user) { me = user; go("/"); }
  });
  form.onsubmit = async e => {
    e.preventDefault();
    const user = await press($(".button", form), "Signing in", "", () => api("sign-in", { uid: form.uid.value, password: form.password.value }));
    if (user) { me = user; go(user.must_change ? "/password" : "/"); }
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
    if (ok) go("/");
  };
}

// Every page except sign-in needs an account with the right role. The server checks this again.
const only = (roles, page) => async (...parts) => {
  if (!me) try { me = await api("me"); } catch { return go("/sign-in", true); }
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
  [/^\/vendors\/(waiting|approved|all)$/, only(team, view => staff.list(view))],
  [/^\/compare$/, only(team, () => staff.compare())],
  [/^\/people$/, only(team, () => admin.people())],
  [/^\/setup$/, only(["admin"], () => admin.setup())],
]);
show();
