// Private on-device analytics for the kiosk screen.
// Fire-and-forget: nothing here waits on the network, throws, or changes the visitor flow.
// Only enumerated values are sent — never photos, captions, words, or any other visitor text.
// The backend applies its own allowlist and stores events on the device (reports over SSH only).

import { API_BASE } from "./api";

const VISIT_KEY = "visitor-portrait-visit";
const MAX_QUEUE = 300;
const queue = [];
let timer = null;
let visit = null; // { id, started }

const enabled = () => typeof window !== "undefined" && !window.__KIOSK_MOCK__ && Boolean(window.crypto?.randomUUID);

function schedule(ms) {
  if (!timer) timer = setTimeout(flush, ms);
}

export function track(kind, data = {}, jobId = null) {
  try {
    if (!enabled()) return;
    queue.push({ id: crypto.randomUUID(), kind, at_ms: Date.now(), visit_id: visit?.id ?? null, job_id: jobId, data });
    if (queue.length > MAX_QUEUE) queue.splice(0, queue.length - MAX_QUEUE);
    schedule(3000);
  } catch { /* analytics never interrupts the kiosk */ }
}

export function flush() {
  clearTimeout(timer);
  timer = null;
  if (!enabled() || !queue.length) return;
  const batch = queue.splice(0, 100);
  fetch(`${API_BASE}/analytics/events`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ events: batch }),
    keepalive: true, cache: "no-store",
  }).then((response) => {
    if (response.status >= 500) throw new Error("retry");
    if (queue.length) schedule(500); // 4xx: the batch was refused, so drop it
  }).catch(() => {
    // Same event IDs are resent, so the backend ignores anything it already stored.
    queue.unshift(...batch);
    if (queue.length > MAX_QUEUE) queue.length = MAX_QUEUE;
    schedule(15000);
  });
}

export function currentVisit() { return visit?.id ?? null; }

export function startVisit() {
  if (!enabled()) return;
  visit = { id: crypto.randomUUID(), started: Date.now() };
  try { sessionStorage.setItem(VISIT_KEY, JSON.stringify(visit)); } catch { /* private mode */ }
  track("session_start");
}

export function restoreVisit() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(VISIT_KEY) || "null");
    if (saved?.id && Number.isFinite(saved.started)) visit = saved;
  } catch { /* ignore */ }
}

export function endVisit(reason, lastStage) {
  if (!visit) return;
  track("session_end", { reason, last_stage: lastStage, duration_ms: Math.max(0, Date.now() - visit.started) });
  visit = null;
  try { sessionStorage.removeItem(VISIT_KEY); } catch { /* ignore */ }
  flush();
}

// Map an ApiError from the photo check or job submission to an enumerated reason.
export function reasonFor(error) {
  if (error?.code) return error.code;
  if (error?.status === 503) return "screening_unavailable";
  if (error?.status === 0) return "network";
  return "other";
}
