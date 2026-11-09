// One icon set: 24x24, thin geometric strokes, one weight (--panel-stroke), colour from currentColor, no fills.
// The drawings are data: a list of path strings per name. Each path only uses absolute/relative lines and arcs.
const NS = "http://www.w3.org/2000/svg";
const circle = (cx, cy, r) => `M${cx - r} ${cy}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0-${2 * r} 0`;
const dot = (x, y) => circle(x, y, 2);  // a small ring that reads as a dot

const PATHS = {
  microphone: ["M9 5a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0z", "M5 11a7 7 0 0 0 14 0", "M12 18v3", "M9 21h6"],
  keyboard: ["M5 6h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2z",
    "M7 10h.01", "M11 10h.01", "M15 10h.01", "M7 14h.01", "M17 10h.01", "M10 14h7"],
  speaker: ["M4 9v6h4l5 4V5L8 9z", "M16.5 9a4 4 0 0 1 0 6", "M19 6.5a8 8 0 0 1 0 11"],
  quote: ["M5 11V8a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v4c0 2.5-1 3.6-3.2 4.6", "M5 11h5",
    "M14 11V8a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v4c0 2.5-1 3.6-3.2 4.6", "M14 11h5"],
  globe: [circle(12, 12, 9), "M3 12h18", "M12 3c2.5 2.5 4 5.5 4 9s-1.5 6.5-4 9c-2.5-2.5-4-5.5-4-9s1.5-6.5 4-9z"],
  brain: ["M12 5a3 3 0 0 0-5.7 1.3 3.2 3.2 0 0 0-1.8 4.7 3.3 3.3 0 0 0 1.5 5 3 3 0 0 0 6 .8",
    "M12 5a3 3 0 0 1 5.7 1.3 3.2 3.2 0 0 1 1.8 4.7 3.3 3.3 0 0 1-1.5 5 3 3 0 0 1-6 .8",
    "M12 5v11.8", "M7.5 10.5H10", "M14 10.5h2.5", "M8 14.2c1 0 2-.4 2-1.2", "M16 14.2c-1 0-2-.4-2-1.2"],
  rules: ["M4 5h3v3H4z", "M4 10.5h3v3H4z", "M4 16h3v3H4z", "M10 6.5h10", "M10 12h10", "M10 17.5h10"],
  "shield-check": ["M12 3l7 3v6c0 4.2-3 7.2-7 9-4-1.8-7-4.8-7-9V6z", "M9 12l2.2 2.2L15.5 10"],
  source: ["M7 3h7l4 4v14H7z", "M14 3v4h4", "M9.5 12h6", "M9.5 16h6"],
  calendar: ["M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1z", "M4 10h16", "M9 3v4", "M15 3v4"],
  ear: ["M6.5 10a5.5 5.5 0 0 1 11 0c0 2.6-1.8 3.6-2.8 5.2-.9 1.4-.6 4.3-3 4.3a2.7 2.7 0 0 1-2.7-2.7",
    "M9.8 10a2.2 2.2 0 0 1 4.4 0c0 1.3-1.2 1.7-1.6 2.6"],
  agenda: ["M4 6l1.5 1.5L8 5", "M4 13l1.5 1.5L8 12", "M11 6.5h9", "M11 13.5h9", "M4.5 19.5h3.5", "M11 19.5h9"],
  cross: [circle(12, 12, 9), "M9 9l6 6", "M15 9l-6 6"],
  check: [circle(12, 12, 9), "M8 12.4l2.7 2.7L16 9.6"],
  dots: [dot(5, 12), dot(12, 12), dot(19, 12)],
  waveform: ["M3 11v2", "M7.5 8v8", "M12 4v16", "M16.5 8v8", "M21 11v2"],
  gauge: ["M4.6 17a8.5 8.5 0 1 1 14.8 0", "M12 15l4-5", circle(12, 15, 1.2), "M12 6.5v1.5", "M6.2 9.2l1.1 1", "M17.8 9.2l-1.1 1"],
  papers: ["M9 3h7l4 4v11H9z", "M16 3v4h4", "M5.5 7.5V21H16"],
  solver: [circle(12, 12, 3.2), "M12 3v3", "M12 18v3", "M3 12h3", "M18 12h3", "M5.6 5.6l2.1 2.1", "M16.3 16.3l2.1 2.1",
    "M18.4 5.6l-2.1 2.1", "M7.7 16.3l-2.1 2.1"],
  book: ["M5 4h10a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3z", "M5 17a3 3 0 0 1 3-3h10"],
  search: [circle(10.5, 10.5, 6.5), "M20 20l-4.9-4.9"],
  layers: ["M12 3l9 4.5-9 4.5-9-4.5z", "M3 12l9 4.5 9-4.5", "M3 16.5l9 4.5 9-4.5"],
  sliders: ["M4 8h10", "M18 8h2", "M4 16h2", "M10 16h10", "M14 5v6", "M6 13v6"],
  auto: ["M4 12a8 8 0 0 1 14-5", "M20 4v4h-4", "M20 12a8 8 0 0 1-14 5", "M4 20v-4h4"],
  "letter-a": ["M6 20L12 4l6 16", "M8.3 14.5h7.4"],
  "letter-ae": ["M6 21L12 8l6 13", "M8.5 16.5h7", "M9.5 3.8h.01", "M14.5 3.8h.01"],
  help: [circle(12, 12, 9), "M9.4 9.4a2.7 2.7 0 1 1 4 2.3c-1 .6-1.4 1.1-1.4 2.2", "M12 16.8h.01"],
  theme: [circle(12, 12, 8), "M12 4v16", "M12 4a8 8 0 0 1 0 16", "M15 9h2", "M15 12h2.5", "M15 15h2"],
  close: ["M6 6l12 12", "M18 6L6 18"],
  fields: ["M4 4h16v5H4z", "M4 12h16v5H4z", "M4 20.5h9"],
  stop: [circle(12, 12, 9), "M9 9h6v6H9z"],
  skip: ["M5 6l6.5 6L5 18z", "M12.5 6l6.5 6-6.5 6z"],
  edit: ["M4 20h4L19 9l-4-4L4 16z", "M13.5 6.5l4 4"],
  info: [circle(12, 12, 9), "M12 11v5.5", "M12 7.6h.01"],
  page: ["M7 3h7l4 4v14H7z", "M14 3v4h4"],
  "speaker-off": ["M4 9v6h4l5 4V5L8 9z", "M16 9.5l5 5", "M21 9.5l-5 5"],
  expand: ["M14 4h6v6", "M20 4l-7 7", "M10 20H4v-6", "M4 20l7-7"],
  home: ["M4 11l8-7 8 7", "M6 9.5V20h12V9.5", "M10 20v-5h4v5"],
  plus: ["M12 5v14", "M5 12h14"],
  diamond: ["M12 4l8 8-8 8-8-8z"],
  timeline: ["M4 4v16h16", "M7.5 8h6", "M10.5 12h7", "M8.5 16h5"],
  "ear-off": ["M6.5 10a5.5 5.5 0 0 1 11 0c0 2.6-1.8 3.6-2.8 5.2-.9 1.4-.6 4.3-3 4.3a2.7 2.7 0 0 1-2.7-2.7", "M4 4l16 16"],
};

export const ICON_NAMES = Object.keys(PATHS);

// A new <svg> for the symbol; hidden from screen readers (the control that holds it carries the name).
export function icon(name) {
  const paths = PATHS[name];
  if (!paths) throw new Error("unknown symbol: " + name);
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("class", "panel-icon");
  for (const d of paths) {
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    svg.append(p);
  }
  return svg;
}
