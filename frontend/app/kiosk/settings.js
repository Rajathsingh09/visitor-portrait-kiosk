// Visitor Portrait — Draft 1 settings.
// Everything a non-developer may want to tune lives here.

export const POSTCARD_PAPER = "POSTCARD";
export const POSTCARD_MODE = process.env.NEXT_PUBLIC_KIOSK_POSTCARD_MODE === "1";
export const DEFAULT_PAPER_SIZE = POSTCARD_MODE ? POSTCARD_PAPER : "A6";
export const PAPER_SIZES = { A6: [105, 148], A5: [148, 210], A4: [210, 297], [POSTCARD_PAPER]: [90, 140] };

const [postcardShort, postcardLong] = PAPER_SIZES[POSTCARD_PAPER];
export const POSTCARD_DIMENSIONS = [postcardLong, postcardShort].join(" × ") + " mm";

export function paperLabel(paper) {
  return paper === POSTCARD_PAPER ? POSTCARD_DIMENSIONS + " postcard" : paper;
}

export function paperStock(paper) {
  return paper === POSTCARD_PAPER ? paperLabel(paper) : paper + " sheet";
}

// Labels for the backend's two timing levels ("simple" / "complex").
export const LEVELS = {
  simple: { title: "Fast & Simple", colour: "orange" },
  complex: { title: "Slow & Detailed", colour: "blue" },
};

// "Upload photo" button on the Set up screen (QR code → visitor's phone → kiosk).
export const PHONE_UPLOAD = true;
// Show "Test without a phone" inside the QR dialog (demo backend only, or force it here).
export const PHONE_UPLOAD_TEST_LINK = "demo"; // "demo" | true | false
export const UPLOAD_POLL_MS = 1500;

export const COUNTDOWN_SECONDS = 5;
export const COUNTDOWN_OPACITY = 0.45; // 0.3 – 0.5 as agreed

export const CAPTION_MAX = 20; // backend limit (characters)

// Inactivity: prompt "Still there?" then return to the landing screen.
export const IDLE_PROMPT_SECONDS = 60;
export const IDLE_RESET_SECONDS = 90;

// Live pencil filter on the landing card (Raspberry Pi 4 budget).
export const FILTER_FPS = 15;
export const FILTER_WIDTH = 240; // processing width in pixels, scaled up on screen

// Backend polling.
export const JOB_POLL_MS = 750;
export const STATUS_POLL_MS = 10000;

// Sound: 0 (mute) – 1 (full). One value for the whole kiosk.
export const SOUND_VOLUME = 0.7;

// Backend rule: Cancel is only accepted in these job states.
export const CANCEL_STATES = ["queued", "ready", "interrupted", "needs_pen", "failed"];
