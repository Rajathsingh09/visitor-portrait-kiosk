# Local deployment

The project is designed to run locally with Python, Node.js, a webcam and the NextDraw Python driver. Windows software checks are performed here. Mac Mini/Pi physical acceptance remains pending.

1. Copy the source, `assets`, `backend`, `frontend`, and dependency files to the device. Do not copy a Windows virtual environment, `node_modules`, `.next`, visitor data or a private `.env` from another device.
2. On Raspberry Pi 4B, use 64-bit Raspberry Pi OS Bookworm or newer, with a desktop session for the kiosk browser. Create a Python virtual environment and install `requirements.txt` from the project root. Run `python -m backend.server.setup_screening` once to install the pinned local moderation and OCR models when the device is online. The bundling script includes the models when they are already installed. The kiosk then runs these checks locally with CPU inference and keeps visitor photos on the device until generation is confirmed.
3. Run `npm ci` in `frontend`. Use the lockfile's versions rather than upgrading packages during deployment.
4. Copy `.env.example` to `.env` at the project root and enter the key locally. The key is backend-only; do not use a `NEXT_PUBLIC_` variable. The simple loader supports literal `KEY=value`, optional surrounding quotes and full-line comments. It does not execute or expand shell expressions.
5. Start with `KIOSK_GENERATION=demo` and `KIOSK_PLOTTING=simulate`. Run `python -m backend.server.run`; open port 8800 locally.
6. For a production frontend, run `npm run build` in `frontend`, then `python -m backend.server.run --production` at the project root. The launcher verifies that the build points to the API and phone relay it starts. With custom ports, build with `KIOSK_API_ORIGIN=http://127.0.0.1:<api-port>` and `KIOSK_UPLOAD_ORIGIN=http://127.0.0.1:<upload-port>` set in the build environment. The defaults are 8801 for the API and 3100 for the relay.
7. In demo mode, check the mounted camera with a sharp solo capture, a group capture, dark and blurred captures, and a photo without a face. Also verify retake messages for the local content and text checks. Record screening time under the event lighting on the target Pi before enabling live generation. Enable hardware plotting for a supervised test with the correct sheet and pen.

See [the Pi startup unit, screening modes and error tables](KIOSK-MODULES.md).

For the postcard kiosk, set NEXT_PUBLIC_KIOSK_POSTCARD_MODE=1 in the frontend build environment. The kiosk opens the four Simple styles directly and uses the 140 × 90 mm postcard for new jobs. Build without the flag to restore the pace and paper-size selectors. The API accepts POSTCARD alongside A4, A5 and A6 in either build. Use KIOSK_POSTCARD_PAPER_REGISTRATION for a measured postcard fixture offset.

After checking the device, set `KIOSK_GENERATION=gemini` and `KIOSK_PLOTTING=live` in the project’s `.env` on that device. Subsequent starts read the same saved key and settings from this file. Gemini requests go over the device’s internet connection, and the visitor-facing browser calls the local kiosk backend.

On the Pi, connect one NextDraw over USB and verify the kiosk user can access its serial device. Use `KIOSK_PLOTTER_PORT` if you need to select a specific device. With live mode enabled, unplug and reconnect the plotter to verify that the kiosk shows and clears the connection prompt. A new live submission while unplugged returns HTTP 503 with code `plotter_disconnected`. The worker checks the connection again immediately before sending an image to Gemini.

Grant camera permission in the kiosk browser and verify a live frame appears before capture. Check the camera popup by disconnecting and reconnecting the webcam. In Gemini mode, check the internet popup by disconnecting and reconnecting the network. If the backend cannot reach Gemini, a new submission returns HTTP 503 with code `network_unavailable`.

