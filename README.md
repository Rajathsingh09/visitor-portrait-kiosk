# Custom Katte · Visitor Portrait Kiosk

![From photo to paper. A NextDraw pen traces a portrait from the kiosk’s continuous-line gallery.](docs/references/kiosk-cover.svg)

**A visitor takes a photo and leaves with a portrait drawn in ink.** Visitors choose a style on a Raspberry Pi 4B touchscreen and watch a [Bantam Tools NextDraw 8511](https://bantamtools.com/products/bantam-tools-nextdraw-8511) sketch them on a 140 × 90 mm postcard. Gemini illustrates the photo. Python turns the illustration into SVG paths that guide the pen.

[Build your first postcard](docs/DEPLOYMENT.md) · [Compare styles](#one-face-four-ways-to-draw-it) · [Trace a request](docs/HLD.md) · [Find a module or error](docs/KIOSK-MODULES.md)

## From a photo to a postcard

Imagine choosing **Crosshatching**. The short lines you see in the gallery are an example. The Pi checks your photo first. Once you confirm, Gemini illustrates **your** features in that style. The Pi then works out where the pen should touch the paper, lift and move to the next line.

```mermaid
flowchart TD
  Camera["Webcam"] --> UI["Next.js touchscreen"]
  Phone["Phone via QR"] --> UI
  subgraph Local["Raspberry Pi · local photo checks"]
    Clean["FastAPI and Pillow<br/>Rotate and remove metadata"] --> Face["YuNet finds faces<br/>OpenCV measures light and blur"]
    Face --> Safety["NotSoSafety Vision Small checks content<br/>PP-OCRv4 reads text for local rules"]
  end
  UI --> Clean
  Safety --> OK{"Photo accepted?"}
  OK -->|Retake with reason| UI
  OK -->|Yes| Choose["Choose a style and confirm"]
  Choose -->|Live generation| AI["Gemini image API<br/>Photo + style recipe"]
  Choose -->|Demo| Example["Saved illustration"]
  AI --> Plan["Python on the Pi<br/>Trace SVG, fit to paper and estimate time"]
  Example --> Plan
  Plan -->|Simulated| Screen["Preview and simulated progress"]
  Plan -->|Live| Pen["NextDraw 8511 over USB<br/>Ink on paper"]
  classDef cloud fill:#fff1df,stroke:#b6641b,color:#432105
  classDef device fill:#e3f5ee,stroke:#337455,color:#14392c
  class AI cloud
  class Clean,Face,Safety,Plan device
```

**Try it without a camera, API key or plotter.** The [setup guide](docs/DEPLOYMENT.md) starts the kiosk and walks a [sample photo](assets/styles/sample.png) through the same local checks. The demo uses saved art, so you can inspect a preview and the actual SVG before spending anything on generation.

## What the Pi checks before Gemini

**Three model families run locally on the CPU.** The camera and phone upload use the same checks. A retake or a photo check makes zero paid Gemini calls. The kiosk requests artwork only after the visitor confirms a valid job in Gemini mode.

| Visitor question | What runs on the Pi | Why it matters |
| --- | --- | --- |
| Can the kiosk see me? | [YuNet through OpenCV](backend/server/photo_quality.py) locates faces. Solo checks the face nearest the centre. Group checks every detected face. | The visitor can reframe before paying. A pass cannot confirm that every group member was detected. |
| Is my face clear enough? | OpenCV measures brightness and edge sharpness in 96 × 96 patches. | A dark or blurred face gets a specific retake message. This uses pixel measurements. |
| Is the picture suitable? | [NotSoSafety Vision Small](backend/server/photo_screening.py) runs locally with ONNX Runtime. | It flags possible explicit, violent or graphic imagery for a retake. |
| Is there private text in the background? | [PP-OCRv4](backend/server/photo_text.py) detects and reads text with two ONNX models from RapidOCR. Local rules flag likely credentials, IDs, card numbers and instruction-like text. | A visitor can hide a badge or screen. OCR can miss small or unfamiliar text. |

Pillow corrects orientation and strips EXIF metadata. The Pi preloads the content and OCR models in the background. If a required model cannot run, the kiosk stops the new request and asks for operator help. **Local screening and online illustration are separate.** Demo uses saved art. Gemini generation sends the accepted image to Google even if pen movement is simulated.

For example, if a face in a group is too dark, the visitor can move into better light and retake the photo. The [local check walkthrough](docs/KIOSK-MODULES.md#local-checks) shows the thresholds, what happens if a model is missing and how to run this step by itself.

## One face, four ways to draw it

These are the **four Simple styles** on the postcard kiosk. Select a portrait to inspect its SVG. The link below each sample opens the recipe, followed by the seed sent to Gemini.

| [Continuous line](assets/styles/continuous/preview.png) | [Clean contour](assets/styles/contour/preview.png) | [Crosshatching](assets/styles/hatching/preview.png) | [Word sketching](assets/styles/words/preview.png) |
| :---: | :---: | :---: | :---: |
| [![Continuous line sample](assets/styles/continuous/preview.png)](assets/styles/continuous/reference.svg) | [![Clean contour sample](assets/styles/contour/preview.png)](assets/styles/contour/reference.svg) | [![Crosshatching sample](assets/styles/hatching/preview.png)](assets/styles/hatching/reference.svg) | [![Word sketching sample](assets/styles/words/preview.png)](assets/styles/words/reference.svg) |
| One connected portrait path | Separate outlines for each feature | Short, widely spaced shadows | Letters follow the subject’s shape |
| [`continuous`](backend/prompts/styles/continuous.json) · 1101 | [`contour`](backend/prompts/styles/contour.json) · 1102 | [`hatching`](backend/prompts/styles/hatching.json) · 1103 | [`words`](backend/prompts/styles/words.json) · 1104 |

The saved [Continuous line SVG](assets/styles/continuous/reference.svg) contains **one portrait path**. The [Crosshatching SVG](assets/styles/hatching/reference.svg) contains **1,272 paths**. The first needs a route through the features. The second needs an efficient order for hundreds of short strokes. The counts and drawing time change with each photo.

<details>
<summary><strong>See the other nine styles in the full gallery</strong></summary>

The full kiosk also offers these Complex styles. Each ID links to the instructions used for new live jobs. The last six share a [pattern recipe file](backend/prompts/kiosk-patterns.json) with a separate entry per ID.

| [Dithering](assets/styles/dithering/preview.png) | [ASCII](assets/styles/ascii/preview.png) | [Photo QR art](assets/styles/photo_qr/preview.png) |
| :---: | :---: | :---: |
| [![Dithering sample](assets/styles/dithering/preview.png)](assets/styles/dithering/reference.svg) | [![ASCII sample](assets/styles/ascii/preview.png)](assets/styles/ascii/reference.svg) | [![Photo QR art sample](assets/styles/photo_qr/preview.png)](assets/styles/photo_qr/reference.svg) |
| Isolated marks leave highlights open. | Character density creates the shadows. | Square cells form a decorative portrait. |
| [`dithering`](backend/prompts/styles/dithering.json) | [`ascii`](backend/prompts/styles/ascii.json) | [`photo_qr`](backend/prompts/styles/photo_qr.json) |

| [Wave spiral](assets/styles/spiral/preview.png) | [TSP portrait](assets/styles/tsp/preview.png) | [Circle halftone](assets/styles/halftone/preview.png) |
| :---: | :---: | :---: |
| [![Wave spiral sample](assets/styles/spiral/preview.png)](assets/styles/spiral/reference.svg) | [![TSP portrait sample](assets/styles/tsp/preview.png)](assets/styles/tsp/reference.svg) | [![Circle halftone sample](assets/styles/halftone/preview.png)](assets/styles/halftone/reference.svg) |
| Waves vary along a single spiral. | An angular path grows denser in shadow. | Circle size controls the tone. |
| [`spiral`](backend/prompts/kiosk-patterns.json) | [`tsp`](backend/prompts/kiosk-patterns.json) | [`halftone`](backend/prompts/kiosk-patterns.json) |

| [Voronoi mesh](assets/styles/voronoi/preview.png) | [Delaunay mesh](assets/styles/delaunay/preview.png) | [CMYK crosshatching](assets/styles/cmyk/preview.png) |
| :---: | :---: | :---: |
| [![Voronoi mesh sample](assets/styles/voronoi/preview.png)](assets/styles/voronoi/reference.svg) | [![Delaunay mesh sample](assets/styles/delaunay/preview.png)](assets/styles/delaunay/reference.svg) | [![CMYK crosshatching sample](assets/styles/cmyk/preview.png)](assets/styles/cmyk/reference.svg) |
| Small polygon cells define dark areas. | Triangles get smaller near detail. | Four inks use separate registered passes. |
| [`voronoi`](backend/prompts/kiosk-patterns.json) | [`delaunay`](backend/prompts/kiosk-patterns.json) | [`cmyk`](backend/prompts/kiosk-patterns.json) |

Photo QR art is decorative. The phone upload QR is a separate, functional code. The saved examples are visual references, and some pattern samples predate the current direct Gemini recipes. See the [illustrated catalogue](docs/POSTCARD-KIOSK.md#all-13-styles) for how each style reaches the pen.

</details>

## How the kiosk keeps a style consistent

A visitor chooses a **style ID** such as `hatching`. The server owns the corresponding drawing instructions. The same ID connects the gallery example, the Gemini request and the SVG conversion. Browsing examples makes zero Gemini calls. A confirmed live job requests only the selected artwork.

### Follow one Crosshatching portrait

| Step | What stays consistent | What changes with the visitor |
| --- | --- | --- |
| **1 · Likeness** | The [portrait instructions](backend/prompts/common.json) ask for the visible hairline, beard, expression and facial proportions on white. | The accepted photo supplies the identity. |
| **2 · Composition** | The [subject rules](backend/prompts/subjects.json) keep solo and group framing separate. | Group mode asks for everyone, including people near the edges, in their original arrangement. |
| **3 · Marks** | The [Crosshatching recipe](backend/prompts/styles/hatching.json) requests gaps of at least four stroke widths and reserves crossing lines for the deepest shadows. | The subject’s features determine where those shadows belong. |
| **4 · Verification** | The [registry](backend/prompts/registry.py) compares the assembled text with its approved SHA-256 hash. A mismatch stops the request before generation. | Solo and group have different approved hashes. Both use seed `1103`. |
| **5 · Paper** | The [SVG planner](backend/svg/artwork.py) fits the drawing, adds the frame and prepares a black pen pass. | The selected orientation, caption and traced strokes determine the final SVG and estimate. |

**The saved sample shows visitors the style. The uploaded photograph is the image sent to Gemini.** In the live kiosk the sample image stays in the gallery. There is no model fine-tuning step.

<details>
<summary>How the 13 recipes differ and what a seed can reproduce</summary>

| Styles | How the server builds the request |
| --- | --- |
| Continuous line, Clean contour, Crosshatching | [Approved JSON recipes](backend/prompts/styles/) with a seed and separate solo and group hash checks. [Crosshatching’s approval record](backend/prompts/locks/crosshatching-reference.json) also preserves the chosen light density. |
| Word sketching | The [word template](backend/prompts/styles/words.json) inserts 1–20 characters and the detected language through [one literal substitution](backend/prompts/words.py). Group framing is added separately. Seed `1104` stays fixed. The optional caption is drawn locally. |
| Dithering, ASCII, Photo QR art | Individual recipes specify the marks and density. The [generation service](backend/generation/service.py) adds group instructions when needed. No fixed seed is sent. |
| Spiral, TSP, Voronoi, Delaunay, Halftone, CMYK | The [direct pattern recipes](backend/prompts/kiosk-patterns.json) combine a shared introduction, solo or group framing and the selected pattern. No fixed seed is sent. The earlier local pattern path remains for legacy jobs. |

</details>

A hash checks the **instructions**. A seed helps the model repeat a **style**. Neither guarantees identical pixels, correct lettering or a perfect likeness. To draw an exact repeat, reuse the saved machine pass with the same profile and paper alignment. To investigate a difference, compare the job records below.

## Inside a Gemini request

The [Python client](backend/generation/gemini.py) uses `requests.post` to call `v1beta/models/gemini-3.1-flash-image:generateContent`. It reads the API key on the backend and sends it in the `x-goog-api-key` header. The browser receives the style metadata and job result.

<details>
<summary><strong>Show the Crosshatching request body</strong> · text and image data abbreviated</summary>

```json
{
  "systemInstruction": {
    "parts": [{ "text": "<approved solo or group Crosshatching instructions>" }]
  },
  "contents": [{
    "role": "user",
    "parts": [
      { "text": "Create the finished artwork from this photograph, following all supplied drawing instructions." },
      { "inlineData": { "mimeType": "image/jpeg", "data": "<base64 photo>" } }
    ]
  }],
  "generationConfig": {
    "responseModalities": ["TEXT", "IMAGE"],
    "imageConfig": { "aspectRatio": "1:1", "imageSize": "1K" },
    "seed": 1103
  }
}
```

The client encodes the photo at JPEG quality 95. Every style requests a square 1K illustration. Paper orientation is applied later, so portrait and landscape use the same illustration settings. The client sets a 15-second connection timeout and a 180-second read timeout.

</details>

## From illustration to pen strokes

Gemini returns an image. To draw it, the kiosk needs coordinates in millimetres. The [tracer](backend/svg/artwork.py) follows the marks in the image. The planner fits those paths onto the chosen sheet, adds the frame and prepares a file for each pen pass.

| Open this file | What to look for |
| --- | --- |
| `gemini.png` | The illustration returned by Gemini. Check the likeness and hatching here first. |
| `preview.png` and `portrait.svg` | The visible marks after tracing and layout. Zoom in on the SVG to inspect the strokes. |
| `pass-0.svg` and `plan.json` | The first machine pass and the plan with the driver’s time estimates. |

The [local cleanup policy](docs/DEPLOYMENT.md#local-file-retention) limits how long these job files remain available on the current branch. The saved gallery examples are separate.

## The machine behind the postcard

| [Bantam Tools NextDraw 8511](https://bantamtools.com/products/bantam-tools-nextdraw-8511) | The pen carriage |
| :---: | :---: |
| [![NextDraw 8511 with the full arm and pen holder visible](https://bantamtools.com/cdn/shop/files/1_43a09f41-c613-4f3f-acff-4dfd5776e1a2.jpg?v=1750784721&width=1946)](https://bantamtools.com/products/bantam-tools-nextdraw-8511) | [![Close-up of the NextDraw pen writing on paper](https://bantamtools.com/cdn/shop/files/9_c8bb4442-1b90-498b-a487-c9448cdf7693.jpg?v=1750784721&width=1946)](https://bantamtools.com/products/bantam-tools-nextdraw-8511) |

*Product photos by [Bantam Tools](https://bantamtools.com/products/bantam-tools-nextdraw-8511). The portraits above are the kiosk’s own saved examples.*

The Raspberry Pi connects to the plotter over USB. The [Python worker](backend/plotter/worker.py) uses the [NextDraw Python API](https://bantam.tools/nd_py/) to load each SVG with `plot_setup()`. It first runs `plot_run()` in preview mode to calculate time, distance and pen lifts without opening a serial port. For a confirmed live job, the worker opens the selected USB port and runs the same plan on paper. Inkscape is optional.

## What the pen does

**Continuous line** joins disconnected contours with short bridges and follows them as one route. Spiral and TSP also target a single portrait stroke. **Multi-stroke styles** use driver reordering mode `2` to shorten pen-up travel. The warm-up, frame and optional caption are separate from the portrait path.

| Physical decision | Setting |
| --- | --- |
| Paper | Postcard stock stays in one position with the 140 mm edge along the plotter base. Software rotates the portrait layout. |
| Fit | Centre the visible artwork inside 70% of the available width and height after 8 mm margins. Preserve proportions. |
| Pen | Warm up for about two seconds at the home corner. The black pass includes the Param and Custom Katte frame. |
| Motion | 100% drawing speed · 95% pen-up speed · 95% XY acceleration |
| Timing | The gallery starts with reference timings. After three matching runs, it uses their median to update the range. The driver estimates the final SVG. The finished job records actual plot time separately from Gemini and SVG processing. |

A saved drawing can be restarted on fresh paper. Resume only when the job has usable progress and the sheet is still aligned. See [interrupted plots](docs/KIOSK%20PLOT%20RECOVERY.md) and [on-device analytics](docs/ANALYTICS.md).

## Run the demo

Start with the [step-by-step installation](docs/DEPLOYMENT.md). After the build, open [the local kiosk](http://127.0.0.1:8800/?kiosk). You can use the camera or [run the sample from a terminal](docs/DEPLOYMENT.md#verify-a-sample-portrait). Both paths exercise the backend.

| Build | Visitor options |
| --- | --- |
| `NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1` | Four Simple styles, fixed 140 × 90 mm paper, Single or Group, Portrait or Landscape |
| Flag omitted | All 13 styles through the pace selector, A6 by default with A5 and A4 available |

**Three ways to test.** Start with saved art and simulated motion. Then try Gemini with simulated motion to judge the illustration. Finally, connect the NextDraw for a supervised print. [Compare modes and costs](docs/KIOSK-MODULES.md#choose-a-test-mode).

## How Next.js connects to the plotter

The [launcher](backend/server/run.py) starts Next.js, Uvicorn and the upload relay. It passes the Gemini key only to Python. The kiosk opens at **[127.0.0.1:8800](http://127.0.0.1:8800/)**. These are the default mappings in [`next.config.mjs`](frontend/next.config.mjs).

| Browser request | Forwarded destination | Build setting |
| --- | --- | --- |
| `/api/kiosk/styles` | `http://127.0.0.1:8801/api/kiosk/styles` | `KIOSK_API_ORIGIN` |
| `/api/upload/…` | `http://127.0.0.1:3100/…` | `KIOSK_UPLOAD_ORIGIN` |

The frontend reads `GET /styles`, checks the capture with `POST /photo-check`, and submits `POST /jobs` after confirmation. It polls `GET /jobs/{id}` every 750 ms. These routes share the `/api/kiosk` prefix. The [API contract](docs/API-CONTRACT.md) covers the response fields and operator actions.

[Follow the live request and response diagram](docs/HLD.md) · [Explore every component](docs/KIOSK-MODULES.md) · [See the visitor screens and all 13 styles](docs/POSTCARD-KIOSK.md)

<details>
<summary>Libraries and their responsibilities</summary>

| Layer | Library and configuration | Job in the kiosk |
| --- | --- | --- |
| Touchscreen | [Next.js 16.5.1, React and React DOM 19.2.7](frontend/package.json) | The [App Router page](frontend/app/page.js) runs as a client component. React manages capture, swiping, selection, confirmation and progress. The [camera effect](frontend/app/kiosk/pencil.js) runs locally. |
| Browser requests | [Native `fetch` adapter](frontend/app/kiosk/api.js) and [Next.js rewrites](frontend/next.config.mjs) | The browser calls relative URLs. Next.js forwards them to local services. The frontend has no Gemini key or USB connection. |
| Phone input | [`qrcode-generator` 1.4.4](frontend/app/kiosk/UploadDialog.js) and a [Node relay](frontend/upload-server/) | The kiosk displays a session QR and polls for the upload. In local mode the phone needs access to the same network. [Hosted HTTPS](docs/PHONE-UPLOAD-RELAY.md) is optional. |
| Backend | [FastAPI, Pydantic and Uvicorn](backend/server/api.py) with [SQLite](backend/server/store.py) | Checks input, rejects poor photos locally, saves jobs and handles retries. An identical resubmission with the same job ID returns the existing job. |
| Drawing | [OpenCV and the NextDraw Python API](backend/requirements.txt) | [SVG preparation](backend/svg/) converts the image into paths. The driver reports distance, pen lifts and elapsed time. |

</details>

<details>
<summary>When two portraits look different</summary>

| Compare these private job files | What they tell you |
| --- | --- |
| `generation.json` | Did the source photo, style ID, subject mode, model, seed, prompt version or final prompt hash change? The record also includes generation duration and estimated cost. |
| `gemini.png` and `preview.png` | Was the detail already missing from Gemini’s image, or did it disappear when the image became pen strokes? |
| `portrait.svg`, `pass-0.svg` and `profile.json` | Did the page composition, machine coordinates or motion settings change? `plan.json` records the passes and driver estimates. |

The [prompt regression tests](tests/test_backend_structure.py) compare compiled instructions against [saved hashes](tests/fixtures/prompt-hashes.json) and test the six direct pattern requests separately. The [Style Lab](backend/lab/) lets a developer inspect results outside the visitor flow.

</details>

<details>
<summary><strong>Developer tools, repository map and checks</strong></summary>

Open [VisitorPortrait.code-workspace](VisitorPortrait.code-workspace) in VS Code. The [project guide](docs/START_HERE.md) covers prompt history, source locations and the frontend handoff.

| Folder | Contents |
| --- | --- |
| [frontend](frontend/) | Visitor screens, keyboard, Wi-Fi dialog, upload relay and developer Style Lab UI |
| [backend](backend/) | Configuration, API, local checks, generation, SVG conversion, queue, plotter and analytics |
| [assets](assets/) | Saved gallery examples, vector references, fonts and icons |
| [deploy/pi](deploy/pi/) | Chromium kiosk startup, desktop integration and operator exit shortcut |
| [launchers](launchers/) | Desktop Studio, Style Lab and packaging entry points |
| [tools](tools/) and [experiments](experiments/) | Release utilities, older generators and previous prompt trials |
| [tests](tests/) and [docs](docs/) | Fixtures, software checks, architecture and operator guides |
| `data/` | Local job files and databases, excluded from Git. Keep visitor images and generation records private. |

```sh
python -m unittest discover -s tests -p 'test_*.py'
node --test frontend/upload-server/relay.test.mjs
python -m backend.lab.server --port 8783
```

The last command starts the separate developer Style Lab. The older `python -m kiosk.run` entry point still launches the kiosk. [Desktop setup](docs/DEPLOYMENT.txt) covers the Windows, Mac and Pi launchers.

</details>

## Project links

[Team on GitHub](https://github.com/iria-param) | [How to publish one project to three repositories](docs/THREE-REPOSITORY-PUSH.md)

## License and credits

Param and the Custom Katte contributors release the original source code, sketch prompts and documentation under the [MIT License](LICENSE). You may use them in personal and commercial projects. Keep the copyright and permission notice with copies or substantial portions of the software.

The license covers original project work. Third-party libraries, [fonts](assets/fonts/), the [YuNet model](assets/models/yunet-LICENSE.txt) and external services retain their own terms. The sample photograph, portrait examples, brand marks, design assets and linked Bantam Tools product photography are shown for reference. Check the rights to those materials before reusing them in your own product.
