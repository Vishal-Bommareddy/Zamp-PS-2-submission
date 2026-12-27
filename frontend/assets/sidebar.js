// The side bar that folds into a slim rail, and the profile menu.
import { $, app, html, icon, logo } from "./lib.js";
import { me, signOut } from "./main.js";

const KEY = "sidebar", small = matchMedia("(max-width:820px)"), calm = matchMedia("(prefers-reduced-motion:reduce)");
const EASE = "cubic-bezier(.2,.8,.2,1)", TIME = 300;

const saved = () => { try { return localStorage.getItem(KEY) === "rail" ? "rail" : "full"; } catch { return "full"; } };
const remember = state => { try { localStorage.setItem(KEY, state); } catch { /* private window */ } };

export const item = (href, name, label, { count = "", current = false } = {}) => html`
  <a class="item" href="${href}" data-link title="${label}" ${current ? html`aria-current="page"` : ""}><span class="slot">${icon(name)}</span><span class="text">${label}</span><span class="count">${count}</span></a>`;

// ---------- profile ----------
export const ROLE = { vendor: "Vendor", approver: "Approver", admin: "Admin" };
const profile = () => html`
  <button type="button" class="profile" popovertarget="account" aria-label="Your account, ${me.uid}" title="${me.uid}">
    <span class="slot"><span class="face">${me.uid[0].toUpperCase()}</span></span><span class="text"><strong>${me.uid}</strong>${me.uid === ROLE[me.role].toLowerCase() ? "" : html`<small>${ROLE[me.role]}</small>`}</span></button>
  <div id="account" popover role="menu" aria-label="Your account">
    ${me.demo ? "" : html`<a role="menuitem" href="/password" data-link>${icon("key")}Change password</a>`}
    <button type="button" role="menuitem" class="leave">${icon("logout")}Sign out</button></div>`;

function wireProfile() {
  const button = $(".profile"), menu = $("#account");
  $(".leave", menu).onclick = signOut;
  menu.addEventListener("beforetoggle", e => {
    if (e.newState !== "open") return;
    // Open upward beside the rail, or downward from a button at the top of the page.
    const b = button.getBoundingClientRect(), up = b.top > innerHeight / 2, right = b.left > innerWidth / 2;
    Object.assign(menu.style, { top: up ? "auto" : `${b.bottom + 8}px`, bottom: up ? `${innerHeight - b.top + 8}px` : "auto",
      left: right ? "auto" : `${Math.max(12, b.left)}px`, right: right ? `${document.documentElement.clientWidth - b.right}px` : "auto",
      transformOrigin: `${up ? "bottom" : "top"} ${right ? "right" : "left"}` });
  });
  menu.addEventListener("toggle", e => { if (e.newState === "open") $("[role=menuitem]", menu).focus({ focusVisible: false }); });
  menu.addEventListener("keydown", e => {
    if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
    e.preventDefault();
    const items = [...menu.children], step = e.key === "ArrowDown" ? 1 : -1;
    items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus();
  });
}

// ---------- folding ----------
const toggleButton = () => html`<button type="button" class="slot fold" data-fold>${icon("left_panel_close")}</button>`;

function label(frame) {
  const open = small.matches ? frame.dataset.menu === "open" : frame.dataset.nav === "full", button = $("[data-fold]", frame);
  button.setAttribute("aria-expanded", open);
  button.setAttribute("aria-label", open ? "Collapse menu" : "Expand menu");
  button.title = small.matches ? "" : `${open ? "Collapse" : "Expand"} menu (Ctrl+B)`;
  $(".icon", button).textContent = small.matches ? (open ? "close" : "menu") : open ? "left_panel_close" : "left_panel_open";
}

function fold() {
  const frame = $(".app"); if (!frame) return;
  if (small.matches) {
    frame.dataset.menu = frame.dataset.menu === "open" ? "" : "open";
    return label(frame);
  }
  // The page takes its new shape at once and then slides into place, so text never
  // re-wraps while it moves. Measuring first keeps it smooth if pressed again midway.
  const moving = [$("main", frame), $("aside", frame)].filter(Boolean), from = moving.map(m => m.getBoundingClientRect().left);
  moving.forEach(m => m.getAnimations().forEach(a => a.cancel()));
  frame.dataset.nav = frame.dataset.nav === "rail" ? "full" : "rail";
  remember(frame.dataset.nav); label(frame);
  if (calm.matches) return;
  moving.forEach((m, i) => {
    const by = from[i] - m.getBoundingClientRect().left;
    if (Math.abs(by) > 1) m.animate([{ transform: `translateX(${by}px)` }, { transform: "none" }], { duration: TIME, easing: EASE });
  });
}

// The frame around every page once you're signed in.
export function shell(links, content, { side = "", label: about = "Menu", kind = "" } = {}) {
  app.innerHTML = html`<div class="app ${side ? "with-aside" : ""}" data-nav="${saved()}"><nav class="side" aria-label="${about}"><div class="rail">
      <div class="top"><a class="brand" href="/" data-link>${logo}</a>${toggleButton()}</div>
      <div class="menu"><div class="links">${links}</div></div>${profile()}</div></nav>
    <main class="${kind}">${content}</main>${side ? html`<aside>${side}</aside>` : ""}</div>`;
  const frame = $(".app");
  $("[data-fold]", frame).onclick = fold;
  label(frame); wireProfile();
}
small.addEventListener("change", () => { const frame = $(".app"); if (frame) { frame.dataset.menu = ""; label(frame); } });
// The outline that shows where you are is for people using the keyboard, not after a click.
addEventListener("pointerdown", () => { document.documentElement.dataset.mouse = ""; }, true);
addEventListener("keydown", e => { if (["Tab", "ArrowDown", "ArrowUp"].includes(e.key)) delete document.documentElement.dataset.mouse; }, true);
addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b" && $(".app")) { e.preventDefault(); fold(); } });
