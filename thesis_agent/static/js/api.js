// FastAPI answers a validation failure with a list of {loc, msg}; a plain failure with a string.
// One plain sentence either way: "<field>: <message>", several joined with "; ", else "Request failed".
export function formatDetail(detail) {
  if (typeof detail === "string" && detail) return detail;
  if (!Array.isArray(detail)) return "Request failed";
  const parts = detail.filter((d) => d && typeof d.msg === "string" && d.msg).map((d) => {
    const field = Array.isArray(d.loc) && d.loc.length ? String(d.loc[d.loc.length - 1]) : "";
    return field ? field + ": " + d.msg : d.msg;
  });
  return parts.length ? parts.join("; ") : "Request failed";
}

function failure(res, data) {
  const err = new Error(formatDetail(data && data.detail));
  err.status = res.status;
  return err;
}

async function request(method, path, body) {
  const opts = { method };
  if (body !== undefined) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw failure(res, data);
  return data;
}

export const get = (path) => request("GET", path);
export const post = (path, body) => request("POST", path, body);
export const put = (path, body) => request("PUT", path, body);
export const patch = (path, body) => request("PATCH", path, body);
export const del = (path) => request("DELETE", path);

// POST JSON, get a file back: { blob, filename, skipped, exported }: skipped is the list of paper ids left out, exported the count the server wrote.
export async function postFile(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) throw failure(res, await res.json().catch(() => ({})));
  const named = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
  const skipped = (res.headers.get("X-Skipped-Papers") || "").split(",").filter(Boolean);
  const exported = parseInt(res.headers.get("X-Exported-Papers") || "0", 10) || 0;
  return { blob: await res.blob(), filename: named ? named[1] : "thesis-results.docx", skipped, exported };
}
