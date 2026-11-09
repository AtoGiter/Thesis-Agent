// A gauge widget (approved dashboard mockup): a 270-degree arc in the accent colour on a graphite track, eleven
// ticks, a thin needle, the number with its unit mark beside it (accent), the fraction in small print, the scale
// end marks (scale_min / scale_max) and a target mark when a target is set. Built with createElementNS only.
// Zero-safe: a null value draws an empty arc and a dash; an empty or reversed scale never divides by zero.
// The count-up runs only when motion is allowed (prefers-reduced-motion respected).
import { pageLang } from "./words.js";
import { DASH, card, fmt, isNum, reason, title, unitMark, unitSpoken, word } from "./widget.js";

const NS = "http://www.w3.org/2000/svg";
const C = 60;           // centre of the 120 x 120 drawing
const R = 46;           // arc radius
const SWEEP = 270;      // degrees, from -135 (scale_min) to +135 (scale_max)
const LEN = Math.PI * R * (SWEEP / 180);
const COUNT_MS = 700;
const NUM_MAX = 72;     // widths (drawing units) the big number and the small print may take
const FRAC_MAX = 84;
const EM = 0.62;        // a generous average glyph width, in em, for the shrink-to-fit estimate
const FS = { num: 17, unit: 9, frac: 7.5 };  // the nominal sizes of tokens.css --panel-dash-{num,unit,frac}-fs

// Shrink a text to fit: scales its font (panel.css multiplies the token sizes by --panel-dash-fit).
function fit(e, estimate, max) {
  if (estimate > max) e.style.setProperty("--panel-dash-fit", (max / estimate).toFixed(3));
}

function svgEl(tag, attrs, cls) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v));
  if (cls) e.setAttribute("class", cls);
  return e;
}

const rad = (deg) => (deg * Math.PI) / 180;
const at = (deg, r) => [C + r * Math.sin(rad(deg)), C - r * Math.cos(rad(deg))];
const angle = (f) => -SWEEP / 2 + f * SWEEP;

// Where `v` sits on the scale, 0..1 (0 when the scale is empty or `v` is not a number).
export function share(v, low, high) {
  const lo = isNum(low) ? low : 0, hi = isNum(high) ? high : 100;
  if (!isNum(v) || !(hi > lo)) return 0;
  return Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
}

export function reducedMotion() {
  return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
}

// The words a screen reader hears: "Reading target: 25 percent, 10 of 40, target 80 percent".
export function gaugeLabel(w, lang = pageLang()) {
  const v = w.value || {};
  const name = title(w, lang);
  const why = reason(w, lang);
  if (why) return name + ": " + why;
  if (!isNum(v.value)) return name + ": " + word("noValue", lang);
  const unit = unitSpoken(w, lang);
  const parts = [fmt(v.value, lang) + (unit ? " " + unit : "")];
  if (isNum(v.n) && isNum(v.of)) parts.push(fmt(v.n, lang) + " " + word("of", lang) + " " + fmt(v.of, lang));
  else if (isNum(v.avg4)) parts.push(word("average", lang) + " " + fmt(v.avg4, lang));
  else if (v.text) parts.push(String(v.text));
  if (isNum(w.target)) parts.push(word("target", lang) + " " + fmt(w.target, lang) + (unit ? " " + unit : ""));
  return name + ": " + parts.join(", ");
}

// The small print: "10 of 40", else "avg 1.25", else the API's short text.
function smallPrint(w, lang) {
  const v = w.value || {};
  if (isNum(v.n) && isNum(v.of)) return fmt(v.n, lang) + " " + word("of", lang) + " " + fmt(v.of, lang);
  if (isNum(v.avg4)) return word("avg", lang) + " " + fmt(v.avg4, lang);
  return isNum(v.value) && v.text ? String(v.text) : "";
}

