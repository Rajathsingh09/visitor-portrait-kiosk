"""Build an allowlisted Mac/Pi source release, excluding keys and visitor data."""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "release"
FILES = ["portrait_app.py", "portrait_core.py", "ai_portrait.py", "portrait_log.py",
         "app_paths.py", "desktop_platform.py", "portrait_prompt.txt", "deployment_check.py",
         "check_hardware.py", "verify_portrait.py", "test_ai_portrait.py", "test_desktop_platform.py",
         "launch_studio.py", "install_launchers.py", "setup-device.sh", "Setup Mac.command",
         "DEPLOYMENT.txt", "HOW TO USE.txt", "contour-drawing-guide.txt", "contour-reference-examples.svg",
         "models/face_landmarker.task", "models/selfie_multiclass.tflite",
         "dither_portrait.py", "drawing_metrics.py", "test_dither_portrait.py", "DITHERING EXPERIMENT.txt",
         "text_portrait.py", "test_text_portrait.py", "ai_text_portrait.py", "test_ai_text_portrait.py", "TEXT PORTRAITS.txt", "PROJECTS.txt",
         "local_studio.py", "test_local_studio.py", "LOCAL STUDIO.txt", "Start Local Portrait Studio.cmd", "Start Local Portrait Studio.command"]


def build_release():
    OUTPUT.mkdir(exist_ok=True)
    vendor = OUTPUT / "nextdraw_api.zip"
    if not vendor.exists():
        urllib.request.urlretrieve("https://software-download.bantamtools.com/nd/api/nextdraw_api.zip", vendor)
    archive_bytes = vendor.read_bytes()
    # Source code is bundled with the official API archive, including its licenses.
    payload = {name: (ROOT / name).read_bytes() for name in FILES}
    payload.update({str(path.relative_to(ROOT)).replace('\\','/'):path.read_bytes() for path in (ROOT/'fonts').iterdir() if path.is_file()})
    payload.update({str(path.relative_to(ROOT)).replace('\\','/'):path.read_bytes() for path in (ROOT/'web').iterdir() if path.is_file()})
    for name in payload:
        if name.endswith((".sh", ".command")):
            payload[name] = payload[name].replace(b"\r\n", b"\n")
    payload["vendor/nextdraw_api.zip"] = archive_bytes
    payload["requirements.txt"] = ("opencv-contrib-python==5.1.0.95\nmediapipe==1.2.3\npillow==13.0.0\n"
                                   "numpy==2.4.6\nrequests==2.34.2\nuharfbuzz==0.57.0\nfonttools>=4.60,<5\n./vendor/nextdraw_api.zip\n").encode()
    from portrait_core import plot_settings
    payload["plot_settings.json"] = json.dumps(plot_settings(), indent=2).encode()
    manifest = {"version": "1.4-local-reference", "targets": ["Apple Silicon Mac, macOS 15+", "Raspberry Pi 5, 64-bit Raspberry Pi OS"],
                "python": "3.11–3.14", "nextdraw_api": "1.7.5",
                "tested_host": "Windows 11; Mac/Pi on-device tests pending",
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}}
    payload["release-manifest.json"] = json.dumps(manifest, indent=2, ensure_ascii=False).encode()
    target = OUTPUT / "NextDraw-Portrait-Studio-Mac-and-Pi.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in payload.items():
            info = zipfile.ZipInfo("NextDraw-Portrait-Studio/" + name)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith((".sh", ".command")) else 0o100644) << 16
            archive.writestr(info, data)
    print(f"Created {target} ({target.stat().st_size / 1024**2:.1f} MB; {len(payload)} files)")
    return target


if __name__ == "__main__":
    build_release()
