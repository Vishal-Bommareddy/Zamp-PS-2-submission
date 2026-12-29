// Small helpers shared by every screen. No framework.

// ---------- safe HTML ----------
// Everything put into html`...` is escaped, so a vendor can't slip code into our pages.
class Safe { constructor(text) { this.text = text; } toString() { return this.text; } }
const escape = v => String(v).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const part = v => v === null || v === undefined ? "" : Array.isArray(v) ? v.map(part).join("") : v instanceof Safe ? v.text : escape(v);
export const html = (strings, ...values) => new Safe(strings.reduce((out, s, i) => out + part(values[i - 1]) + s));

export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
export const app = $("#app");
export const icon = (name, state = "") => html`<span class="icon ${state}" aria-hidden="true">${name}</span>`;

// ---------- the brand ----------
// Drawn by hand: the first letter holds the sun. Its own group, so the side bar can fold down to it.
export const logo = html`<svg class="logo" viewBox="0 0 88 31" role="img" aria-label="Arka" fill="none" stroke="currentColor" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round">
  <circle cx="12" cy="19" r="9"/><path d="M21 10v18"/><circle class="sun" cx="12" cy="19" r="4.1" stroke="none"/>
  <g class="rest"><path d="M31 10v18M31 19a9 9 0 0 1 8.5-9M48 2.5V28M59 10 48 20.5M52.3 16.6 60 28M85 10v18"/><circle cx="76" cy="19" r="9"/></g></svg>`;
export const setTitle = name => { document.title = name ? `${name} · Arka` : "Arka"; };

// ---------- talking to the server ----------
// `lost` means the answer never came from Arka itself: the connection dropped, or something on the way replied instead.
class ApiError extends Error { constructor(message, status, lost = false) { super(message); this.status = status; this.lost = lost; } }

export async function api(path, body, method, again = true) {
  const form = body instanceof FormData, reading = body === undefined && !method;
  const lost = async text => {
    if (reading && again) { await pause(800); return api(path, body, method, false); }  // asking twice changes nothing
    throw new ApiError(text, 0, true);
  };
  let answer;
  try {
    answer = await fetch("/api/" + path, {
      method: method || (body === undefined ? "GET" : "POST"),
      headers: body === undefined || form ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    });
  } catch { return lost("We can't reach Arka. Check your connection and try again."); }
  const data = await answer.json().catch(() => null);
  if (answer.ok) return data;
  if (answer.status === 401 && path !== "me") signInFirst();
  if (data === null) return lost("We couldn't reach Arka just now. Please try again.");
  const detail = data.detail;
  throw new ApiError(typeof detail === "string" ? detail : "Something in the form isn't right. Please check it.", answer.status);
}

// Something with files takes longest, so it's the likeliest to be cut off. Try once more by itself, but first
// look whether it did arrive, so nothing is ever sent twice.
export async function deliver(path, data, arrived) {
  for (let first = true; ; first = false) {
    try { return await api(path, data); }
    catch (error) {
      if (!error.lost) throw error;
      await pause(1500);
      if (await arrived().catch(() => false)) return true;
      if (!first) throw new ApiError("We couldn't send it. Nothing was lost, please press Send again.");
    }
  }
}

// ---------- moving between screens ----------
let routes = [], timers = [];
export const setRoutes = list => { routes = list; };
export function every(ms, task) { timers.push(setInterval(task, ms)); }

export function go(path, replace = false) {
  history[replace ? "replaceState" : "pushState"]({}, "", path);
  show();
}

// Someone who opens a link to a case but isn't signed in still ends up at that case.
let wanted = "/";
export function signInFirst() { if (location.pathname !== "/sign-in") wanted = location.pathname; go("/sign-in", true); }
export function arrive() { const to = wanted; wanted = "/"; go(to); }

