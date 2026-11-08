// Light or dark: follows the system until the owner presses the theme symbol; that choice is remembered in
// localStorage and set as data-theme on <html> (tokens.css has both palettes).
import { readPref, writePref } from "./prefs.js";

const KEY = "thesis-agent.theme";

export function initTheme() {
  const saved = readPref(KEY);
  if (saved === "light" || saved === "dark") document.documentElement.dataset.theme = saved;
}

export function currentTheme() {
  const set = document.documentElement.dataset.theme;
  if (set === "light" || set === "dark") return set;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

export function toggleTheme() {
  const next = currentTheme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  writePref(KEY, next);
  return next;
}
