# Low-level design

## Prompt composition

`backend/prompts/registry.py` reads `catalog.json`, `common.json`, `subjects.json` and `styles/<id>.json`. Style IDs are checked against the registry before opening a file. Each direct style lists common sections in order and supplies its artistic instructions. The selected single/group context is applied once. Locked instructions are checked against their recorded composed-text SHA-256.

`compiler.py` exposes `comparison_prompts(data)` to the Style Lab and generation service. Word Sketch uses `words.py`: normalize text, validate language and the 20-character limit, insert JSON-quoted literal text in a single substitution pass. Its existing `styles/words.json` file was preserved byte-for-byte. A template-looking visitor input cannot trigger another template substitution.

Hashes for all 13 styles, both subject modes and the two trial phrases are stored in `tests/fixtures/prompt-hashes.json`. They verify 52 compiled prompts against the accepted revisions. The three source reference hashes are also recorded with the Style Refiner batch. Guide-based styles read `tone-guide.json` as a separate request.

## Generation

`generation/service.py` composes the prompt, calls `generation/gemini.py` once and returns the original image plus private metadata: style ID, prompt/version/hash, configured model, seed, source hash, usage and elapsed API time. The existing Gemini model and per-style seed settings are preserved; seeds do not guarantee identical artwork.

`svg/artwork.generate` skips an existing saved image, writes `gemini.png` without image enhancement and writes `generation.json` atomically. The private record is not an API-downloadable asset. Generation failures are not retried automatically.

## Conversion and layout

`svg/preparation.py` contains shared raster-to-path functions, dot preservation, SVG writing and simulation. `svg/words.py` contains the existing word-letter boundary renderer. Mathematical generators are located in `experiments/generators` and remain available to the experimental pipelines.

`svg/artwork.py` prepares a job's final portrait and per-pen passes. A4/A5/A6, either orientation, 8 mm margins and proportional 70% fit are retained. Captions are separate shaped-text paths. New jobs use 100% pen-down speed, 95% pen-up speed, and 95% XY acceleration. Multi-stroke styles use full reordering and single-stroke styles preserve their prepared routes. Warm-up is included in execution passes. Style Lab estimates cover the artwork only.

## Durable jobs

`server/store.py` uses SQLite WAL, transactions and conditional state changes. `workflow.py` has one queue owner guarded by a local process lock. Job files and database records are saved independently of the frontend.

States: `queued → creating → preparing → ready → drawing → complete`. Additional states are `needs_pen`, `interrupted`, `failed` and `cancelled`. Startup recovery requeues safe preparation work and records uncertain physical jobs as interrupted. An operator must confirm paper readiness before resume/restart/next-pen actions. A resume is offered only when saved recovery data supports it.

## NextDraw process

The workflow calls `python -m backend.plotter.worker` in the project directory. Estimation uses the same saved SVG and profile as execution. Plotter work is isolated from the web process. Hardware actions are not performed by importing modules or viewing the gallery.

## Adding a style

Add a recipe JSON with a stable ID/version, provide metadata and a saved example, register its ID and benchmark rows, and select an existing converter where possible. Use the Style Lab to test the compiled prompt and pen preview before visitor publication. A new mathematical conversion needs its own renderer; a new direct-AI line treatment can reuse the existing path converter. This does not require a database migration or frontend screen rewrite.