The landing screen's Wi-Fi button uses NetworkManager on Linux. It is available even if the plotter is disconnected or Gemini is unreachable. Run the kiosk as the normal desktop user and use `nmcli general permissions` to check NetworkManager access if the dialog cannot scan or connect. The default device is `wlan0`. Set `KIOSK_WIFI_INTERFACE` for an external adapter, or `KIOSK_WIFI_MODE=simulation` to exercise the UI with sample networks. The kiosk supports visible WPA personal and open networks. Use the desktop connection manager for enterprise, hidden, or captive-portal setup. Wi-Fi changes wait until the current portrait is finished or cancelled.

To deploy over SSH, enable SSH on the Pi and run `hostname -I` there. Connect from the laptop with `ssh USERNAME@PI_IP`. Verify the host key fingerprint shown by SSH against `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the Pi. The kiosk still runs in the Pi's own desktop browser at `http://127.0.0.1:8800/`. [Raspberry Pi remote access](https://www.raspberrypi.com/documentation/computers/remote-access.html)

Fit the paper against the kiosk's registration guides. If you are moving the tested A6 setup with the same plotter and sheet position, copy the approved A6 registration value from `.env.example`. Validate both orientations and check A5 and A4 on the actual Pi setup before setting their calibration values.

The photo preflight uses the bundled [OpenCV YuNet face detector](https://github.com/opencv/opencv_zoo/tree/47534e27c9851bb1128ccc0102f1145e27f23f98/models/face_detection_yunet), pinned [NotSoSafety Small CPU weights](https://huggingface.co/NotSoCompany/notsosafety-vision-small/tree/db752a00ee2d3888ab04ad05bd8e2540372f2cca), and [RapidOCR's PP-OCRv4 model files](https://pypi.org/project/rapidocr-onnxruntime/1.4.4/). The check covers visible faces, blur, darkness, explicit or graphic imagery, and common detected English text patterns for private data or instructions. Detection is best-effort, particularly for small background text and self-harm imagery. The screening module keeps only a bounded memory cache of successful photo digests and face counts. EXIF is stripped as the capture is re-encoded.

Relative paths in the backend configuration resolve against this checkout. `data/` is the default runtime root; use a writable durable directory for deployment. Keep the SQLite database and each job's files together. The visitor kiosk does not launch the separate developer Style Lab or expose its prompt-inspection endpoints.

Phone uploads use the local relay on port 3100. The kiosk and Python API remain on loopback. Join the kiosk and phone to the same Wi-Fi, then verify that the scanned upload link points to the kiosk device's reachable address. Set `KIOSK_UPLOAD_PUBLIC_URL` to that address if the default network choice is wrong. Use trusted local Wi-Fi and leave the relay off the public internet. The relay holds uploads temporarily in memory and passes them through the same local photo check as the webcam. Each live CMYK pass waits for a person to mount the named pen and confirm.

Desktop setup and launch scripts are under `launchers/`. Refresh existing Mac or Pi desktop shortcuts by rerunning `bash launchers/setup-device.sh` from the new checkout. The kiosk command `python -m kiosk.run` remains available. Run `python -m tools.release` to build a source ZIP. The archive includes the launchers, prompts and assets, and excludes credentials, visitor data and development build output. It is separate from Sajal's previously supplied ZIP.

No production-readiness claim is based solely on a folder refactor. Device installation, repeated camera/API trials, paper alignment, USB interruption and power-loss recovery require acceptance testing on the chosen hardware.

## Local file retention

The kiosk tracks new jobs only. Installing the update leaves pre-existing job files untouched. Review older data and any backups separately. No external provider deletion is implied.

After saving the generated image and its metadata, the worker removes the original capture. The demo removes it after preparation. Cancellation clears job files when the worker releases the job. Completed files expire after 30 minutes, and failed or interrupted files after 24 hours. These times run from the last job update. Cleanup runs on startup and every minute while the service runs. File errors are retried. Active jobs, including pauses and pen changes, require completion or cancellation.

Expiration also removes words, captions and identifying metadata from the job record. Operational timing and counts remain. Expired jobs cannot be resumed. Keep storage private and check for cleanup failures in the logs.
