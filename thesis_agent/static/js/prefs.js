// Remembered choices in localStorage. Every access is guarded: storage may be blocked or full.
export function readPref(key) {
  try { return window.localStorage.getItem(key); } catch { return null; }
}

export function writePref(key, value) {
  try { window.localStorage.setItem(key, value); } catch { /* the choice is just not remembered */ }
}
