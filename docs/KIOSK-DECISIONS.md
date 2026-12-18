# Visitor Portrait Kiosk Decisions

Updated on 15 December 2026. Use this as the reference for the screen flow, HLD, LLD, and API handoff.

## Confirmed

- **Locked non-word prompts.** One line (`continuous`) and Clean contours (`contour`) use a single shared photo paragraph. For One line, preserve an existing bindi in black with a short, subtle connection to a nearby contour. The prompt defines the drawing style. Python calculates paper fit and time from the SVG. Cross-hatching (`hatching`) retains its Style Refiner prompt. The JSON records contain the current hashes and the Style Refiner reference hashes. Reference artwork and SVGs live in `../assets/styles/style-refiner-20261214/`.
- **Direct pattern styles.** New kiosk jobs use Gemini to create the finished Spiral, TSP, Voronoi, Delaunay, Halftone and CMYK artwork. Python traces the visible marks into SVG, with separate ink paths for CMYK. The Style Lab retains its tonal-guide and offline experiments.

- **Ownership.** The frontend is designed and built by the user's colleague. The backend team owns the generation, layout, queue, and plotter integration. The handoff includes the HLD, LLD, and API contract so the frontend and backend can be developed independently.
- **Generation.** Gemini is the only portrait generation mode in the kiosk. The backend keeps the API key in its own configuration. SVG preparation, paper fitting, timing estimates, and sending pen paths to the NextDraw run locally.
- **Photo screening.** Check each capture locally for darkness, blur, missing faces, explicit or graphic content, and common private or instruction-like text. Show the reason and offer a retake before style selection. Enforce the same checks before job creation and any paid Gemini generation. Keep the original group framing and strip EXIF from the saved capture.
- **Generated image preservation (14 December 2026).** Keep Gemini's finished artwork unchanged for display and storage. Do not apply automatic colour conversion, cleanup, retouching, or enhancement after generation. Python converts the original artwork into SVG pen paths, fits them to the selected paper, and calculates drawing estimates. Keep the original image and the SVG pen preview separately visible. Colour and source-fidelity requirements belong in the generation prompt; show violations for review rather than automatically repairing the image.
- **Style preset integrity.** Use the saved style prompts and rendering recipes verbatim for both Solo and Group references. Pass group framing separately. Use the same pen-path renderers for examples and record which preset produced each Group preview. Changes to the prompts or recipes require explicit approval.
- **Word Sketch.** Keep recent exe’s current source-faithful Word Sketch template and 20-character visitor input unchanged during organisation. The template lives in `../backend/prompts/styles/words.json`; its historical reference and current runtime template are separate. Final general-purpose lettering quality remains under review. Do not import Style Refiner’s Word Sketch prompt.
- **Paper and drawing orientation.** Default to A6, with A4 and A5 also available. Load each sheet at the home corner with its long edge parallel to the plotter base. The visitor selects the loaded size and the desired drawing orientation for solo or group portraits. The backend rotates portrait pen paths into the same physical sheet position used for landscape.
- **Artwork fit.** Use a centered artwork box at **70% of the usable width and height after an 8 mm margin on each edge**. This fixed rule applies to all three sizes in portrait and landscape. Scale proportionally to fit the entire artwork inside the box. Use the same rule for solo and group portraits and keep the fit regardless of expected drawing time.
- **Printed branding.** The first physical pass warms up the pen at home, draws the rounded frame, then begins the artwork. Param sits at the upper right and Custom Katte is centered along the bottom in the selected orientation. Frame margins and lettering scale from the approved A6 design to A5 and A4. A6 landscape uses an 11 mm inset for wordmark clearance. CMYK starts with black so the border draws before any portrait ink.
- **Paper registration.** Apply one physical correction per paper size across both orientations. The approved A6 border and center-mark print on the kiosk Pi uses `KIOSK_A6_PAPER_REGISTRATION=-1.4,3.55,0.9`. Use this calibration with that plotter and its tested paper position. Set the matching A5 or A4 variable after a test on that sheet size. Values describe the measured machine X and Y errors at the sheet center in millimeters, followed by the clockwise angle in degrees.
- **Plotter connection.** Live generation requires one identifiable USB NextDraw. When it is absent, the kiosk asks the operator to connect it. The backend checks before queueing and immediately before dispatching Gemini.
- **Camera and internet checks.** Webcam capture waits for a usable live frame. The kiosk prompts for reconnection or camera permission when needed and offers the existing phone upload as an alternative. Gemini generation requires HTTPS access to the service before queueing and again before dispatch. The reachability check sends an unauthenticated request to the service root without an image.
- **Group testing.** Support solo and group portraits. Test groups of up to 10 people for launch. Ten is the test target.
- **Style selection and timing.** Simple contains One line, Crosshatching, Word Sketch and Clean contours. The other nine styles are Complex. Show saved examples and approximate durations, then recalculate the estimate from the final SVG and active plotter settings. Timing informs the visitor's choice, including for larger groups. Browsing and reprinting saved SVGs make zero Gemini calls.
- **Motion profile.** All 13 styles use **100% pen-down speed, 95% pen-up speed, and 95% XY acceleration** for new jobs. The estimator and physical plot use the same saved job profile. Single-stroke styles preserve the prepared route. Multi-stroke styles use NextDraw full reordering for shorter travel between strokes within each pen pass.
- **Pen warm-up.** Each new pen pass starts with about **2 seconds of pen-down motion**, drawing a filled dot roughly 3 mm across on a secured scrap tab at the home corner. Its center is 2 mm inside each machine axis from home. The drawing estimate includes the warm-up. A fresh-sheet restart primes the pen again and a verified resume continues from the saved point. The visitor's artwork preview and exported portrait SVG show the finished artwork.
- **Interaction and payment.** Keep the visitor flow short. Collect style-specific input only where it applies, with a 20-character limit for captions or word sketches. Payment is handled manually. The Generate button opens a confirmation popup with a ballpark drawing time before the Gemini request commits the job. Generate, prepare the SVG, and start drawing when the plotter is ready.
- **Frontend flow and keyboard.** Preserve the screen order and transitions in Sajal's frontend. Map backend fields and states onto the existing screens. The on-screen keyboard is English-only for captions and Word Sketch.
- **Interrupted drawing.** Save the exact drawing and its progress. When the checkpoint and paper alignment are valid, offer **Resume**. Also offer **Restart on fresh paper** and **Cancel**. Resume and restart reuse the saved SVG. See [plot recovery design](KIOSK%20PLOT%20RECOVERY.md).
- **New styles.** Use the Style Lab to add, test on paper, and publish styles. Reuse a saved SVG for repeat tests. Adding styles should keep the core kiosk flow stable.

