export const state = {};
const subscribers = new Set();

export function subscribe(fn) {
  subscribers.add(fn);
  return () => subscribers.delete(fn);
}

export function set(patch) {
  Object.assign(state, patch);
  subscribers.forEach((fn) => fn(state));
}
