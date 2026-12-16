// The ONLY file that talks to the backend.
// Contract: the backend API. Every request goes to /api/kiosk;
// next.config.mjs forwards it to KIOSK_API_ORIGIN when that is set (Rajath's backend).
// If a real response uses different field names, fix them in the normalise* functions below.

export const API_BASE = "/api/kiosk";

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.status = status;
    this.field = Array.isArray(detail) ? detail[0]?.field : undefined;
    this.code = Array.isArray(detail) ? detail[0]?.code : undefined;
  }
}

// FastAPI returns {detail: "text"} or {detail: [{msg, loc, type}, ...]}; the demo returns text.
function errorMessage(data, status) {
  const detail = data?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const first = detail.map((item) => item?.msg || item?.message).find(Boolean);
    if (first) return first;
  }
  if (status === 409) return "That step isn't available right now.";
  if (status === 404) return "This session has expired. Start a new portrait.";
  return "The kiosk couldn't finish that step. Please try again.";
}

// Browser-test build only: answers come from an in-page copy of the demo backend (app/kiosk/mock.js).
const mock = () => (typeof window !== "undefined" ? window.__KIOSK_MOCK__ : null);

async function request(path, { body, signal } = {}) {
  const m = mock();
  if (m) {
    await new Promise((r) => setTimeout(r, 60));
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    try { return m.handle(path, body); } catch (e) { throw new ApiError(errorMessage({ detail: e.detail }, e.status), e.status, e.detail); }
  }
  let response;
  try {
    response = await fetch(API_BASE + path, {
      ...(body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {}),
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("The kiosk can't reach the drawing machine.", 0);
  }
  let data = null;
  try { data = await response.json(); } catch { /* empty or non-JSON body */ }
  if (!response.ok) throw new ApiError(errorMessage(data, response.status), response.status, data?.detail);
  return data;
}

const number = (value) => (Number.isFinite(value) ? value : null);

function normaliseStyle(style) {
  const approx = style?.approximate || {};
  return {
    id: style?.id,
    title: style?.title || style?.id || "Style",
    previewUrl: style?.preview_url || `${API_BASE}/styles/${style?.id}/preview`,
    wordsRequired: Boolean(style?.words_required),
    penPasses: style?.pen_passes ?? 1,
    level: approx.level === "complex" ? "complex" : "simple",
    lowSeconds: number(approx.low_seconds),
    highSeconds: number(approx.high_seconds),
  };
}

function normaliseJob(job) {
  if (!job) return null;
  return {
    id: job.id,
    updated: number(job.updated),
    state: job.state || "queued",
    style: job.style,
    styleTitle: job.style_title || job.style || "",
    paperSize: job.paper_size,
    subjects: job.subjects,
    orientation: job.orientation === "landscape" ? "landscape" : "portrait",
    photoUrl: job.photo_url || null,
    artworkUrl: job.artwork_url || null,
    previewUrl: job.preview_url || null,
    svgUrl: job.svg_url || null,
    estimateSeconds: number(job.estimate_seconds),
    startedSeconds: number(job.started),
    actualSeconds: number(job.actual_seconds),
    timing: job.timing || {},
    passes: Array.isArray(job.passes) ? job.passes : [],
    passIndex: job.pass_index ?? 0,
    resume: job.resume || null,
    control: job.control || null,
    retake: Boolean(job.retake),
    error: job.error || null,
    errorCode: job.error_code || null,
    simulated: Boolean(job.simulated),
  };
}

export async function getConfig(signal) {
  const config = await request("/config", { signal });
  return { generation: config?.generation ?? null, plotting: config?.plotting ?? null,
    plotterConnected: config?.plotter_connected ?? null,
    networkAvailable: config?.network_available ?? null,
    wifiMode: config?.wifi_mode ?? "simulation" };
}

export function wifiRequest(action, options) {
  return request(`/wifi/${action}`, options);
}

export async function getStyles({ paperSize, orientation, subjects, subjectCount }, signal) {
  const query = new URLSearchParams({ paper_size: paperSize, orientation, subjects });
  if (subjectCount != null) query.set("subject_count", String(subjectCount));
  const rows = await request(`/styles?${query}`, { signal });
  return (Array.isArray(rows) ? rows : []).map(normaliseStyle).filter((style) => style.id);
}

export async function getJob(id, signal) {
  return normaliseJob(await request(`/jobs/${encodeURIComponent(id)}`, { signal }));
}

export async function checkPhoto(photo, subjects, signal) {
  const result = await request("/photo-check", { body: { photo, subjects }, signal });
  if (result?.accepted !== true) throw new ApiError("The kiosk couldn't check that photo. Try again.", 502);
  return result;
}

// draft: { jobId, style, paperSize, orientation, subjects, subjectCount, photo (data URL), words, caption,
//          captionPosition, experienceStartedMs, capturedAtMs, preflightMs, confirmedAtMs }
export async function createJob(draft) {
  return normaliseJob(await request("/jobs", {
    body: {
      job_id: draft.jobId,
      style: draft.style,
      paper_size: draft.paperSize,
      orientation: draft.orientation,
      subjects: draft.subjects,
      subject_count: draft.subjectCount ?? null,
      photo: draft.photo,
      words: draft.words || "",
      caption: draft.caption || "",
      caption_position: draft.captionPosition || "bottom",
      experience_started_ms: draft.experienceStartedMs ?? null,
      photo_captured_at_ms: draft.capturedAtMs,
      photo_preflight_ms: draft.preflightMs,
      confirmed_at_ms: draft.confirmedAtMs,
      paper_ready: true, // visitor confirmed "the paper is on the plotter" in the popup
    },
  }));
}

// action: resume | restart | next_pen | cancel | retry
export async function sendAction(id, action) {
  return normaliseJob(await request(`/jobs/${encodeURIComponent(id)}/action`, {
    body: { action, paper_ready: true },
  }));
}

export const samplePhotoUrl = (subjects) => mock()?.samplePhoto?.(subjects) || `${API_BASE}/sample-photo?subjects=${subjects}`;
