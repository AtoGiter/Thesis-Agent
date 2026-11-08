async function request(method, path, body) {
  const opts = { method };
  if (body !== undefined) {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Request failed");
  return data;
}

export const get = (path) => request("GET", path);
export const post = (path, body) => request("POST", path, body);
export const put = (path, body) => request("PUT", path, body);
export const patch = (path, body) => request("PATCH", path, body);

// POST JSON, get a file back: { blob, filename, skipped, exported }: skipped is the list of paper ids left out, exported the count the server wrote.
export async function postFile(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "Request failed");
  }
  const named = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
  const skipped = (res.headers.get("X-Skipped-Papers") || "").split(",").filter(Boolean);
  const exported = parseInt(res.headers.get("X-Exported-Papers") || "0", 10) || 0;
  return { blob: await res.blob(), filename: named ? named[1] : "thesis-results.docx", skipped, exported };
}
