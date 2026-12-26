# Visitor Portrait Kiosk

A visitor takes or uploads a photo, chooses a sketch and confirms the paper. Gemini illustrates the selected style. The local Python backend turns the artwork into SVG pen paths and drives a Bantam Tools NextDraw over USB.

**[Open the complete Pi kiosk guide and illustrated catalogue of all 13 styles](docs/POSTCARD-KIOSK.md)**

| Tested postcard kiosk | Full kiosk build |
| --- | --- |
| Fixed 140 × 90 mm paper, Single or Group, Portrait or Landscape | A6 by default with A5 and A4 available |
| Continuous line, Crosshatching, Word sketching and Clean contour | All four Simple styles plus nine Complex styles |
| Build with `NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1` | Omit the build flag to restore both selectors |

Swipe left on the style cards to browse and tap to select. Each orientation uses the same physical paper position.

[Component and style guide](docs/POSTCARD-KIOSK.md) · [API contract](docs/API-CONTRACT.md) · [Deployment](docs/DEPLOYMENT.md) · [Recovery](docs/KIOSK%20PLOT%20RECOVERY.md) · [Analytics](docs/ANALYTICS.md) · [Prompt reference](docs/START_HERE.md)

## Repository map

Open **VisitorPortrait.code-workspace** in VS Code to see the modules together.

| Folder | Responsibility |
| --- | --- |
| `backend/prompts/` | Backend-only JSON style instructions, solo/group context and visitor text insertion |
| `backend/generation/` | Gemini client and generation provenance |
| `backend/svg/` | Image-to-pen conversion, proportional paper fitting and SVG previews |
| `backend/plotter/` | NextDraw worker, checkpoints and completion reporting |
| `backend/server/` | FastAPI, persistent queue and SQLite job state |
| `backend/config/` | Local environment, resource locations and runtime data paths |
| `backend/styles/` | Public gallery metadata and saved examples |
| `backend/lab/` | Developer Style Lab server and experiment entry points |
| `frontend/` | Sajal's integrated visitor kiosk, its phone upload relay, and the separate developer Style Lab |
| `launchers/` | Desktop Studio and Style Lab shortcuts, device setup and Windows packaging |
| `assets/` | Fonts, saved style examples, reference SVGs and icons |
| `tests/` | Software checks using fixtures, mocks and the simulator |
| `docs/` | Decisions, HLD, LLD, API contract and deployment guide |
| `tools/` | Developer utilities, source release builder and relocated compatibility scripts |
| `experiments/` | Historical prompts and mathematical style generators; retained without deleting trials |
| `data/` | Ignored runtime jobs and generated files, separate from application assets |

Edit the application implementations in `backend/`. The older kiosk command remains available under `kiosk/`.

## Run locally

Use Python 3.11+ and Node.js compatible with the pinned frontend package. Create a virtual environment and install `requirements.txt`. Run `python -m backend.server.setup_screening` to download the pinned local image screening models once. From `frontend/`, run `npm ci`. Copy `.env.example` to `.env` and enter the Gemini key locally when needed.

Run this command from the project root.

```sh
python -m backend.server.run
```

Open <http://127.0.0.1:8800>. Defaults use saved artwork and simulated drawing, with no paid generation or physical movement. The launcher starts the kiosk, the Python API, and the phone upload relay. `python -m kiosk.run` remains available. Set `KIOSK_GENERATION=gemini` only for an intended live generation. Physical plotting is separately controlled by `KIOSK_PLOTTING` and job confirmation.

To launch the separate developer Style Lab, run the following command.

```sh
python -m backend.lab.server --port 8783
```

On Windows, open `launchers/Start Portrait Studio.bat` for the desktop app or `launchers/Start Local Portrait Studio.cmd` for the Style Lab. Mac and Pi setup instructions are in [the desktop deployment guide](docs/DEPLOYMENT.txt).

Run checks with `python -m unittest discover -s tests -p 'test_*.py'`. Build the frontend with `npm run build` in `frontend/`.

The generation image stays unchanged. The SVG preview is a separate conversion. No Rust dependency is introduced.
