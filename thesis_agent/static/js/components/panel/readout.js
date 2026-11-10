// A readout widget (spec section 13): the title and its one-line hint on the left, a plain large numeral on the
// right (the ink colour: white in the dark theme, black in the light theme; tabular figures; no glow, no accent)
// with the unit beside it in small grey text. Dates (a text with no number) have no unit; a name that belongs to
// the count (the most used solver) is shown as data in front of the numeral. No leading zeros.
import { pageLang } from "./words.js";
import { DASH, card, fmt, isNum, reason, title, unitMark, unitSpoken, word } from "./widget.js";
import { el } from "../el.js";
import { attachTip } from "./tooltip.js";

export function readoutLabel(w, lang = pageLang()) {
  const v = w.value || {};
  const name = title(w, lang);
  const why = reason(w, lang);
  if (why) return name + ": " + why;
  if (isNum(v.value)) {
    const unit = unitSpoken(w, lang);
    const count = fmt(v.value, lang) + (unit ? " " + unit : "");
    return name + ": " + (v.text ? String(v.text) + ", " : "") + count;
  }
  return name + ": " + (v.text ? String(v.text) : word("noValue", lang));
}

export function readout(w, opts = {}) {
  const lang = opts.lang || pageLang();
  const v = w.value || {};
  const { root, head } = card(w, "digital", lang);
  root.setAttribute("role", "img");
  root.setAttribute("aria-label", readoutLabel(w, lang));
  const out = el("div", "dash-value");
  const missing = !!reason(w, lang);
  if (!missing && isNum(v.value)) {
    if (v.text) {  // data, possibly long: clamped to two lines, the full text in its tooltip and the widget's name
      const label = el("span", "dash-label");  // a flex item; the inner text is the clamped box
      label.append(el("span", "dash-label-text", String(v.text)));
      attachTip(label, { en: String(v.text), de: String(v.text) });
      out.append(label);
    }
    out.append(el("span", "dash-numeral", fmt(v.value, lang)));
    const mark = unitMark(w, lang);
    if (mark) out.append(el("span", "dash-runit", mark));
  } else {
    out.append(el("span", "dash-numeral", !missing && v.text ? String(v.text) : DASH));
  }
  root.append(head, out);
  return { root, stop: () => {} };
}
