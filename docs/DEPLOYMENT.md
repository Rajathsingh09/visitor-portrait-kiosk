# Build your first portrait kiosk

[Project overview](../README.md) · [Photo checks](KIOSK-MODULES.md#local-checks) · [Troubleshooting](KIOSK-MODULES.md#error-reference)

First, make a postcard on screen. Then change one thing at a time so you can tell whether a problem comes from the camera, Gemini or the plotter.

| Test | What you need | What success looks like |
| --- | --- | --- |
| Saved sample | Computer, internet for installation, no API key | A face count, preview and SVG |
| Visitor flow | Webcam or phone on the same local network | A clear photo reaches the gallery and an unsuitable photo gets a retake message |
| Live illustration | Internet and a funded Gemini API key | A new illustration of your subject, with motion still simulated |
| Print | NextDraw 8511 over USB, mounted pen, 140 × 90 mm card and a warm-up tab | The physical drawing follows the preview |

## 1. Get a clean copy

Use Python 3.11, Git, [Node.js](https://nodejs.org/en/download) 20.9 or newer and npm. The sample run below was checked on Windows with Python 3.11 and Node 24. For a Pi 4B, start with 64-bit Raspberry Pi OS Bookworm with a desktop. Install a compatible ARM64 Node version and check `node --version` before building.

On a new Bookworm installation, prepare the system packages in a terminal.

```sh
sudo apt update
sudo apt install -y git python3-venv python3-pip libgl1 libglib2.0-0 libportaudio2 python3-tk
```

On either platform, start in your home folder. Keep the terminal open in the new project directory for the steps below.

```sh
cd ~
git clone https://github.com/rajathsingh-param/visitor-portrait-kiosk.git
cd visitor-portrait-kiosk
node --version
npm --version
```

## 2. Install the software and local models

Python runs the local checks, API and drawing planner. Install the NextDraw dependency even on a computer without a plotter. The planner uses its preview mode to calculate time. The screening installer downloads models once. npm installs the browser interface and phone relay dependencies from the lockfile.

**Raspberry Pi or Linux**

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m backend.server.setup_screening
npm --prefix frontend ci
cp -n .env.example .env
```

**Windows PowerShell**

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m backend.server.setup_screening
npm --prefix frontend ci
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

In the project root, open `.env` in a text editor. Check these four lines. Replace the commented Wi-Fi example with the active line below. Leave the key blank for this test. Use a fresh terminal if previous shell settings override the file.

```dotenv
GEMINI_API_KEY=
KIOSK_GENERATION=demo
KIOSK_PLOTTING=simulate
KIOSK_WIFI_MODE=simulation
```

The photo preflight uses the bundled [OpenCV YuNet face detector](https://github.com/opencv/opencv_zoo/tree/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet), pinned [NotSoSafety Small CPU weights](https://huggingface.co/NotSoCompany/notsosafety-vision-small/tree/db752a00ee2d3888ab04ad05bd8e2540372f2cca), and [RapidOCR's PP-OCRv4 model files](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/). The check covers visible faces, blur, darkness, explicit or graphic imagery, and common detected English text patterns for private data or instructions. Detection is best-effort, particularly for small background text and self-harm imagery. The screening module keeps only a bounded memory cache of successful photo digests and face counts. EXIF is stripped as the capture is re-encoded.

## 3. Build and open the kiosk

The postcard switch changes what Next.js builds. Set it in the terminal **before** building. The other settings above are read when the server starts.

**Raspberry Pi or Linux**

```sh
export NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1
npm --prefix frontend run build -- --webpack
python -m backend.server.run --production
```

**Windows PowerShell**

```powershell
$env:NEXT_PUBLIC_KIOSK_POSTCARD_MODE = "1"
npm --prefix frontend run build -- --webpack
.\.venv\Scripts\python.exe -m backend.server.run --production
```

Wait for the build to succeed before launching. Open [the kiosk](http://127.0.0.1:8800/?kiosk) on the same machine. Open [its configuration](http://127.0.0.1:8800/api/kiosk/config) in another tab. Check that `generation` is `demo` and `plotting` is `simulate`. Keep the server terminal running.

The kiosk opens the four Simple styles directly and uses the 140 × 90 mm postcard for new jobs. Clear the flag from your shell and rebuild to restore the pace and paper-size selectors. The API accepts POSTCARD alongside A4, A5 and A6 in either build. Use `KIOSK_POSTCARD_PAPER_REGISTRATION` for a measured postcard fixture offset.

## Verify a sample portrait

This test uses the [included photo](../assets/styles/sample.png) and goes through the Next.js proxy to the real Python server. You can skip camera permission for this test. The photo goes through local screening. Demo generation then loads the saved Crosshatching example, regardless of whose photo you submit.

Open a **second terminal** at the project root. Save the code below as `check_demo.py` there. Run `.venv/bin/python check_demo.py` on Linux or `.\.venv\Scripts\python.exe check_demo.py` in PowerShell.

```python
from pathlib import Path
import base64, time, uuid
import requests

api = "http://127.0.0.1:8800/api/kiosk"
def call(path, data=None):
    r = requests.request("POST" if data else "GET", api + path, json=data, timeout=90)
    if not r.ok:
        raise RuntimeError((r.status_code, r.text[:300]))
    return r.json()

config = call("/config")
if (config["generation"], config["plotting"]) != ("demo", "simulate"):
    raise SystemExit("Use demo and simulate for this check.")
sample = Path("assets/styles/sample.png").read_bytes()
photo = "data:image/png;base64," + base64.b64encode(sample).decode("ascii")
inputs = {"photo": photo, "subjects": "single"}
print("Screening", call("/photo-check", inputs))
draft = dict(inputs, job_id=str(uuid.uuid4()), style="hatching",
             paper_size="POSTCARD", orientation="portrait", paper_ready=True)
job = call("/jobs", draft)
path = "/jobs/" + job["id"]
for _ in range(120):
    job = call(path)
    if job["state"] in ("complete", "failed", "interrupted", "cancelled"):
        break
    time.sleep(1)
if job["state"] != "complete":
    raise RuntimeError((job["state"], job.get("error")))
folder = Path("demo-" + job["id"])
folder.mkdir()
for name in ("preview.png", "portrait.svg"):
    r = requests.get(api + path + "/assets/" + name, timeout=10)
    r.raise_for_status()
    (folder / name).write_bytes(r.content)
print("Files", folder)
print("Complete. Estimated drawing time in seconds", job["estimate_seconds"])
```

**Expected result.** The sample passes with one detected face. Open `preview.png` and `portrait.svg` inside the new `demo-<job id>` folder. Compare the hair and the short hatch marks. The preview shows the page as pixels and the SVG lets you zoom into individual paths. These downloaded copies are yours to remove.

| Time shown | How to read it |
| --- | --- |
| About 5 seconds | The simulator moves the progress display through the drawing stage. |
| 261 seconds in our Windows sample run | The driver predicted 4 min 21 sec for the final pen paths. This can vary with assets, driver version and settings. |
| Time on paper | Only a physical run measures this. Neither value above measures Gemini latency. |

If the check stops, read the [error table](KIOSK-MODULES.md#error-reference). For `screening_unavailable`, repeat the model setup with the same Python environment and restart the server. To isolate the problem, [run only the photo check](KIOSK-MODULES.md#local-checks).

## 4. Try the visitor flow

1. Allow camera access in the browser. Choose Single and Portrait, then capture a well-lit face. For Group, check that everyone is in frame.
2. Try a dark capture or an empty scene. Look for a reason to retake. A rejected photo should stay out of the generation queue.
3. Take a clear photo and swipe left through the four cards. Choose Crosshatching, confirm the layout and watch the simulated progress. Repeat in Landscape.
4. Test phone upload on the same Wi-Fi. Choose the upload option, scan the QR code and send a photo you have permission to use. The photo should reach the same checks as the webcam.

Phone uploads use the local relay on port 3100. The kiosk and Python API remain on loopback. Join the kiosk and phone to the same Wi-Fi, then verify that the scanned upload link points to the kiosk device's reachable address. Set `KIOSK_UPLOAD_PUBLIC_URL` to that address if the default network choice is wrong. Use trusted local Wi-Fi and leave the relay off the public internet. The relay holds uploads temporarily in memory and passes them through the same local photo check as the webcam.

## 5. Generate one real illustration

Stop the foreground server with **Ctrl+C** while idle. In the root `.env` set `KIOSK_GENERATION=gemini`, enter a valid `GEMINI_API_KEY` and **keep `KIOSK_PLOTTING=simulate`**. Keep the key private and out of any `NEXT_PUBLIC_` setting. Restart using the final launch command from step 3. Verify the configuration again.

This step sends an approved photo to Google and can incur a charge. Confirm one job. Check the subject and style in the new artwork, then compare the pen preview and estimate. You can [trace each request](POSTCARD-KIOSK.md#trace-a-job-or-recover-it) if a stage stalls.

## 6. Draw a supervised postcard

On the Pi, connect one NextDraw over USB and verify the kiosk user can access its serial device. Use `KIOSK_PLOTTER_PORT` if you need to select a specific device. While idle in live mode, disconnect and reconnect USB to verify that the kiosk shows and clears the connection prompt. A new live submission while unplugged returns HTTP 503 with code `plotter_disconnected`. The worker checks the connection again immediately before sending an image to Gemini.

Keep the 140 mm edge along the base in either orientation. Secure one card and a warm-up tab, mount the pen at its tested height and clear the arm path. Review [registration and offsets](KIOSK-MODULES.md#paper-registration) before changing the fixture. Only apply offsets measured on your own setup.

Stop the idle server, change `KIOSK_PLOTTING=live` and restart. Confirm `gemini` and `live` on the configuration page. **Confirming a new job now authorizes paid generation and physical motion.** Check the warm-up, frame, centre and orientation on the first test card. For a stopped drawing, use the [recovery guide](KIOSK%20PLOT%20RECOVERY.md).

## 7. Start on boot and check the installation

Stop the manual server first to free its ports. Follow the [Pi application and browser service instructions](KIOSK-MODULES.md#startup-on-a-raspberry-pi). Reboot when idle and verify the kiosk opens on its own. Test the touchscreen, camera and both paper orientations on the actual device.

Grant camera permission in the kiosk browser and verify a live frame appears before capture. Check the camera popup by disconnecting and reconnecting the webcam. In Gemini mode, check the internet popup by disconnecting and reconnecting the network. If the backend cannot reach Gemini, a new submission returns HTTP 503 with code `network_unavailable`.

For real Wi-Fi controls, change `KIOSK_WIFI_MODE` from `simulation` to `networkmanager` and restart while idle.

The landing screen's Wi-Fi button uses NetworkManager on Linux. It is available even if the plotter is disconnected or Gemini is unreachable. Run the kiosk as the normal desktop user and use `nmcli general permissions` to check NetworkManager access if the dialog cannot scan or connect. The default device is `wlan0`. Set `KIOSK_WIFI_INTERFACE` for an external adapter, or `KIOSK_WIFI_MODE=simulation` to exercise the UI with sample networks. The kiosk supports visible WPA personal and open networks. Use the desktop connection manager for enterprise, hidden, or captive-portal setup. Wi-Fi changes wait until the current portrait is finished or cancelled.

To deploy over SSH, enable SSH on the Pi and run `hostname -I` there. Connect from the laptop with `ssh USERNAME@PI_IP`. Verify the host key fingerprint shown by SSH against `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the Pi. The kiosk still runs in the Pi's own desktop browser at `http://127.0.0.1:8800/`. [Raspberry Pi remote access](https://www.raspberrypi.com/documentation/computers/remote-access.html)

## Ports and storage

The launcher verifies that the build points to the API and phone relay it starts. With custom ports, build with `KIOSK_API_ORIGIN=http://127.0.0.1:<api-port>` and `KIOSK_UPLOAD_ORIGIN=http://127.0.0.1:<upload-port>` set in the build environment. The defaults are 8801 for the API and 3100 for the relay.

Relative paths in the backend configuration resolve against this checkout. `data/` is the default runtime root. Use a writable durable directory for deployment. Keep the SQLite database and each job's files together. The visitor kiosk does not launch the separate developer Style Lab or expose its prompt-inspection endpoints.

### Other builds and desktop tools

Desktop setup and launch scripts are under `launchers/`. Refresh existing Mac or Pi desktop shortcuts by rerunning `bash launchers/setup-device.sh` from the new checkout. The kiosk command `python -m kiosk.run` remains available. Run `python -m tools.release` to build a source ZIP. The archive includes the launchers, prompts and assets, and excludes credentials, visitor data and development build output.

## Local file retention

The kiosk tracks new jobs only. Installing the update leaves pre-existing job files untouched. Review older data and any backups separately. No external provider deletion is implied.

After saving the generated image and its metadata, the worker removes the original capture. The demo removes it after preparation. Cancellation clears job files when the worker releases the job. Completed files expire after 30 minutes, and failed or interrupted files after 24 hours. These times run from the last job update. Cleanup runs on startup and every minute while the service runs. File errors are retried. Active jobs, including pauses and pen changes, require completion or cancellation.

Expiration also removes words, captions and identifying metadata from the job record. Operational timing and counts remain. Expired jobs cannot be resumed. Keep storage private and check for cleanup failures in the logs.
