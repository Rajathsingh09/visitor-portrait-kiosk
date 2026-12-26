# Custom Katte · Raspberry Pi postcard kiosk

**Tested release** `pi-postcard-swipe-v4` at `db4c0f9`. Horizontal swiping was verified on the Pi touchscreen. This guide describes that release. The tag identifies the code, while the Pi stores the display calibration, credentials and running services separately.

| Visitor choice | Postcard kiosk | Full kiosk build |
| --- | --- | --- |
| Photo | Camera or phone upload, Single or Group | Same |
| Layout | Portrait or Landscape | Same |
| Paper | Fixed 140 × 90 mm stock | A6 by default, A5 and A4 optional |
| Gallery | Four Simple styles in one horizontal row | Choose a pace, then browse four Simple or nine Complex styles |
| Custom text | Optional caption, plus required words for Word sketching | Same |

**The build flag matters.** Compiling with `NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1` selects the tested postcard flow. Omitting it restores the full selector. The API still accepts all four paper codes and all 13 styles. A Git pull alone does not change an installed kiosk.

## A visit from start to finish

```mermaid
flowchart TD
  Start["Start on the Pi touchscreen"] --> Setup["Single or Group · Portrait or Landscape"]
  Setup --> Cam["Five-second webcam countdown"]
  Setup --> QR["Scan QR and upload a photo"]
  Cam --> Local["YuNet and OpenCV check faces, light and blur"]
  QR --> Local
  Local --> Screen["NotSoSafety Vision Small screens content<br/>PP-OCRv4 reads visible text"]
  Screen --> Check{"Photo accepted?"}
  Check -->|Retake with reason| Setup
  Check -->|Accepted| Styles["Swipe left to browse, tap to select"]
  Styles --> Text["Add words if required and an optional caption"]
  Text --> Confirm{"Check time range and confirm paper"}
  Confirm -->|Retake| Setup
  Confirm -->|Confirm| Queue["Save job and queue it"]
  Queue --> AI["Gemini creates the selected artwork"]
  AI --> SVG["Trace and fit pen paths, add frame, estimate time"]
  SVG --> Plot["Warm up pen, draw and report progress"]
  Plot --> Finish["Complete the visit"]
  Plot -->|Stopped| Recovery["Check saved progress and ask the operator"]
```

1. **Frame the photo.** The landing sketch effect runs locally. Only People and Orientation appear in the postcard setup row. An upload and a camera capture go through the same screening step.
2. **Check the photo before paying for generation.** The server decodes and re-encodes the photo, checks faces, light and blur, then screens content and detected text. It can ask for a retake. Local detection can miss small text or faces. Browsing the gallery makes no Gemini requests.
3. **Pick one style.** A right-to-left drag exposes later cards. Drag back to see earlier ones. Tapping selects a card. The row accepts direct touch and mouse-style input from the Pi compositor. Style samples are saved references, so they can differ from the visitor's eventual drawing.
4. **Personalize and confirm.** Word sketching requires 1–20 characters. The optional caption is a separate field of up to 20 characters with top, bottom, left or right placement. The on-screen keyboard is English. Double-tap Shift to lock capitals, then tap once to return to lowercase. Check the paper and confirm before creating the job.
5. **Generate and draw.** In live mode the worker checks connectivity and requests the selected artwork from Gemini. The backend converts that image into pen paths. It estimates the actual plan before sending it to the NextDraw. The visitor screen polls the job for progress and recovery actions.

## Components and connections

