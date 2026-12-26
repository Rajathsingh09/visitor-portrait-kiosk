# Frontend API contract

Base path: `/api/kiosk`. The frontend calls this same-origin path; Next.js forwards it to the configured loopback Python API. The complete schema is available at `/api/kiosk/schema.json` while the backend is running.

| Request | Purpose |
| --- | --- |
| `GET /config` | Generation, plotting and Wi-Fi modes. `plotter_connected` is a boolean in live plotter mode. `network_available` is a boolean when generation uses Gemini. Each is `null` when that dependency is simulated. `wifi_mode` is `networkmanager` or `simulation`. |
| `GET /wifi/status` | Local kiosk only. Returns `connected`, `ssid`, `signal` and `address`. |
| `GET /wifi/scan` | Local kiosk only. Returns nearby supported networks with `ssid`, `signal`, `secure` and `current`. |
| `POST /wifi/connect` | Local kiosk only. Accepts `ssid` and `password` with a local kiosk origin. Returns refreshed network status. |
| `GET /styles?paper_size=A6&orientation=portrait&subjects=single` | IDs, titles, example URLs, word-input requirement, approximate time ranges and pen-pass count |
| `GET /styles/{id}/preview` | Saved example image; no generation |
| `GET /sample-photo` | Software-demo photo only |
| `POST /photo-check` | Local photo checks and retake feedback before style selection |
| `POST /jobs` | Confirm and queue one job |
| `GET /jobs/{uuid}` | Current state, image URLs, timing and available progress |
| `POST /jobs/{uuid}/action` | Pause, stop, retake, resume, restart, next pen, retry or cancel |
| `GET /jobs/{uuid}/assets/{name}` | Allowlisted job image/SVG files |

`POST /jobs` accepts: `job_id` (UUID), `style` (gallery ID), optional `paper_size` (`A4`, `A5`, `A6`, or `POSTCARD`, with `A6` as the API default), `orientation` (`portrait`, `landscape`), `subjects` (`single`, `group`), optional `subject_count`, JPEG/PNG data-URL `photo`, optional `caption` (20 characters), `caption_position` (`top`, `bottom`, `left`, `right`), `words` for Word Sketch (20 characters), `paper_ready: true`, and optional `experience_started_ms`.

The backend checks that the caption has drawable strokes and fits the selected edge before accepting a job. A rejected caption returns a 422 error with `detail[0].field` set to `body.caption`, so the visitor can edit it before committing again.

`POST /photo-check` accepts `{ "photo": "<JPEG or PNG data URL>", "subjects": "single" }` (or `"group"`). A usable photo returns `200` with `{ "accepted": true, "face_count": 1 }`, where the count may be higher. A rejected photo returns `422` with a `detail` entry containing `field` (`body.photo`), `code`, and a visitor-facing `message`. Display the message and offer **Retake photo**. A `503` means local screening is unavailable and the kiosk operator needs to check it. Job submission applies the same checks before queuing. Screening uses zero Gemini calls and never returns recognized text or stores rejected captures.

Retake codes are `invalid_photo`, `too_dark`, `too_blurry`, `no_face`, `explicit_content`, `graphic_content`, `sensitive_text`, and `instruction_text`. Group framing stays intact. The face count reports visible detections and can miss people at the edge or in an occlusion. The OCR patterns cover common printed English instructions, payment cards, and sensitive identifiers. Content classification and OCR are best-effort.

Unknown fields are rejected. The client cannot submit prompt text, API keys, filesystem paths or a model override. Use the same UUID for an accidental identical resubmission. A changed payload with that UUID returns 409.

The `orientation` field controls how the portrait faces on the sheet. Load all supported paper sizes with the long edge parallel to the plotter base for either orientation. `POSTCARD` is 140 × 90 mm in machine coordinates and supports portrait (90 × 140 mm) and landscape (140 × 90 mm) artwork.

Use `approximate.level` for gallery grouping. `continuous`, `hatching`, `words`, and `contour` are Simple. All other style IDs are Complex. The grouping is independent of the duration estimate.

Job responses include `photo_url` only while the source file is available. They expose the unchanged generated image as `artwork_url` when available, and the converted pen drawing as `preview_url` plus `svg_url` when prepared. These are distinct artifacts. `generation.json`, credentials and prompt JSON files are excluded from visitor asset downloads.

`estimate_seconds` is predicted drawing duration. The `timing` object distinguishes `gemini_seconds`, `svg_prepare_seconds`, time spent calculating the estimate (`svg_estimate_seconds`), actual plot time (`plot_seconds`) and elapsed visitor experience. Before generation, gallery ranges are approximate; afterwards use the actual job's SVG estimate.

The browser can include `photo_captured_at_ms` and `photo_preflight_ms` for webcam photos and `confirmed_at_ms` for the first submission of a draft. All are optional integers in milliseconds. Capture starts after the countdown. Preflight covers framing, encoding and the local photo check. The backend records `gemini_dispatched_at_ms` immediately before initiating the HTTP request. Job timing separates `photo_preflight_seconds`, `photo_review_seconds`, `confirm_to_gemini_seconds`, and `capture_to_gemini_seconds`. Webcam capture timings are unavailable for phone uploads and Gemini dispatch timings are unavailable in demo mode.

An action request sends the action name in `action`. Resume, restart and next pen also require `paper_ready: true`. Resume requires a usable checkpoint. Restart and resume reuse the saved SVG. Retry after failed generation can request a new paid image.

While drawing, pause, stop and retake set `control` on the job. Keep polling until the plotter acknowledges the request. A successful pause moves the job to `paused`, with a checkpoint in `resume`, and holds the queue. Stop ends the job. Retake ends the job and sets `retake: true` so the kiosk can return to the camera. During generation or SVG preparation, stop and retake can end the job immediately. A Gemini request already sent may still finish. A hardware interruption without a confirmed stop follows the existing recovery flow.

The visual artist can replace the components and animations in `frontend/app/`. Preserve these fields, state handling and confirmation requirements. No Rust middleware is required.

The screen may also send anonymous, allowlisted usage events to `POST /api/kiosk/analytics/events`. This is accepted from the kiosk screen only, and sending is fire-and-forget. See [ANALYTICS.md](ANALYTICS.md). Never put photos, captions, words or other visitor text in event data.

Phone upload uses the relay contract at `/api/upload` (`POST /sessions`, `GET` and `DELETE /sessions/:id`). `POST /sessions` also returns `network`: `internet` for a hosted HTTPS relay code, `local` for a same-Wi-Fi code. `GET` can be repeated; the photo is erased by `DELETE`, a new code or expiry. Modes and security: [Phone upload relay](PHONE-UPLOAD-RELAY.md).
