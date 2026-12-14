"""Optional on-device camera/USB discovery. Never connects to or moves the arm."""
import json
import os
import cv2
from serial.tools import list_ports
from backend.desktop.platform import camera_backends

report = {"serial_ports": [{"device": p.device, "description": p.description,
                            "vid": p.vid, "pid": p.pid} for p in list_ports.comports()],
          "camera": {"ok": False}}
for backend in camera_backends():
    camera = cv2.VideoCapture(int(os.environ.get("NEXTDRAW_CAMERA_INDEX", "0")), backend)
    try:
        ok, frame = camera.read()
        if ok:
            report["camera"] = {"ok": True, "width": frame.shape[1], "height": frame.shape[0], "backend": backend}
            break
    finally:
        camera.release()
print(json.dumps(report, indent=2))
