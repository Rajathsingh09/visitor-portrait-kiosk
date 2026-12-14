# Local deployment

The project is designed to run locally with Python, Node.js, a webcam and the NextDraw Python driver. Windows software checks are performed here. Mac Mini/Pi physical acceptance remains pending.

1. Copy the source, `assets`, `backend`, `frontend`, and dependency files to the device. Do not copy a Windows virtual environment, `node_modules`, `.next`, visitor data or a private `.env` from another device.
2. Create a Python virtual environment using a supported Python interpreter. Install `requirements.txt` from the project root. The official NextDraw archive remains in the dependency list.
3. Run `npm ci` in `frontend`. Use the lockfile's versions rather than upgrading packages during deployment.
4. Copy `.env.example` to `.env` at the project root and enter the key locally. The key is backend-only; do not use a `NEXT_PUBLIC_` variable. The simple loader supports literal `KEY=value`, optional surrounding quotes and full-line comments. It does not execute or expand shell expressions.
5. Start with `KIOSK_GENERATION=demo` and `KIOSK_PLOTTING=simulate`. Run `python -m backend.server.run`; open port 8800 locally.
6. For a production frontend, run `npm run build` in `frontend`, then `python -m backend.server.run --production`. Build with the same `KIOSK_API_ORIGIN` if custom API ports are used; the default is `http://127.0.0.1:8801`.
7. Test the camera, saved gallery, queue, captions, every paper/orientation and time estimation before enabling live generation. Enable hardware plotting only for a deliberate supervised test with the correct sheet and pen.

Relative paths in the backend configuration resolve against this checkout. `data/` is the default runtime root; use a writable durable directory for deployment. Keep the SQLite database and each job's files together. The visitor kiosk does not launch the separate developer Style Lab or expose its prompt-inspection endpoints.

Desktop setup and launch scripts are under `launchers/`. Refresh existing Mac or Pi desktop shortcuts by rerunning `bash launchers/setup-device.sh` from the new checkout. The kiosk command `python -m kiosk.run` remains available. Run `python -m tools.release` to build a source ZIP. The archive includes the launchers, prompts and assets, and excludes credentials, visitor data and development build output. It is separate from Sajal's previously supplied ZIP.

No production-readiness claim is based solely on a folder refactor. Device installation, repeated camera/API trials, paper alignment, USB interruption and power-loss recovery require acceptance testing on the chosen hardware.
