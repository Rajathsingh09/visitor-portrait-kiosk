#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

device_os="$(uname -s)"
device_arch="$(uname -m)"
case "$device_os:$device_arch" in
  Darwin:arm64)
    echo 'Preparing Apple Silicon Mac deployment.'
    ;;
  Linux:aarch64|Linux:arm64)
    if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
      echo 'Run setup from the Raspberry Pi desktop session. The studio needs a screen.' >&2
      exit 1
    fi
    echo 'Preparing 64-bit ARM Linux deployment (Raspberry Pi 5 target).'
    ;;
  *)
    echo "This release targets Apple Silicon Macs and Raspberry Pi 5 on 64-bit Linux; found $device_os $device_arch." >&2
    exit 1
    ;;
esac

studio_python="${PYTHON_BIN:-python3}"
"$studio_python" -c 'import sys, tkinter; assert (3,11) <= sys.version_info[:2] <= (3,14), "Use Python 3.11 through 3.14 with Tk support"'
"$studio_python" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
export NEXTDRAW_DEPLOYED=1
.venv/bin/python -m launchers.portrait_app --self-check-report installation-check.json
.venv/bin/python -m launchers.install_launchers
echo 'Installed. Open NextDraw Portrait Studio from Applications or the application menu.'
echo 'Connect a USB webcam and the NextDraw, then enter the API key in Settings & tools.'
echo 'The installation check used no API calls and did not move the drawing arm.'
