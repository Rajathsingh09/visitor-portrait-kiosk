# High-level design

[Build the demo](DEPLOYMENT.md) · [Visitor walkthrough](POSTCARD-KIOSK.md) · [Module guide](KIOSK-MODULES.md) · [API fields](API-CONTRACT.md)

## Follow a live Crosshatching request

Read down the diagram in time order. The first round trip answers “Can we use this photo?” The second creates a job after the visitor chooses a style and confirms. From then on, the screen asks for progress by job ID while the worker prepares and draws the portrait.

```mermaid
sequenceDiagram
  participant UI as Next.js
  participant API as FastAPI
  participant Local as Local checks
  participant W as Job worker
  participant AI as Gemini
  participant P as NextDraw
  UI->>API: POST /photo-check with photo and subject mode
  API->>Local: Normalize with Pillow
  Note over Local: YuNet finds faces and OpenCV checks quality
  Note over Local: NotSoSafety Vision Small screens content
  Note over Local: PP-OCRv4 reads text for local rules
  Local-->>API: Decision or model error
  alt Photo rejected or screening unavailable
    API-->>UI: Retake reason or operator message
  else Photo accepted
    API-->>UI: Approval and face count
    Note over UI: Visitor picks Crosshatching and confirms
    UI->>API: POST /jobs with ID, photo, hatching and layout
    API->>API: Validate, check approval and save in SQLite
    API-->>UI: Job ID and state
    W->>W: Take queued job and check readiness
    W->>AI: Accepted photo and compiled recipe
    AI-->>W: Illustration
    W->>W: Save image, trace paths and fit postcard
    W->>P: Preview SVG in driver
    P-->>W: Estimated time and travel
    W->>P: Run physical pass over USB
    P-->>W: Completion or interruption
    W->>API: Update shared job state through SQLite
    UI->>API: GET /jobs/{id}
    API-->>UI: State, estimate, preview and available actions
  end
```

The diagram shows a successful live job after confirmation. The browser polls throughout the job. The worker and API read and write the same [store](../backend/server/store.py). The preview call runs in the Python driver without sending motion commands. Only the live pass moves the pen.

## Try one stage at a time

- **Local screening** runs for the webcam and phone. See [the decision tree and thresholds](KIOSK-MODULES.md#local-checks) to reproduce a retake.
- **Demo generation** loads a saved style example. Live generation sends the accepted image to Gemini. See [how the recipe is assembled](../README.md#how-the-kiosk-keeps-a-style-consistent).
- **Simulated plotting** exercises the screen with no machine movement. Live plotting needs a checked USB connection before a new paid job can proceed.

## Boundaries

- Prompts and secrets stay in the backend. The visitor supplies a style ID and validated inputs, never an arbitrary prompt or provider URL.
- Gemini artwork is saved as returned. SVG conversion and route preparation produce separate files and do not replace the raster artwork.
- Static gallery examples live in `assets/styles`. Runtime visitor files live in the configured data directory, not inside the source assets.
- Queue state survives process restarts in SQLite. A job UUID is an idempotency key. Re-submitting an identical job does not create a second generation. Different inputs with the same UUID are rejected.
- A drawing process has exclusive ownership. Recovery cannot assume a trustworthy position after a power cut. It waits for operator action when completion or a resume point is unverified.
- Until [expiry](DEPLOYMENT.md#local-file-retention), saved illustrations and plans can be reused without API calls. No automatic paid retry is introduced.

The postcard screen shows four styles. The full catalogue contains 13 styles. Gemini produces the finished artwork for every new live kiosk job, including Spiral, TSP, Voronoi, Delaunay, Halftone and CMYK. Python traces those marks, including the visible inks for CMYK, into pen paths. The Style Lab retains the previous tonal-guide and offline experiments. The JSON registry holds the locked revisions for One line, Clean contours and Cross-hatching. Word Sketch uses its own template.

## Deployment

The [launcher](../backend/server/run.py) starts the Next.js site on port 8800 and FastAPI on port 8801. Both listen locally. The browser uses relative URLs under `/api/kiosk`. Next.js forwards them to Python. The backend reads its own key from local settings.

The phone upload relay runs with the kiosk on port 3100. Its short-lived upload page is available over local Wi-Fi. Kiosk-only session collection stays on loopback, through a same-origin `/api/upload` proxy. The accepted photo follows the existing local preflight before job confirmation.

For wiring and file locations, see [components and connections](POSTCARD-KIOSK.md#components-and-connections). For boot and paper setup, use the [Pi service guide](KIOSK-MODULES.md#startup-on-a-raspberry-pi).
