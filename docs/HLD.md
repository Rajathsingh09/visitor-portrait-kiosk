# High-level design

The kiosk is one local Next.js frontend and one Python/FastAPI backend. Rust is not part of the stack. The frontend communicates through a same-origin `/api/kiosk` proxy. The backend owns credentials, prompt composition, generation, durable jobs, conversion and plotter access.

```mermaid
flowchart TD
  V[Visitor screens / webcam] --> A[FastAPI validation]
  A --> J[SQLite job store / single queue owner]
  J --> C[Backend JSON prompt registry]
  C --> G[Gemini client]
  G --> F[Original image / private provenance]
  F --> S[SVG conversion / layout]
  S --> P[Saved SVG / motion profile / estimate]
  P --> W[Isolated NextDraw worker]
  W --> R[Progress checkpoint / completion]
  R --> J
  J --> V
  L[Developer Style Lab] --> C
  L --> S
```

Responsibilities are separated by folders in the root README. The kiosk does not import the legacy `portrait_style_test` module. The original module names remain as compatibility adapters to the canonical packages.

## Boundaries

- Prompts and secrets stay in the backend. The visitor supplies a style ID and validated inputs, never an arbitrary prompt or provider URL.
- Gemini artwork is saved as returned. SVG conversion and route preparation produce separate files and do not replace the raster artwork.
- Static gallery examples live in `assets/styles`. Runtime visitor files live in the configured data directory, not inside the source assets.
- Queue state survives process restarts in SQLite. A job UUID is an idempotency key. Re-submitting an identical job does not create a second generation; different inputs with the same UUID are rejected.
- A drawing process has exclusive ownership. Recovery cannot assume a trustworthy position after a power cut. It waits for operator action when completion or a resume point is unverified.
- Saved illustrations and plans can be reused without API calls. No automatic paid retry is introduced.

The visitor catalogue contains 13 styles. Gemini produces the finished artwork for every new live kiosk job, including Spiral, TSP, Voronoi, Delaunay, Halftone and CMYK. Python traces those marks, including the visible inks for CMYK, into pen paths. The Style Lab retains the previous tonal-guide and offline experiments. The JSON registry holds the locked revisions for One line, Clean contours and Cross-hatching. Word Sketch uses its own template.

## Deployment

Use loopback networking, the configured data directory and a local backend key. This checkout defaults to web port 8800 and API port 8801, separate from the Desktop master's ports. Mac Mini and Raspberry Pi remain deployment targets requiring device acceptance tests; this change does not claim certification on either device.

The phone upload relay runs with the kiosk on port 3100. Its short-lived upload page is available over local Wi-Fi. Kiosk-only session collection stays on loopback, through a same-origin `/api/upload` proxy. The accepted photo follows the existing local preflight before job confirmation.
