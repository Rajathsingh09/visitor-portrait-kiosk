# Project guide

For the current Raspberry Pi visitor flow, build flags, hardware settings and examples of all 13 styles, see the [postcard kiosk guide](POSTCARD-KIOSK.md). This page covers the internal request flow and prompt history.

## Follow one request

1. The frontend submits a style ID, paper/orientation, solo/group selection, photo and optional text.
2. `backend/server/api.py` validates the request and stores a persistent job.
3. `backend/server/workflow.py` owns the queue.
4. `backend/prompts/compiler.py` composes the recipe from backend JSON. Word input is literal data, limited to 20 characters including spaces; supported scripts are English, Hindi and Kannada.
5. `backend/generation/service.py` sends the original photo to Gemini and records the actual prompt, hash, model, seed, usage and duration privately.
6. `backend/svg/artwork.py` saves Gemini's image unchanged, then converts it into SVG paths. Layout and time estimation operate on those paths.
7. `backend/plotter/worker.py` handles simulation or authorised hardware execution in its own process.

```mermaid
flowchart LR
  UI[Next.js kiosk] --> API[FastAPI / persistent job queue]
  API --> P[JSON prompt composer]
  P --> G[Gemini image generation]
  G --> I[Original image saved unchanged]
  I --> S[Python SVG conversion / 70% fit]
  S --> E[NextDraw time estimate]
  E --> D[Confirmed drawing / saved progress]
```

## Prompt files

`backend/prompts/common.json` contains one shared photo paragraph for One line, Clean contours, Cross-hatching and Dithering. `subjects.json` contains the group arrangement rule and the single-person suffix. `styles/<id>.json` contains each style's drawing instructions. `compiler.py` uses `registry.py` to combine those sections.

`kiosk-patterns.json` contains the direct Gemini recipes for Spiral, TSP, Voronoi, Delaunay, Halftone and CMYK. The Style Lab can still use `tone-guide.json` with the earlier local pattern generators.

The active One line and Clean contours prompts are locked to their approved recent exe revisions. One line keeps any visible bindi on the continuous path with a subtle connection. Paper fit and drawing estimates are calculated from the SVG. Cross-hatching retains its Style Refiner prompt. The source fields in the style JSON record the earlier Style Refiner reference, with its artwork and SVGs in `assets/styles/style-refiner-20261214/`.

`styles/words.json` is the **unchanged recent exe Word Sketch preset**. Its historical approved artwork and its current runtime template are different fields; the current general-purpose lettering result remains a candidate requiring visual review. No CR7-specific branch is used for visitor input. The API key is only a credential: it does not store prompts or remember artistic instructions.

The Style Lab reads each style's enhancement instructions from the same registry. The desktop One line recipe lives in `styles/continuous.json` with its group instructions in `subjects.json`. The desktop lettering and Style Lab word enhancement options use `text-art.json`. Earlier copies are in `experiments/prompt-history/`.

## Artwork and visitor state

The original capture, original generated image, final SVG and pen preview are separate files. `generation.json` is private provenance and is not a visitor-downloadable asset. Prompt violations remain visible; do not add image cleanup or automatic colour conversion.

The default data directory is `data/`, ignored by Git. Set paths in the root `.env` or process environment. Relative paths resolve against the project root. Copy saved material into the chosen data/library location explicitly when needed; no other chat's output directory is silently used.

All 13 saved examples are packaged under `assets/styles/`. The six pattern styles use their existing examples and benchmark ranges until new direct outputs are measured. New kiosk jobs trace the finished Gemini image. CMYK traces the four visible inks as separate passes. In-progress jobs with saved tonal guides can still complete with their original recipes.

## Frontend handoff

The artist can edit `frontend/app/` without editing Python. Keep the API contract in [API-CONTRACT.md](API-CONTRACT.md). The app exposes IDs, labels, images and timing/status data, never credentials or prompt text. The separate developer Style Lab intentionally shows instructions for local development and is not launched by the visitor kiosk.

See [HLD](HLD.md), [LLD](LLD.md), [confirmed decisions](KIOSK-DECISIONS.md) and [deployment](DEPLOYMENT.md). Desktop and Style Lab launchers live in `launchers/`. Run developer tools from the project root with `python -m tools.<name>`. Older Python aliases are under `tools/compat/`. The kiosk still starts with `python -m backend.server.run`.