The Pi runs three services. Next.js is the visitor’s entry point, the relay accepts the phone upload and FastAPI controls jobs. Trace a request in [time order](HLD.md) or [test just the local models](KIOSK-MODULES.md#local-checks).

```mermaid
flowchart TD
  Phone["Visitor phone"] --> Relay["Node upload relay · 3100"]
  Relay -->|Photo via /api/upload| UI["Chromium and Next.js · 8800"]
  UI -->|/api/kiosk| API["FastAPI · 8801"]
  API --> Wifi["NetworkManager"]
  API --> Checks["Local screening<br/>YuNet, OpenCV, NotSoSafety and PP-OCRv4"]
  Checks -->|Retake| UI
  Checks -->|Approved and confirmed| Store[("SQLite jobs and files")]
  API --> Stats[("Local analytics")]
  Store --> W["Queue worker"]
  W --> Prompts["Style recipe and subject rules"]
  Prompts --> Gemini["Gemini image API"]
  Gemini --> Paths["Trace, fit and plan SVG"]
  Paths --> Driver["NextDraw Python driver"]
  Driver --> USB["USB plotter"]
  W -->|Progress| Store
```

| Component | Where to look | What it owns |
| --- | --- | --- |
| Kiosk screens | [page.js](../frontend/app/page.js), [style.css](../frontend/app/style.css), [settings.js](../frontend/app/kiosk/settings.js) | Flow, orientation, camera, touch gestures, idle reset, countdown and captions |
| Visual feedback | [kiosk components](../frontend/app/kiosk/) | `art.js` and `Sketchy.js` draw UI artwork, `pencil.js` previews the live camera effect, `sound.js` supplies feedback and `Keyboard.js` edits text |
| API adapter | [api.js](../frontend/app/kiosk/api.js), [next.config.mjs](../frontend/next.config.mjs) | Maps API fields to screen state and forwards the kiosk and upload routes to local services |
| Upload | [UploadDialog.js](../frontend/app/kiosk/UploadDialog.js), [upload.js](../frontend/app/kiosk/upload.js), [relay](../frontend/upload-server/) | Pairs a phone with a kiosk session. In LAN mode both devices need network access to the relay. [Hosted HTTPS](PHONE-UPLOAD-RELAY.md) is an optional separate deployment |
| Connectivity | [WifiDialog.js](../frontend/app/kiosk/WifiDialog.js), [Wi-Fi](../backend/server/wifi.py), [network](../backend/server/network.py), [USB](../backend/plotter/connection.py) | Scans and switches Wi-Fi, checks Gemini reachability and detects the plotter. The camera check runs in the browser |
| Launcher and configuration | [run.py](../backend/server/run.py), [config](../backend/config/), [Pi startup](../deploy/pi/) | Starts the three local services, resolves paths and settings, and opens Chromium through desktop autostart |
| Validation | [api.py](../backend/server/api.py), [quality](../backend/server/photo_quality.py), [content](../backend/server/photo_screening.py), [text](../backend/server/photo_text.py) | FastAPI and Pydantic validate the request. Local models check the photo. The server validates style, words, caption, paper readiness and job identity |
| Queue and recovery | [workflow.py](../backend/server/workflow.py), [store.py](../backend/server/store.py) | Persists state in SQLite, serializes execution and handles recovery. A repeated identical job ID returns the prior job. A conflicting draft returns HTTP 409 |
| Gallery and prompts | [gallery.py](../backend/styles/gallery.py), [examples](../assets/styles/), [prompts](../backend/prompts/) | Holds IDs, levels, examples, timing baselines, composition rules and locked style instructions |
| Generation | [service.py](../backend/generation/service.py), [gemini.py](../backend/generation/gemini.py) | Sends the photo and selected instructions, saves the returned image, and records private generation details |
| Pen preparation | [artwork.py](../backend/svg/artwork.py), [preparation.py](../backend/svg/preparation.py), [SVG helpers](../backend/svg/) | Traces artwork, routes strokes, adds local text and branding, fits the page, and prepares physical passes |
| Hardware | [worker.py](../backend/plotter/worker.py), [plotter tools](../backend/plotter/) | Uses the NextDraw Python library for driver previews, USB movement, pause handling and verified progress. Inkscape is optional |
| Insights | [analytics.js](../frontend/app/kiosk/analytics.js), [on-device reports](ANALYTICS.md) | Separates visitor events and aggregate reports from private job files. Live and simulation figures are reported separately |
| Development | [Style Lab](../backend/lab/), [desktop](../backend/desktop/), [tools](../tools/), [experiments](../experiments/), [tests](../tests/) | Supports preset evaluation, desktop packaging, earlier generators and software tests outside the visitor flow |

## All 13 styles

The thumbnails below come from the saved gallery. The ID in each row is the value sent in the job's `style` field. **Simple and Complex describe gallery categories.** A Complex style can use one continuous route, and a Simple style can lift the pen many times.

### Simple · available on the Pi

| Example | Style and API ID | What the visitor sees | How the pen draws it |
| --- | --- | --- | --- |
| <img src="../assets/styles/continuous/preview.png" alt="Continuous line" width="110"> | **Continuous line** <br>`continuous` | A spare outline linking the face, hair and features. | Joins traced contours into one portrait route. Fine connecting lines and retracing may be visible. |
| <img src="../assets/styles/hatching/preview.png" alt="Crosshatching" width="110"> | **Crosshatching** <br>`hatching` | Short intersecting strokes create shadows, especially in hair and beards. | Traces separate strokes and reorders them to reduce travel with the pen lifted. |
| <img src="../assets/styles/words/preview.png" alt="Word sketching" width="110"> | **Word sketching** <br>`words` | The visitor’s chosen words follow facial contours with white space between features. | Traces the generated lettering outlines. Check spelling and legibility on the sample because generated letters can vary. |
| <img src="../assets/styles/contour/preview.png" alt="Clean contour" width="110"> | **Clean contour** <br>`contour` | Separate outlines emphasize the silhouette and major features. | Lifts between independent details, leaving intentional white gaps. |

### Complex · retained in the full build and backend

| Example | Style and API ID | What the visitor sees | How the pen draws it |
| --- | --- | --- | --- |
| <img src="../assets/styles/dithering/preview.png" alt="Dithering" width="110"> | **Dithering** <br>`dithering` | Small marks cluster in dark areas and spread out in highlights. | Retains tiny marks during tracing. Many short strokes can add time. |
| <img src="../assets/styles/ascii/preview.png" alt="ASCII" width="110"> | **ASCII** <br>`ascii` | Characters form light and dark areas. | Traces the generated character marks. The visitor does not supply a phrase. |
| <img src="../assets/styles/photo_qr/preview.png" alt="Photo QR art" width="110"> | **Photo QR art** <br>`photo_qr` | A square mosaic of dark cells suggests a QR code. | Resamples the generated image to a grid and fills dark cells. This is decorative artwork. Use the upload QR for phone transfers. |
| <img src="../assets/styles/spiral/preview.png" alt="Continuous wave spiral" width="110"> | **Continuous wave spiral** <br>`spiral` | Waves along a winding line vary with the shading. | Uses a single traced path or joins nearby pieces into one route. |
| <img src="../assets/styles/tsp/preview.png" alt="TSP portrait" width="110"> | **TSP portrait** <br>`tsp` | A dense angular line suggests a travelling-salesperson tour. | Connects traced segments into one route. The result has no guarantee of a mathematically optimal or crossing-free tour. |
| <img src="../assets/styles/voronoi/preview.png" alt="Voronoi mesh" width="110"> | **Voronoi mesh** <br>`voronoi` | Uneven polygon cells shrink in darker regions. | Traces cell boundaries as fine strokes. |
| <img src="../assets/styles/delaunay/preview.png" alt="Delaunay mesh" width="110"> | **Delaunay mesh** <br>`delaunay` | Triangles of different sizes describe the face. | Traces the illustrated edges and reorders separate paths. |
| <img src="../assets/styles/halftone/preview.png" alt="Circle halftone" width="110"> | **Circle halftone** <br>`halftone` | Larger circles create shadows and smaller ones leave highlights. | Keeps fine circle outlines and small details, often with many pen lifts. |
| <img src="../assets/styles/cmyk/preview.png" alt="CMYK crosshatching" width="110"> | **CMYK crosshatching** <br>`cmyk` | Cyan, magenta, yellow and black hatch marks overlap to suggest full colour. | Separates the visible inks into registered passes. Black runs first. Follow each pen prompt and keep the sheet fixed. |

### How styles become artwork

- New live jobs ask Gemini for the finished artwork. [The prompt compiler](../backend/prompts/compiler.py) combines the approved recipe with subject instructions. [The direct pattern recipes](../backend/prompts/kiosk-patterns.json) cover the six styles from Spiral through CMYK. Old jobs with a saved tonal guide retain a compatibility path.
- The image is saved before conversion. The tracer follows the marks Gemini actually drew. The software can join paths or split inks, but a generated mesh or letter may still differ from the ideal geometry or text.
- For a one-route portrait, the software joins disconnected contours with short bridges and walks the connected drawing. A frame, a caption and the warm-up can still require separate strokes. Other styles use driver reordering mode `2` to reduce pen-up travel.
- Gallery ranges come from [reference timings](../assets/styles/standard-style-timings.csv). Where a layout is missing, the code scales an A5 portrait reference. Groups get a wider range. After tracing, the driver estimates each actual pass. Neither estimate includes the entire visitor experience or waiting for a pen change.

## Paper, orientation and movement

Keep the **140 mm edge along the plotter base** for both options. Portrait is composed at 90 × 140 mm, then rotated into the same 140 × 90 mm machine area as Landscape. On the tested Pi the display rotates separately from the artwork.

The artwork is centred by its visible path bounds. The fit box is 70% of the space remaining after 8 mm margins on each side. A portrait postcard therefore has a maximum artwork box of **51.8 × 86.8 mm**. Proportions are preserved. Live Word sketching can stay smaller to avoid enlargement. The frame places Param at top right and Custom Katte at bottom centre.

| Driver setting | Value |
| --- | --- |
| Pen down / pen up / XY acceleration | 100% / 95% / 95% |
| Nominal stroke width | 0.35 mm |
| Start of each machine pass | Approximately two seconds for a 2.8 mm warm-up disk at the home corner |
| Registration | `KIOSK_POSTCARD_PAPER_REGISTRATION` takes measured X and Y errors in mm and clockwise degrees, comma-separated. See [calibration](KIOSK-MODULES.md#paper-registration) |

Secure the paper and warm-up tab and clear the arm path before confirming. A6 and postcard offsets are independent. The visitor preview omits the warm-up. The black pass includes the frame.

## Trace a job or recover it

The [API contract](API-CONTRACT.md) describes available fields and responses. These read-only calls show the configuration and gallery on a running kiosk.

```sh
curl -fsS http://127.0.0.1:8800/api/kiosk/config
curl -fsS 'http://127.0.0.1:8800/api/kiosk/styles?paper_size=POSTCARD&orientation=portrait&subjects=single'
```

| Stage | What to inspect |
| --- | --- |
| Before confirmation | `POST /api/kiosk/photo-check` checks the photo locally. The gallery uses saved previews. |
| Confirmation | `POST /api/kiosk/jobs` receives the draft UUID, accepted photo, choices and `paper_ready: true`. Only submit a live job with a prepared plotter. |
| Waiting and illustration | `GET /api/kiosk/jobs/{id}` reports `queued`, `creating` and `preparing`. The job folder contains the saved image and private generation metadata. |
| Pen plan | `portrait.svg` and `preview.png` show the composition. `pass-0.svg` and later passes contain machine coordinates. `profile.json` holds settings and `plan.json` records passes and estimates. |
| Drawing | `ready` leads to `drawing`. Live multi-pen work waits in `needs_pen` for the named pen. A successful finish reports `complete`. |
| Recovery | Use the actions offered for the current state via `POST /api/kiosk/jobs/{id}/action`. Wait for a pause or stop to take effect before touching the sheet. |

Resume only when a resumable state exists and the paper remains aligned. If the stop position is uncertain, restart on fresh paper. A saved image can be reused for drawing. Retrying a failed generation without a saved image can incur another API charge. See [plot recovery](KIOSK%20PLOT%20RECOVERY.md).

## Reproduce the postcard UI on a development machine

Follow [installation and model setup](DEPLOYMENT.md) first. In a shell with the Python environment active and Node dependencies installed, use these commands on Linux.

```sh
export NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1
export KIOSK_GENERATION=demo KIOSK_PLOTTING=simulate KIOSK_WIFI_MODE=simulation
npm --prefix frontend run build -- --webpack
python -m backend.server.run --production
```

Open <http://127.0.0.1:8800/?kiosk>. Try Single and Group in both orientations. Swipe to the last card, swipe back past the first, then tap it. A drag should never change the selected style. Check the word field and caption placement. The simulator uses saved artwork.

### Start and maintain the Pi

1. Keep the backend key in a private local `.env`. Only the backend needs `GEMINI_API_KEY`. Keep job storage outside the source release and back it up separately if needed. Job files can contain photos and text. The anonymous event database has a separate purpose.
2. On the installed Pi, the enabled `custom-katte-kiosk.service` launches the application. For a new installation, review the [application service template](../deploy/pi/custom-katte-kiosk.service) and [path and startup instructions](KIOSK-MODULES.md#startup-on-a-raspberry-pi). Keep existing device-specific paths on working systems. [The boot installer](../deploy/pi/install-kiosk-boot.sh) assumes this service and desktop auto-login already exist. Chromium waits for the page and API, then opens even if the readiness timeout elapses.
3. When using a named Next.js build directory, keep `KIOSK_NEXT_DIST_DIR` identical at build time and service startup. The tested Pi uses `.next-style-swipe-v4`. Build into a separate directory for the next update and retain the prior one until verified.
4. The tested display uses HDMI-A-1, a 270° display transform and an identity touch calibration. Adding another rotation to that touch device caused the earlier inversion. Recheck the four corners on different hardware before applying a calibration.
5. For maintenance, press **Ctrl+Alt+Q** on the physical keyboard to exit Chromium. Check both services with `systemctl --user is-active custom-katte-kiosk custom-katte-kiosk-browser`. Reopen with `systemctl --user start custom-katte-kiosk-browser`.

### Extend a style without changing the approved ones

Add a new style ID and recipe under [prompts](../backend/prompts/), supply gallery assets and timing data, and choose the routing and pen plan in [SVG preparation](../backend/svg/artwork.py). The [Simple allowlist](../backend/styles/gallery.py) controls postcard visibility. Keep existing recipes locked. Test solo and group, both orientations, gallery estimates, saved-job recovery and actual legibility before publishing a new preset.

Run `python -m unittest discover -s tests -p 'test_*.py'` and `node --test frontend/upload-server/relay.test.mjs` from the repository root. A real pen test is a separate operator-supervised step.
