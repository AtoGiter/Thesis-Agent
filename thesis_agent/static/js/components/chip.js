import { el } from "./el.js";

export const LABEL = { unreviewed: "Not reviewed", confidential: "Confidential", unclassified: "OK to send" };

export function chip(kind, text) {
  return el("span", "chip " + kind, text ?? LABEL[kind] ?? kind);
}
