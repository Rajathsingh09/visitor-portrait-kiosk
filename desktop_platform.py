"""Camera and file-opening adapters for Windows, Apple Silicon Macs and Linux."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

import cv2

FONT_FAMILY = "Helvetica Neue" if sys.platform == "darwin" else ("Segoe UI" if os.name == "nt" else "DejaVu Sans")


def camera_backends(platform=None):
    platform = platform or sys.platform
    if platform == "win32":
        return (cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY)
    if platform == "darwin":
        return (cv2.CAP_AVFOUNDATION, cv2.CAP_ANY)
    return (cv2.CAP_V4L2, cv2.CAP_ANY)


def open_local_path(path):
    if os.name == "nt":
        os.startfile(str(path))
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def open_in_inkscape(path):
    candidates = ([Path(r"C:\Program Files\Inkscape\bin\inkscape.exe")] if os.name == "nt"
                  else [Path("/Applications/Inkscape.app/Contents/MacOS/inkscape")] if sys.platform == "darwin" else [])
    executable = next((str(p) for p in candidates if p.exists()), None) or shutil.which("inkscape")
    if executable:
        subprocess.Popen([executable, str(path)])
    else:
        open_local_path(path)
