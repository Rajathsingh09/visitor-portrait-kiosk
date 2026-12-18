// Phone upload (QR code) — the ONLY file that talks to the upload relay.
// Contract: DOCUMENTATION.md, "Phone upload — contract". Default relay: upload-server/server.mjs,
// reached through /api/upload (next.config.mjs). The backend can take it over with KIOSK_UPLOAD_ORIGIN.
export const UPLOAD_API = "/api/upload";

const mock = () => (typeof window !== "undefined" ? window.__KIOSK_MOCK__?.upload : null);
const OFFLINE = "The kiosk isn't on Wi-Fi yet, so phones can't reach it. Connect to Wi-Fi and try again.";

async function call(path, options = {}) {
  const m = mock(); if (m) return m.call(path, options);
  let response;
  try { response = await fetch(UPLOAD_API + path, { cache: "no-store", ...options }); }
  catch { throw Object.assign(new Error("Phone upload isn't available right now."), { status: 0 }); }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw Object.assign(new Error(data?.detail || "Phone upload isn't available right now."), { status: response.status });
  return data;
}

// A QR code a phone can never open (loopback, or not http/https) is worse than no code at all.
function phoneReachable(uploadUrl) {
  try {
    const { protocol, hostname } = new URL(uploadUrl);
    if (protocol !== "http:" && protocol !== "https:") return false;
    return !(hostname === "localhost" || hostname === "[::1]" || hostname === "0.0.0.0" || /^127\./.test(hostname));
  } catch { return false; }
}

// -> { id, uploadUrl, expiresAt (ms), network: "internet" (hosted relay, any connection) | "local" (same Wi-Fi) }
export async function createUploadSession() {
  const s = await call("/sessions", { method: "POST" });
  // A hosted-relay code on loopback only comes from the local simulation: the Pi bridge accepts a non-https
  // relay only with its loopback test flag. Real codes are https links on the configured relay.
  const simulated = s?.network === "internet" && /^http:\/\/127\.0\.0\.1:\d+\/u\//.test(s?.upload_url || "");
  if (!s?.id || (!mock() && !simulated && !phoneReachable(s.upload_url))) { // mocks may use any URL
    if (s?.id) closeUploadSession(s.id);
    throw Object.assign(new Error(OFFLINE), { status: 503 });
  }
  return { id: s.id, uploadUrl: s.upload_url, expiresAt: Date.parse(s.expires_at) || Date.now() + 300000,
    network: s.network === "internet" ? "internet" : "local" };
}
// -> { state: "waiting" | "received" | "expired", photo: data URL | null }
export async function getUploadSession(id) {
  const s = await call(`/sessions/${encodeURIComponent(id)}`);
  return { state: s?.state || "expired", photo: s?.photo || null };
}
export async function closeUploadSession(id) {
  try { await call(`/sessions/${encodeURIComponent(id)}`, { method: "DELETE" }); } catch { /* already gone */ }
}
// Testing without a phone: send a photo into the session exactly as the phone page would.
export async function sendTestPhoto(session, photo) {
  const m = mock(); if (m) return m.send(session.id, photo);
  const path = new URL(session.uploadUrl).pathname; // /u/<id>
  const response = await fetch(UPLOAD_API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ photo }) });
  if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail || "Couldn't send the test photo.");
}
