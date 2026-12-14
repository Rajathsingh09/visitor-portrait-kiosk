# Visitor Portrait Kiosk

Next.js owns the seven visitor screens. Python owns the local API, persistent queue, Gemini requests, pen-path preparation, and the isolated NextDraw process. The frontend calls the API through a same-origin proxy.

## Start the prototype

Install the portrait project's Python dependencies and `kiosk/requirements.txt` in the same environment. Install the frontend packages with `npm ci` from `kiosk/frontend`. From the project root, run `python -m kiosk.run` and open [the kiosk](http://127.0.0.1:8790).

The default is a software walkthrough with saved examples. An operating webcam can be used, and the capture screen can also use a saved sample. The job is fitted and timed by the NextDraw simulator. The drawing screen runs a short simulated pass. This mode makes zero Gemini requests.

The style catalogue uses the archived AI manifest and saved assets in `output/style-tests`. Carry the style library with the app when moving it to another machine. The kiosk defaults to A5 and also supports A4 and A6. Reference timings for both orientations of each size ship in `standard-style-timings.csv`.

## Enable the backend integrations

| Variable | Values or purpose |
| --- | --- |
| `KIOSK_GENERATION` | `demo` by default. Set to `gemini` for visitor photo generation. |
| `GEMINI_API_KEY` | Gemini credential in the backend environment. |
| `KIOSK_PLOTTING` | `simulate` by default. Set to `live` with Gemini enabled and a configured NextDraw for physical execution. |
| `KIOSK_NEXTDRAW_PYTHON` | Python executable with Bantam's driver installed. The development laptop's separate NextDraw environment is detected automatically. |
| `KIOSK_PLOTTER_PORT` | Optional USB port selection when multiple supported controllers are present. |
| `KIOSK_DATA_DIR` | Durable SQLite database and per-job files. Defaults to `output/visitor-kiosk`. |
| `KIOSK_STYLE_LIBRARY` | Location of the saved Style Lab library. |
| `KIOSK_STYLE_TIMINGS` | Optional replacement for the bundled style benchmark CSV. |

Deploy the API as one local process with exclusive access to its job directory. Commit a visitor job once using its UUID. Each plot uses the saved SVG and plotter profile. After an interrupted physical plot the interface offers the actions supported by the saved recovery data. Confirm each pen for a live CMYK layer.

New pen passes use 80% pen-down speed and 75% acceleration. Secure a scrap tab at the plotter's home corner, under the warm-up dot centered at machine X = 2 mm and Y = 2 mm. The driver primes each pen for about two seconds at the start of its pass. Keep the tab secured through any pen changes and replace it as it becomes saturated.

The [HTTP contract](http://127.0.0.1:8790/api/kiosk/schema.json) lists the request and response routes. The [screen handoff](../KIOSK-SCREEN-FLOW.md) explains the visitor behavior. The frontend components and stylesheet can be replaced while preserving the API contract.