// `opts.from`: the number shown before (the count-up starts there; null/undefined: 0). Returns { root, stop }.
export function gauge(w, opts = {}) {
  const lang = opts.lang || pageLang();
  const v = w.value || {};
  const value = isNum(v.value) ? v.value : null;
  const low = isNum(w.scale_min) ? w.scale_min : 0, high = isNum(w.scale_max) ? w.scale_max : 100;
  const { root, head } = card(w, "gauge", lang);

  const svg = svgEl("svg", { viewBox: "0 0 120 120", role: "img", "aria-label": gaugeLabel(w, lang) }, "dash-gauge");
  for (let k = 0; k <= 10; k += 1) {
    const a = angle(k / 10), [x1, y1] = at(a, 53), [x2, y2] = at(a, k % 5 === 0 ? 48 : 50.5);
    svg.append(svgEl("line", { x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1) }, "dash-tick"));
  }
  const [sx, sy] = at(-SWEEP / 2, R), [ex, ey] = at(SWEEP / 2, R);
  const d = `M ${sx.toFixed(2)} ${sy.toFixed(2)} A ${R} ${R} 0 1 1 ${ex.toFixed(2)} ${ey.toFixed(2)}`;
  svg.append(svgEl("path", { d }, "dash-arc-track"));
  const fill = svgEl("path", { d, "stroke-dasharray": LEN.toFixed(1) }, "dash-arc-fill");
  svg.append(fill);
  if (isNum(w.target) && w.target >= low && w.target <= high && high > low) {  // outside the scale: no mark (the label says it)
    const a = angle(share(w.target, low, high)), [x1, y1] = at(a, 42), [x2, y2] = at(a, 54);
    svg.append(svgEl("line", { x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1) }, "dash-target"));
  }
  const needle = svgEl("line", { x1: C, y1: C, x2: C, y2: 22 }, "dash-needle");
  svg.append(needle, svgEl("circle", { cx: C, cy: C, r: 3 }, "dash-hub"));
  const num = svgEl("text", { x: C, y: 86 }, "dash-num");
  const numText = document.createTextNode("");
  num.append(numText);
  const mark = unitMark(w, lang);
  if (value !== null && mark) {
    const u = svgEl("tspan", { dx: 1 }, "dash-unit");
    u.textContent = mark;
    num.append(u);
  }
  svg.append(num);
  const final = value === null ? "" : fmt(value, lang);
  fit(num, final.length * EM * FS.num + (value !== null && mark ? mark.length * EM * FS.unit : 0), NUM_MAX);
  const small = smallPrint(w, lang);
  if (small) {
    const f = svgEl("text", { x: C, y: 100 }, "dash-frac");
    f.textContent = small;
    fit(f, small.length * EM * FS.frac, FRAC_MAX);
    svg.append(f);
  }
  [[low, sx], [high, ex]].forEach(([n, x]) => {
    const t = svgEl("text", { x: x.toFixed(1), y: 110 }, "dash-end");
    t.textContent = fmt(n, lang);
    svg.append(t);
  });

  function draw(n, final) {
    const f = share(n, low, high);
    fill.setAttribute("stroke-dashoffset", (LEN * (1 - f)).toFixed(1));
    needle.setAttribute("transform", `rotate(${angle(f).toFixed(2)} ${C} ${C})`);
    numText.textContent = n === null ? DASH : fmt(final ? n : Math.round(n), lang);
  }

  let frame = null;
  const stop = () => { if (frame !== null) cancelAnimationFrame(frame); frame = null; svg.removeAttribute("data-animating"); };
  const from = isNum(opts.from) ? opts.from : (isNum(low) ? low : 0);
  if (value === null || reducedMotion() || opts.animate === false || from === value) {
    draw(value, true);
  } else {
    svg.setAttribute("data-animating", "1");
    draw(from, false);
    let t0 = null;
    const step = (now) => {
      if (t0 === null) t0 = now;
      const p = Math.min(1, (now - t0) / COUNT_MS);
      const eased = 1 - Math.pow(1 - p, 3);
      if (p >= 1) { draw(value, true); frame = null; svg.removeAttribute("data-animating"); return; }
      draw(from + (value - from) * eased, false);
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  root.append(svg, head);
  return { root, stop };
}