## Paper standard and locked fit

ISO 216 defines the trimmed paper sizes. The A-series long-to-short side ratio is approximately √2 to 1. Landscape swaps the width and height. Artwork coverage is a kiosk design choice. [ISO 216:2007](https://www.iso.org/standard/36631.html) · [A-series dimensions and proportions](https://www.cl.cam.ac.uk/~mgk25/iso-paper.html)

The numbers below are maximum artwork bounds in width × height, based on the locked rule. The original software proof shows both orientations of A4 and A5 with a saved solo portrait and a saved four-person portrait. [A4 and A5 fit proof](output/kiosk-70-fit/70-percent-fit-proof.png)

| Paper | Portrait sheet | Landscape sheet | Portrait artwork box | Landscape artwork box |
| --- | --- | --- | --- | --- |
| A4 | 210 × 297 mm | 297 × 210 mm | 135.8 × 196.7 mm | 196.7 × 135.8 mm |
| A5 | 148 × 210 mm | 210 × 148 mm | 92.4 × 135.8 mm | 135.8 × 92.4 mm |
| A6 | 105 × 148 mm | 148 × 105 mm | 62.3 × 92.4 mm | 92.4 × 62.3 mm |

## Timing evidence

The timing benchmarks cover all 13 saved Gemini styles at 70% fit across A4, A5, and A6 in both orientations, including the reruns for A5 and A6 portrait with fixed paper placement. These NextDraw simulations include warm-up and exclude Gemini latency, queue time, and manual pen swaps. The kiosk uses the layout-specific reference timings before generation, then estimates each finished SVG using its saved plotter profile. [Kiosk reference timings](../assets/styles/standard-style-timings.csv)

The earlier four-style test used a saved solo photo at A5 portrait and 70% fit. Gemini times came from the archived requests. The drawing estimates below used the previous motion profile.

| Style | Recorded Gemini request | Estimated drawing |
| --- | ---: | ---: |
| Continuous line | 9.80 s | 2 min 29 s |
| Crosshatching | 8.02 s | 9 min 19 s |
| Clean contour | 16.36 s | 8 min 51 s |
| Word sketching | 16.15 s | 22 min 2 s |

Physical runs measured **39 min 31 s** for the four-style A4 comparison sheet and **14 min 47 s** for the two-spiral A4 sheet. Each measurement covers an entire sheet. [Four-style run record](output/a4-four-ai-styles/plot-status.json) · [Spiral run record](output/a4-two-wave-spirals/plot-status.json)

On 10 December 2026, the same A4 continuous-line portrait was plotted at **80% pen-down speed and 75% acceleration**. The closed route took **3 min 25.9 s** and the open route took **2 min 57.1 s**, a savings of **28.9 s (14%)**. Both SVGs contain the same unique line segments and each plot used one pen-down stroke. The side-by-side photo and the user's inspection showed little visible difference in line quality on these sheets. [Closed run](output/kiosk-speed-benchmark/physical-comparison/closed.json) · [Open run](output/kiosk-speed-benchmark/physical-comparison/open.json) · [Retracing map](output/kiosk-speed-benchmark/physical-comparison/retrace-map.png)

The saved crosshatching portrait was plotted twice on one A4 sheet at **50% pen-down speed and 50% acceleration**. The standard pass took **9 min 21.9 s** with 874 lifts. The reordered pass took **6 min 40.6 s** with 770 lifts, saving **2 min 41.3 s (28.7%)**. The photo shows similar hatching density and detail, with less visible cheek streaking on the reordered pass. [Run record](output/kiosk-speed-benchmark/crosshatching-order-trial-restart/status.json)

The same reordered crosshatching pass took **5 min 28.3 s** at **80% pen-down speed and 75% acceleration**, saving **1 min 12.4 s (18.1%)** with the same 770 lifts. The user approved the line quality. This physical trial preceded the warm-up feature. [Faster run record](output/kiosk-speed-benchmark/crosshatching-fast-reordered-trial/result.json)

## Pending

- Check the warm-up mark on the home-corner scrap tab and verify print quality with representative solo and group plots at the locked settings.
- Review the proposed allocation of Screens 5–7 and side captions in the [screen flow](KIOSK-SCREEN-FLOW.md) before finalizing the frontend API handoff.

## Organisation checkpoint — 14 December 2026

Canonical modules are under `backend/`; Next.js is under `frontend/`; examples/fonts under `assets/`; checks under `tests/`. Root and `kiosk/` Python files are compatibility entry points. Prompts remain backend-only JSON; SQLite remains for durable job state. The generated raster is not retouched; SVG conversion, layout, routing and estimation remain separate operations.

All 13 styles remain available. The six pattern styles use the saved examples and reference timing ranges as a baseline until direct Gemini output has been measured. The local tonal-guide recipes remain available in the Style Lab and for recovery of older jobs.

Default recent exe ports are 8800/8801 and its runtime files live in `data/`; no other chat’s files or API credential store were copied. No new paid generation or physical plot is part of this refactor. See [the project guide](START_HERE.md), [HLD](HLD.md), [LLD](LLD.md) and [API contract](API-CONTRACT.md).
