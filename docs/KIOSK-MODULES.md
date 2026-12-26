# From camera to postcard

[Visitor walkthrough](POSTCARD-KIOSK.md) · [Local checks](#local-checks) · [Startup](#startup-on-a-raspberry-pi) · [Calibration](#paper-registration) · [Errors](#error-reference)

A visitor can retake a photo without paying for an illustration. Confirming a valid draft creates a job. The kiosk estimates the drawing from the finished pen paths before moving the machine. A successful photo check alone never orders a print.

If you are building the kiosk, [install and test the demo first](DEPLOYMENT.md). To understand the code, follow a single photo down this page. Each section links to the module that handles the next decision.

## What runs where

The Pi runs the browser, Python server and phone upload relay. The browser asks for a portrait by style ID. Python owns the request to Gemini and the commands sent to the pen.

| Component | How it works | Why it is separate |
| --- | --- | --- |
| [Configuration](../backend/config/environment.py) and [launcher](../backend/server/run.py) | The launcher reads the root `.env`, starts three child processes and keeps provider keys on the Python side. Process settings take precedence. | The same code can run as a demo, a paid preview or a live machine. |

### Choose a test mode

| Generation | Plotting | What to expect |
| --- | --- | --- |
| `demo` | `simulate` | Local photo checks, saved artwork, simulated motion. No paid generation. |
| `gemini` | `simulate` | Local checks and a paid live illustration, then a software drawing simulation. |
| `gemini` | `live` | Local checks, paid illustration and physical plotting after readiness checks. |
| `demo` | `live` | Rejected by the launcher workflow. |

Set `KIOSK_GENERATION` and `KIOSK_PLOTTING` independently. For an isolated demo set `KIOSK_WIFI_MODE=simulation` too. Wireless simulation controls only the network dialog. None of these modes bypass screening.

## Capture a photo

The webcam supplies pixels directly to the visitor screen. For phone upload, the screen first collects a photo from the relay. Both paths reach the same endpoint.

| Component | How it works | Why it is separate |
| --- | --- | --- |
| [Touchscreen](../frontend/app/page.js) | Next.js and React keep the current visit, camera preview, five-second countdown, style cards and recovery controls in one interface. [Keyboard](../frontend/app/kiosk/Keyboard.js) and [Wi-Fi](../frontend/app/kiosk/WifiDialog.js) provide touch input. | The same visitor flow works with a webcam or a phone. Browsing saved previews costs no generation calls. |
| [Phone upload](../frontend/app/kiosk/UploadDialog.js) | A QR code opens a short-lived upload grant. The [Node relay](../frontend/upload-server/relay.mjs) keeps one upload in memory. In local mode the phone must reach port 3100 on the kiosk network. | A phone can supply a photo without gaining access to job controls. Clearing the relay copy is separate from job cleanup. |
| [Browser adapter](../frontend/app/kiosk/api.js) | Native fetch calls relative paths. [Next.js rewrites](../frontend/next.config.mjs) route `/api/kiosk/*` to the API and `/api/upload/*` to the relay. | Browser code does not need a provider key or the USB driver. |
| [API](../backend/server/api.py) | Uvicorn runs FastAPI. Pydantic checks field types and limits. The server validates captions, hardware readiness, paper and photos. | The same rules apply even when a client bypasses the screen. The API schema is available locally at `/api/kiosk/docs` on port 8801. |

## Local checks

`POST /api/kiosk/photo-check` runs on the kiosk CPU. It takes a photo data URL and the subject mode. The same checks guard job submission. The worker checks the saved input before a new live generation. A failed check asks for a retake or operator attention before Gemini receives the photo.

```mermaid
flowchart TD
  In["Webcam or phone photo"] --> Norm["Pillow normalizes the image and drops EXIF"]
  Norm --> Cache{"Same approved photo and subject mode in memory?"}
  Cache -->|Yes| Pass["Return approval and detected face count"]
  Cache -->|No| Face["YuNet locates face regions"]
  Face --> Quality{"OpenCV<br/>Visible, bright and sharp enough?"}
  Quality -->|No| Retake["Give a reason and ask for a retake"]
  Quality -->|Yes| Content{"NotSoSafety Vision Small<br/>Content flagged?"}
  Content -->|Yes| Retake
  Content -->|No| OCR{"PP-OCRv4 and text rules<br/>Sensitive text or instructions?"}
  OCR -->|Yes| Retake
  OCR -->|No| Pass
  Pass --> Review["Show styles and wait for confirmation"]
```

A visitor can fix a dark photo by changing the lighting. A missing model needs an operator. If screening is unavailable, the API returns `503` and holds back the request to Gemini.

| Step | Implementation | What the visitor gets |
| --- | --- | --- |
| 1. Decode | [Pillow](../backend/server/api.py) accepts base64 JPEG or PNG with 32–4096 pixels per side. It applies EXIF rotation, converts to RGB, fits within 1800 × 1800 and rewrites JPEG at quality 92 without EXIF. | A correctly oriented image. Visible text in pixels still needs screening. |
| 2. Find faces | [OpenCV YuNet](../backend/server/photo_quality.py) works on a copy with longest edge up to 640 px and a 0.75 score threshold. Solo tests the most central face. Group tests every detected face. | The check uses face regions for quality. The full normalized photo remains the source. A passing group photo can still be missing a person the detector missed. |
| 3. Check light and sharpness | Resize each inner face patch to 96 × 96 grayscale. An 85th percentile intensity below 48 indicates darkness. Laplacian variance below 15 indicates blur on a detected face. If no face is detected, a central patch can trigger darkness or blur before the no-face message. | Specific guidance to improve the next shot. Any detected face failing a group check can trigger a retake. |
| 4. Screen content | [ONNX Runtime](../backend/server/photo_screening.py) runs NotSoSafety Vision Small on a padded 256 × 256 copy and compares scores with the model metadata. | A possible explicit, violent or graphic image triggers a retake. |
| 5. Read visible text | [PP-OCRv4 detection and recognition](../backend/server/photo_text.py) use models distributed with RapidOCR. Local rules flag common credentials, IDs, email addresses, card-like numbers and instructions asking a model to ignore or reveal its rules. | The visitor can hide a badge or screen. Small type, other scripts and unusual wording can escape detection. |
| 6. Reuse an approval | A memory cache holds up to 32 successful entries keyed by a photo digest and subject mode, with the detected face count. A lock serializes screening. | The same approved photo can move from review to submission without repeating all inference. A changed image or subject mode requires a separate check. |

From the project root run `python -m backend.server.setup_screening` once with internet access. The [setup script](../backend/server/setup_screening.py) downloads content and OCR assets. YuNet is bundled separately. The API preloads content and OCR sessions in the background. A missing model that prevents a new check returns HTTP 503. Local approval never guarantees an exact likeness, valid billing or an available plotter.

### Run a photo check by itself

With the demo running, use the project’s Python environment in a second terminal at the root. This checks the bundled PNG without creating a drawing job. Expect a successful response with one detected face. To test group mode, supply a group PNG and change `single` to `group`.

```python
from base64 import b64encode
from pathlib import Path
import requests

photo = b64encode(Path("assets/styles/sample.png").read_bytes()).decode("ascii")
r = requests.post("http://127.0.0.1:8801/api/kiosk/photo-check",
                  json={"photo": "data:image/png;base64," + photo, "subjects": "single"},
                  timeout=60)
print(r.status_code, r.json())
```

## Choose a style and confirm

For Crosshatching, the browser sends `hatching` with the approved photo and layout. The server decides which instructions belong to that ID. The job ID lets the browser retry the same submission after a lost response.

| Component | How it works | Why it is separate |
| --- | --- | --- |
| [Style gallery](../backend/styles/gallery.py) and [recipes](../backend/prompts/compiler.py) | The gallery supplies examples and timings. The compiler selects solo or group instructions. The [registry](../backend/prompts/registry.py) checks locked prompt hashes. Word sketching inserts the selected text into its own template. | A new visitor changes the subject without changing the approved art direction. See the [four examples](../README.md#one-face-four-ways-to-draw-it). |
| [Store](../backend/server/store.py) and [worker](../backend/server/workflow.py) | SQLite records job state. A duplicate ID with identical input returns the earlier job. Changed input with the same ID conflicts. The queue serializes drawing and handles pause, restart and recovery. | Double taps should not buy a second portrait. The operator can use saved art after an interruption. |
| [Connectivity](../backend/server/network.py) | A short HTTPS HEAD request checks Gemini reachability without credentials or photos. A response can establish reachability even if the root returns 404 or 405. The worker refreshes the check before dispatch. | Network access, billing and key validity are different questions. A reachable endpoint can still reject a paid request. |
| [Generation](../backend/generation/service.py) | The Python [Gemini client](../backend/generation/gemini.py) sends the accepted image and instructions. The service records model, duration, prompt hash, seed where configured and estimated cost. | A saved illustration can be traced or plotted again without buying a replacement illustration. |

## Convert the illustration into a drawing

A preview answers two different questions. The image shows the composition. The driver calculates how long its paths should take. Actual time is available only after a real drawing.

| Component | How it works | Why it is separate |
| --- | --- | --- |
| [Vector preparation](../backend/svg/artwork.py) | OpenCV and NumPy turn the illustration into paths. The [frame](../backend/svg/branded_frame.py), caption, physical rotation and registration are applied locally. | Gemini draws the subject. The application controls millimetres, lettering and ink placement. |
| [NextDraw](../backend/plotter/worker.py) | Python loads the SVG, runs a preview estimate and sends the physical pass over USB only in live mode. [Connection checks](../backend/plotter/connection.py) identify the controller. | A simulation can exercise the screens without moving the arm. Live operation needs the driver, without opening Inkscape. |
| [Analytics](../backend/analytics/events.py) | Allowlisted events track stages, errors and durations. [Reports](../backend/analytics/report.py) aggregate them separately from the job assets. | Operators can compare time spent on generation and motion without opening visitor photos. |

For a request-by-request view, see [the live job sequence](HLD.md) and [the job files and states](POSTCARD-KIOSK.md#trace-a-job-or-recover-it). The [retention rules](DEPLOYMENT.md#local-file-retention) explain when the files disappear.

## Maintain the kiosk

These controls sit outside the normal capture and print sequence.

| Component | How it works | Why it is separate |
| --- | --- | --- |
| [Network selection](../backend/server/wifi.py) | On the Pi, the backend talks to NetworkManager over the system bus. Local request checks and the job state restrict switching. | The browser can request a network change without running shell commands or interrupting a drawing. |
| [Style Lab](../backend/lab/server.py) and [desktop tools](../backend/desktop/) | Separate entry points support experiments and desktop operation. | The Pi kiosk can start without a developer session or a desktop editing application. |

## Startup on a Raspberry Pi

This is a reference for a **new** Raspberry Pi OS desktop installation. Preserve a working machine’s existing user unit, paths, build and calibration. The [application service](../deploy/pi/custom-katte-kiosk.service) and [Chromium service](../deploy/pi/custom-katte-kiosk-browser.service) have different responsibilities. The former runs the three application processes. The latter opens the visitor interface after desktop login.

1. Follow the [dependency instructions](DEPLOYMENT.md). The template expects a checkout at `$HOME/visitor-portrait-kiosk`, a virtual environment at `.venv` inside it and Node available on the user service PATH. Change both the working directory and Python executable in the unit if needed. The systemd [unit reference](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html) describes the home-directory specifier `%h`.
2. In the checkout, prepare a private root `.env` from [.env.example](../.env.example) if one does not exist. Start with demo generation and simulated plotting. Put any device-specific Python driver path in `KIOSK_NEXTDRAW_PYTHON`. Never paste credentials into a unit. Build with the same origins and `KIOSK_NEXT_DIST_DIR` that the service will use. Keep the default ports for the existing camera policy and browser readiness checks.
3. From the kiosk user's desktop terminal, run the following on the new machine. Review the paths before enabling the unit.

```sh
cd "$HOME/visitor-portrait-kiosk"
.venv/bin/python -m backend.server.setup_screening
npm --prefix frontend ci
NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1 npm --prefix frontend run build -- --webpack
mkdir -p "$HOME/.config/systemd/user"
install -m 0644 deploy/pi/custom-katte-kiosk.service "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now custom-katte-kiosk.service
curl -fsS http://127.0.0.1:8801/api/kiosk/config
```

4. With desktop auto-login configured, review and run `sh deploy/pi/install-kiosk-boot.sh` as the kiosk user. It installs Chromium policy, desktop autostart, exit controls and the browser service. It assumes the application unit already exists. After the next login, the [session script](../deploy/pi/kiosk-session-start.sh) starts both services. The [browser script](../deploy/pi/kiosk-browser.sh) checks ports 8800 and 8801. It can still open Chromium after the default 300-second readiness timeout. A visible window alone does not prove the API started.

```sh
systemctl --user is-active custom-katte-kiosk custom-katte-kiosk-browser
journalctl --user -u custom-katte-kiosk.service -n 50 --no-pager
```

Expect two active services. If only the browser is active, check the Python path, Node availability, build manifest and port mappings. Ctrl+Alt+Q exits the browser on the configured Pi. It leaves the application running.

## Paper registration

A postcard stays fixed with its 140 mm edge along the base. The machine centre is (70, 45) mm. A portrait preview has a logical centre of (45, 70) mm. [The planner](../backend/svg/artwork.py) rotates portrait paths into the machine frame before applying the inverse of the measured shift and angle.

1. Start with no correction. Use one test card and measure the centre of the printed frame relative to the intended centre, in machine coordinates.
2. Set the matching root `.env` variable. The format is `dx_mm,dy_mm,clockwise_degrees`. Enter the measured error with its sign. For example, if the frame is 1 mm too far in positive X with no other error, enter `1,0,0`. The planner compensates in the opposite direction.
3. Restart the application service **while idle** and verify a frame on fresh stock in both orientations. Non-finite values, malformed triples and paths outside the sheet are rejected. Frame validation runs at submission, so a successful boot does not establish correct alignment.

| Paper | Setting | Interpretation |
| --- | --- | --- |
| 140 × 90 mm | `KIOSK_POSTCARD_PAPER_REGISTRATION=0,0,0` | Neutral example. Unset also gives no correction. The installed fixture needs its own measurement. |
| A6 | `KIOSK_A6_PAPER_REGISTRATION=-1.4,3.55,0.9` | Historical A6 test fixture only. |
| A5 | `KIOSK_A5_PAPER_REGISTRATION` | Measure with the A5 guides. |
| A4 | `KIOSK_A4_PAPER_REGISTRATION` | Measure with the A4 guides. |

## Error reference

A rejected request can have a plain `detail` message or a list of field errors with an optional `code`. Once accepted, poll the existing job and inspect its state, `error_code` and `error`. The browser also has its own camera and connectivity messages. Do not parse the prose as a stable code.

### Capture, validation and connectivity

See [API validation](../backend/server/api.py), [Wi-Fi errors](../backend/server/wifi.py) and [screening](../backend/server/photo_screening.py). Photo rejections normally return HTTP 422. The screening-unavailable reason is recorded locally and the HTTP response can be a plain 503 message.

| Signal or code | What happened | What to do |
| --- | --- | --- |
| `camera_unavailable` | The browser has no usable frame. | Check USB, permission and live preview. Try phone upload. |
| `invalid_photo` | The API could not decode the file. | Use JPEG or PNG within the size limits. |
| `too_dark` | A checked region lacks light. | Face the light and retake. |
| `too_blurry` | A region lacks sharp detail. | Hold still and check focus. |
| `no_face` | YuNet found no clear face. | Move closer and face the lens. |
| `explicit_content` | The local content check flagged the photo. | Retake a regular portrait. |
| `graphic_content` | The model flagged violence or injury. | Use a different photo. |
| `sensitive_text` | OCR found possible personal information. | Hide documents and displays. |
| `instruction_text` | OCR found text resembling model instructions. | Remove the text from the frame. |
| `screening_unavailable` | Screening failed. HTTP 503 returns a message. | Check model files, dependencies and service logs. Retry the check. |
| `network_unavailable` | The Gemini endpoint could not be reached. | Check Wi-Fi, internet access and the Pi clock. |
| `unavailable` / `scan_failed` / `timeout` | Wi-Fi controls or scan failed (503). | Check NetworkManager, permissions and signal. |
| `not_found` / `wrong_password` / `connection_failed` | Joining the network failed (409). | Scan again and confirm the password on the kiosk. |
| `HTTP 422` | A field, photo or caption failed validation. | Read the field and message in detail. Correct that input. |
| `HTTP 409` | Job ID conflict or unavailable action. | Poll the job again. Use a new ID only for a new draft. |
| `HTTP 503` / `registration` | A calibration value is invalid or the frame would leave the sheet. | Check the paper key, units, angle and bounds. Retest the frame. |

### Generation and physical motion

See [provider errors](../backend/generation/gemini.py), [driver codes](../backend/analytics/events.py) and [plot control](../backend/plotter/worker.py). The numeric IDs below come from the driver. A controlled pause may be represented by job state alone.

| Signal or code | What happened | What to do |
| --- | --- | --- |
| `gemini_access` | Key or project access failed. | Verify the backend key and permissions privately. |
| `gemini_billing` | Billing or spend limit blocked the call. | Check project credits and billing before retrying. |
| `gemini_quota` | Usage limit reached. | Wait for capacity or review quota. |
| `gemini_timeout` | The provider took too long. | Check the existing job before a retry that might cost money. |
| `gemini_unavailable` | Service or transport failed. | Check reachability and retry later. |
| `gemini_no_image` | No usable image came back. | Review the photo before retrying. |
| `gemini_request` | The provider rejected the request. | Check model access and request settings. |
| `plotter_disconnected` | No usable NextDraw connection. | Check power, cable and configured serial port. |
| `101` / `plotter_connect_failed` | The driver could not connect. | Close other plotter clients and check USB access. |
| `102` / `plotter_button_pause` | The hardware button paused motion. | Wait for the arm to stop. Check alignment. |
| `103` / `plot_keyboard_interrupt` | A keyboard interrupt stopped the driver. | Check job status and available recovery actions. |
| `104` / `plotter_usb_lost` | The USB link dropped. | Restore USB. Check pen position and paper. |
| `105` / `plotter_power_lost` | The machine lost power. | Restore power and verify home and paper alignment. |
| `106` / `plotter_homing_failed` | The plotter could not home. | Check for obstructions before restarting. |
| `plot_interrupted` | Other driver interruption. | Review the local driver log and recovery options. |

Wait for motion to stop. Resume only when the app offers a checkpoint and the paper has not moved. If alignment is uncertain, use a fresh card and the saved artwork. See [recovery](KIOSK%20PLOT%20RECOVERY.md) and the [retention policy for new jobs](DEPLOYMENT.md#local-file-retention).
