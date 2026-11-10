// The timeline's tooltip (spec section 15): title, period and result of a bar or milestone. It shows at once on
// hover and follows the pointer, on keyboard focus (under the element) and on click (under the element, stays
// until a click elsewhere, Escape or leaving the page). One tooltip element per page, wired by delegation on the
// chart, so redraws never add listeners. The texts are data: textContent only. The element is aria-hidden: the
// target's aria-label carries the same text (`title. period. result`).
import { el } from "../el.js";

const GAP = 14;   // px between the pointer / element and the tooltip
const EDGE = 8;   // px kept free at the viewport edge

// Mark `target` as having a tooltip with these parts {title, period, result}; sets the accessible name too.
export function setTip(target, tip, label) {
  target.dataset.tipTitle = tip.title;
  target.dataset.tipPeriod = tip.period;
  target.dataset.tipResult = tip.result || "";
  target.setAttribute("aria-label", label);
}

// Wire the tooltip for every [data-tip-title] inside `root`. Returns { hide, destroy }.
export function ganttTip(root) {
  const tip = el("div", "tl-tip");
  tip.setAttribute("aria-hidden", "true");
  tip.hidden = true;
  document.body.append(tip);
  let owner = null;
  let how = null;  // "hover" | "focus" | "click"

  const targetOf = (node) => {
    const t = node && node.closest ? node.closest("[data-tip-title]") : null;
    return t && root.contains(t) ? t : null;
  };

  function fill(target) {
    const parts = [el("b", "tl-tip-title", target.dataset.tipTitle), el("span", "tl-tip-period", target.dataset.tipPeriod)];
    if (target.dataset.tipResult) parts.push(el("span", "tl-tip-result", target.dataset.tipResult));
    tip.replaceChildren(...parts);
  }

  function placeAt(x, y, above) {
    const vw = document.documentElement.clientWidth, vh = document.documentElement.clientHeight;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    const left = Math.max(EDGE, Math.min(vw - w - EDGE, x + GAP));
    const below = y + GAP;
    const top = below + h + EDGE <= vh ? below : Math.max(EDGE, (above ?? y) - GAP - h);
    tip.style.left = left + "px";
    tip.style.top = top + "px";
  }

  function placeUnder(target) {
    const r = target.getBoundingClientRect();
    placeAt(r.left - GAP, r.bottom - GAP / 2, r.top);
  }

  function show(target, mode, x, y) {
    if (owner !== target) fill(target);
    owner = target;
    how = mode;
    tip.hidden = false;
    if (mode === "hover") placeAt(x, y);
    else placeUnder(target);
  }

  function hide() {
    owner = null;
    how = null;
    tip.hidden = true;
  }

  const onMove = (ev) => {
    if (ev.pointerType === "touch") return;
    const t = targetOf(ev.target);
    if (t) {
      if (how === "click" && owner === t) return;  // a clicked tip stays where it is
      show(t, "hover", ev.clientX, ev.clientY);
    } else if (how === "hover") hide();
  };
  const onLeave = () => { if (how === "hover") hide(); };
  const onFocus = (ev) => { const t = targetOf(ev.target); if (t) show(t, "focus"); };
  const onBlur = (ev) => { if (owner && ev.target === owner && how !== "click") hide(); };
  const onClick = (ev) => { const t = targetOf(ev.target); if (t) show(t, "click"); };
  // a click anywhere else, Escape or a scroll (except the one Tab causes for the focused element) hides it
  const onDocClick = (ev) => { if (owner && !targetOf(ev.target)) hide(); };
  const onKey = (ev) => { if (ev.key === "Escape") hide(); };
  const onScroll = () => {
    if (!owner) return;
    const r = owner.getBoundingClientRect();
    const inView = r.bottom > 0 && r.top < document.documentElement.clientHeight && r.right > 0 && r.left < document.documentElement.clientWidth;
    // a tip opened by focus or click follows its element (Tab and click both scroll it into view); a hover tip goes
    if (how !== "hover" && owner === document.activeElement && inView) placeUnder(owner);
    else hide();
  };
  const onResize = () => hide();

  root.addEventListener("pointermove", onMove);
  root.addEventListener("pointerleave", onLeave);
  root.addEventListener("focusin", onFocus);
  root.addEventListener("focusout", onBlur);
  root.addEventListener("click", onClick);
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", onKey);
  document.addEventListener("scroll", onScroll, true);
  window.addEventListener("resize", onResize);

  // After a redraw the element under the tip may be new: keep the tip on the element with the same code.
  function rebind() {
    if (!owner) return;
    const code = owner.dataset.code;
    const kind = owner.classList.contains("tl-ms") ? ".tl-ms" : ".tl-bar";
    const again = code ? root.querySelector(`${kind}[data-code="${CSS.escape(code)}"]`) : null;
    if (!again) { hide(); return; }
    owner = again;
    fill(again);
    if (how !== "hover") placeUnder(again);
  }

  function destroy() {
    hide();
    root.removeEventListener("pointermove", onMove);
    root.removeEventListener("pointerleave", onLeave);
    root.removeEventListener("focusin", onFocus);
    root.removeEventListener("focusout", onBlur);
    root.removeEventListener("click", onClick);
    document.removeEventListener("click", onDocClick);
    document.removeEventListener("keydown", onKey);
    document.removeEventListener("scroll", onScroll, true);
    window.removeEventListener("resize", onResize);
    tip.remove();
  }

  return { hide, rebind, destroy, element: tip };
}
