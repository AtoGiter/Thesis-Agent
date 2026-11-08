// Tooltips for symbols: the word appears after TIP_DELAY_MS of hover, at once on keyboard focus, after a long
// press on touch. Leaving, pressing, scrolling or Escape hides it. One shared tooltip element serves every symbol.
import { pageLang } from "./words.js";

export const TIP_DELAY_MS = 500;
export const LONG_PRESS_MS = 500;

let tipEl = null;
let timer = null;
let owner = null;

function shared() {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "panel-tip";
    tipEl.setAttribute("role", "tooltip");
    document.body.append(tipEl);
  }
  return tipEl;
}

function wordOf(target) {
  return target.dataset["tip" + (pageLang() === "de" ? "De" : "En")] || "";
}

function token(name, fallback) {
  const v = parseFloat(getComputedStyle(document.documentElement).getPropertyValue(name));
  return Number.isFinite(v) ? v : fallback;
}

// Below the symbol by default, above it when there is no room; always inside the viewport, never over the symbol.
function place(target, tip) {
  const gap = token("--panel-tip-gap", 10), edge = token("--panel-tip-edge", 8);
  const r = target.getBoundingClientRect();
  const w = tip.offsetWidth, h = tip.offsetHeight;
  const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
  const left = Math.max(edge, Math.min(vw - w - edge, r.left + r.width / 2 - w / 2));
  const below = r.bottom + gap;
  const top = below + h + edge <= vh ? below : Math.max(edge, r.top - gap - h);
  tip.style.left = left + "px";
  tip.style.top = top + "px";
}

function show(target) {
  const word = wordOf(target);
  if (!word) return;
  const tip = shared();
  tip.classList.remove("show");
  tip.textContent = word;
  owner = target;
  place(target, tip);
  void tip.offsetWidth;  // restart the fade
  tip.classList.add("show");
}

export function hideTip() {
  clearTimeout(timer);
  timer = null;
  owner = null;
  if (tipEl) tipEl.classList.remove("show");
}

function later(target, ms) {
  hideTip();
  timer = setTimeout(() => { timer = null; show(target); }, ms);
}

// Make `target` show {en, de} and carry the same words as its accessible name.
export function attachTip(target, words) {
  target.dataset.tipEn = words.en;
  target.dataset.tipDe = words.de;
  target.setAttribute("aria-label", wordOf(target));
  target.addEventListener("pointerenter", (ev) => { if (ev.pointerType !== "touch") later(target, TIP_DELAY_MS); });
  target.addEventListener("pointerleave", () => { if (owner === target || timer) hideTip(); });
  target.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "touch") later(target, LONG_PRESS_MS); else hideTip();
  });
  target.addEventListener("pointerup", (ev) => { if (ev.pointerType === "touch") hideTip(); });
  target.addEventListener("pointercancel", hideTip);
  target.addEventListener("contextmenu", (ev) => { if (timer || owner === target) ev.preventDefault(); });
  target.addEventListener("focus", () => {
    let visible = true;
    try { visible = target.matches(":focus-visible"); } catch { /* old browser: show anyway */ }
    if (visible) { hideTip(); show(target); }
  });
  target.addEventListener("blur", hideTip);
  return target;
}

// After the page language changes: refresh every accessible name from the stored words.
export function retitleTips(root = document) {
  root.querySelectorAll("[data-tip-en]").forEach((t) => t.setAttribute("aria-label", wordOf(t)));
}

document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hideTip(); });
document.addEventListener("scroll", hideTip, true);