let visit = 0;
export async function show() {
  timers.forEach(clearInterval); timers = [];
  const mine = ++visit;
  for (const [pattern, page] of routes) {
    const match = location.pathname.match(pattern);
    if (!match) continue;
    try {
      await page(...match.slice(1));
      const place = location.hash && document.getElementById(location.hash.slice(1));  // a link to one run in a log
      if (mine === visit) place ? place.scrollIntoView({ block: "center" }) : window.scrollTo(0, 0);
    }
    catch (error) { if (mine === visit) failed(error); }
    return;
  }
  go("/", true);
}

// A slow page must not draw over the one the user has moved on to.
export function stillHere() { const mine = visit; return () => mine === visit; }

function failed(error) {
  if (error.status === 401) return;
  const text = error.status === 404 ? "This page doesn't exist, or you can't open it." : error.message;
  $("aside")?.remove();
  const place = $("main") || app;
  place.innerHTML = html`<div class="lonely"><h1>${error.status === 404 ? "Nothing here" : "That didn't work"}</h1><p>${text}</p>
    <p><a href="/" data-link>Go to the start</a></p></div>`;
  if (!error.status) console.error(error);
}

addEventListener("popstate", show);
document.addEventListener("click", event => {
  const link = event.target.closest("a[data-link]");
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.button) return;
  event.preventDefault();
  go(link.getAttribute("href"));
});

// ---------- forms ----------
export const field = (name, label, { value = "", type = "text", hint = "", rows, extra = "", note = "" } = {}) => html`
  <label class="field" data-field="${name}"><span>${label}</span>${rows
    ? html`<textarea name="${name}" rows="${rows}" placeholder="${hint}">${value}</textarea>`
    : html`<input name="${name}" type="${type}" value="${value}" placeholder="${hint}" autocomplete="${extra || "off"}">`}${note ? html`<small class="from">${note}</small>` : ""}</label>`;

export const select = (name, label, options, value = "") => html`
  <label class="field" data-field="${name}"><span>${label}</span><select name="${name}">
    <option value="">Choose one</option>${options.map(([v, text]) => html`<option value="${v}" ${v === value ? "selected" : ""}>${text}</option>`)}</select></label>`;

export function problem(name, text, root = document) {
  const box = $(`[data-field="${name}"]`, root);
  if (!box) return;
  $(".problem", box)?.remove();
  if (!text) { delete box.dataset.problem; return; }
  box.dataset.problem = "";
  box.insertAdjacentHTML("beforeend", html`<p class="problem" role="alert">${text}</p>`);
}

document.addEventListener("input", event => {
  const box = event.target.closest("[data-problem]");
  if (box) { delete box.dataset.problem; $(".problem", box)?.remove(); }
});

// Button feedback: working, then done or back to normal with the reason.
export async function press(button, working, done, task) {
  const before = button.innerHTML;
  const note = button.parentElement.querySelector(".form-problem");
  note?.remove();
  button.disabled = true;
  button.innerHTML = html`<span class="spin"></span>${working}`;
  try {
    const result = await task();
    if (done) { button.classList.add("done"); button.innerHTML = html`${icon("check")}${done}`; }
    return result ?? true;
  } catch (error) {
    button.disabled = false; button.innerHTML = before;
    button.insertAdjacentHTML("beforebegin", html`<p class="problem form-problem" role="alert">${error.message}</p>`);
    return null;
  }
}

export const pause = ms => new Promise(done => setTimeout(done, ms));

// ---------- words ----------
export function when(stamp) {
  const date = new Date(stamp), now = new Date();
  const days = Math.round((new Date(now.toDateString()) - new Date(date.toDateString())) / 864e5);
  const time = date.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", hour12: false });
  if (days === 0) return time;
  if (days === 1) return `Yesterday, ${time}`;
  return `${date.toLocaleDateString("en-IN", { day: "numeric", month: "short" })}, ${time}`;
}
export const lowerFirst = t => /^.[A-Z]/.test(t) ? t : t.charAt(0).toLowerCase() + t.slice(1);  // keeps "LED lights"
export const count = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
export const person = uid => uid === "agent" ? "Arka" : uid;  // who decided
export const RESULT = { checking: "Checking", retrying: "Checking", waiting: "Waiting on vendor", review: "Needs you",
  approved: "Approved", rejected: "Rejected", closed: "Closed" };
