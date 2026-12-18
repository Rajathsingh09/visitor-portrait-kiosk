# On-device analytics

The kiosk records anonymous visitor and operations events on the device itself. Nothing is sent off the device, and reports are available only to an operator who is signed in over SSH.

## What is stored

- **Store.** `<KIOSK_DATA_DIR>/analytics.sqlite3`, a single `events` table. Job timings and outcomes are read from the existing `jobs.sqlite3`, so they are not copied.
- **Visit and job IDs.** Each visit gets a random visit ID, created when Sketch is tapped. Jobs are linked to the visit by `job_id`. Event IDs are UUIDs and are written with `INSERT OR IGNORE`, so a resent batch is stored once.
- **Allowlist.** Only the fields listed in `backend/analytics/events.py` (`KINDS`) are kept. Every text value must be a fixed enumerated value or a known style ID, and anything else is dropped.
- **Never stored:** photos, captions, word input, recognised text, passwords, API keys, IP addresses, or raw upstream error bodies. Error messages are never stored, only enumerated `error_code` values.
- **Live and simulation kept apart.** Each event is tagged `live` (Gemini plus the real plotter) or `simulation` (anything else). Reports show the two separately and never add them together.
- **Off the critical path.** Events are queued in memory and written by one background thread. If the queue is full or the database fails, the event is dropped, so the camera, Gemini and the plotter never wait on analytics.

## Kiosk endpoint

`POST /api/kiosk/analytics/events` takes `{"events": [{"id", "kind", "at_ms", "visit_id", "job_id", "data"}]}`, up to 100 events per request.

- It accepts requests only from the kiosk screen: the loopback client with the kiosk Host and Origin headers, the same check the Wi-Fi controls use. The phone-upload relay on port 3100 does not proxy it.
- There is no HTTP route that reads or exports reports.

## Reports (over SSH)

Run these on the Pi, inside the release folder, with the release virtual environment. Set `KIOSK_DATA_DIR` as the service does, or pass `--data-dir`:

```sh
.venv/bin/python -m backend.analytics.report --since 2026-12-01 --until 2026-12-31
.venv/bin/python -m backend.analytics.report --csv            # summary.csv, events.csv, jobs.csv
.venv/bin/python -m backend.analytics.report --csv ~/exports  # choose a folder
.venv/bin/python -m backend.analytics.report --json
.venv/bin/python -m backend.analytics.report --verify         # allowlist and duplicate checks
.venv/bin/python -m backend.analytics.report --prune          # apply the retention period now
```

- **Default CSV location:** `<KIOSK_DATA_DIR>/analytics-exports/<timestamp>/`. Copy exports only to approved Foundation storage (Google Workspace shared drive).
- **Statistics:** durations show n, average, median, P95, minimum and maximum.
- **Visitor metrics:**
  - Sessions, the stage funnel, time spent in each stage, and the last stage reached by visits that ended without a job.
  - Webcam versus phone photos, capture attempts and retakes per visit, and rejection reasons.
  - Solo or group photos and group-size bucket, paper size and orientation.
  - Styles previewed and selected, kept separate from job completion by style.
  - Pause, resume, stop and retake use, page reloads and service restarts.
- **Operations metrics:**
  - Failures and recoveries by stage and cause (local screening, network, Gemini API, USB/plotter).
  - Gemini call count, with duration statistics and a histogram for successes and failures separately.
  - Time from capture to Gemini request, screening time, SVG preparation and estimate time, queue wait.
  - Actual plot time against the estimate, and full visit time.

## Timing definitions

| Metric | Measured from → to | Source |
|---|---|---|
| Gemini call, success | Request sent → response decoded into an image. Excludes saving `gemini.png`/`generation.json` | Gemini client's saved `seconds` |
| Gemini call, failure or cancelled | Dispatch (`on_dispatch`) → error raised | Backend monotonic clock |
| Gemini call count | Only requests actually sent. Checks that fail before dispatch are not counted | Backend |
| Capture → Gemini request | Webcam capture after the countdown → `gemini_dispatched_at_ms` (webcam photos only) | Job record |
| Screening | Local photo check in `/photo-check` (decode, quality, content, text) | Backend |
| Photo check, screen view | Tap → check result, including framing and encoding | Kiosk screen |
| SVG prepare / estimate | Pen-path preparation / NextDraw estimate runs | Job record |
| Queue wait | First `queued` → first `creating` | Job state events |
| Seconds in job state | Time between consecutive job state changes | Job state events |
| Actual plot | Summed elapsed drawing time across passes and resumes (`actual_seconds`) | Job record |
| Actual vs estimate | `actual_seconds / estimate_seconds` and the difference, completed jobs only | Job record |
| Visit (screen) | Sketch tap → visit end (Resketch, idle reset or back to landing) | Kiosk screen |
| Visit (job) | `experience_started_ms` → job completion | Job record |

## Failure categories

Categories are derived from allowlisted codes only, never from message text:

- `usb`: `plotter_disconnected`, `plotter_connect_failed` (driver 101), `plotter_usb_lost` (driver 104).
- `power`: `plotter_power_lost` (driver 105).
- `plotter`: `plotter_homing_failed` (106), `plotter_button_pause` (102), `plot_keyboard_interrupt` (103), and `plot_interrupted`, the generic fallback when the driver gave no code.
- `network`: `network_unavailable`.
- `gemini_api`: any `gemini_*` code (billing, quota, access, unavailable, request, timeout, no image).
- `local_screening`: `screening_unavailable`, `invalid_photo`.
- `svg_estimate`: `estimate_failed`.
- `other`: `job_error` and anything unrecognised.

The plot worker adds `error_code` to its result file. The driver's message text stays in the local job record for the operator and is never copied into analytics.

## Retakes

`retakes_total` counts every retake in the period. `retakes_by_trigger` splits them:

- `photo_rejected`: "Retake photo" tapped after a local photo-check rejection.
- `back_to_camera`: the back tab from pace, style or caption.
- `after_job`: Retake during or after drawing.

`retakes_per_visit` gives the spread per visit.

## Privacy on disk

- `analytics.sqlite3` (and its `-wal`/`-shm` files) are set to owner-only (`0600`).
- Export folders are `0700` and CSV files `0600`.
- On the Pi, the kiosk data folder is already owner-only.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `KIOSK_ANALYTICS` | `on` | Set `off` to record nothing. |
| `KIOSK_ANALYTICS_RETENTION_DAYS` | `365` | Older events are deleted at service start, daily, and by `--prune`. Set `0` to keep events indefinitely. |

## Data protection

- Events identify no one. There is no name, contact detail, image or free text, and the visit ID is random and different for each visit.
- Keep retention no longer than reporting needs, in line with the DPDP Act 2023 principles of purpose limitation and data minimisation.
- Treat CSV exports as internal Foundation data.
