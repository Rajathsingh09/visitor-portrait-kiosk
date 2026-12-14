"""Build a source release from portable application files, excluding secrets and runtime data."""
import hashlib
import json
from pathlib import Path
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "release"


def source_files():
    roots = ["backend", "frontend", "assets", "docs", "experiments/generators", "launchers", "tests"]
    selected = []
    for folder in roots:
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file():
                continue
            parts = path.relative_to(ROOT).parts
            if any(p in ("node_modules", "__pycache__", ".git") or p.startswith(".next") for p in parts):
                continue
            if path.name.startswith(".env") or path.suffix in (".part", ".pyc", ".log", ".sqlite3"):
                continue
            selected.append(path)
    selected += list((ROOT / "kiosk").glob("*.py"))
    selected += list((ROOT / "tools/compat").glob("*.py"))
    selected += [ROOT / name for name in (".env.example", "README.md", "requirements.txt",
                                          "VisitorPortrait.code-workspace", "experiments/__init__.py",
                                          "tools/__init__.py", "tools/release.py", "tools/check_hardware.py",
                                          "tools/verify_portrait.py")]
    return sorted(set(p for p in selected if p.is_file()))


def build_release():
    OUTPUT.mkdir(exist_ok=True)
    vendor = OUTPUT / "nextdraw_api.zip"
    if not vendor.exists():
        urllib.request.urlretrieve("https://software-download.bantamtools.com/nd/api/nextdraw_api.zip", vendor)
    payload = {str(p.relative_to(ROOT)).replace("\\", "/"): p.read_bytes() for p in source_files()}
    payload["vendor/nextdraw_api.zip"] = vendor.read_bytes()
    requirements = payload["backend/requirements.txt"].decode().replace(
        "https://software-download.bantamtools.com/nd/api/nextdraw_api.zip", "./vendor/nextdraw_api.zip")
    payload["backend/requirements.txt"] = requirements.encode()
    manifest = {"version": "2.0-organised", "targets": ["Mac Mini", "Raspberry Pi"],
                "tested_host": "Windows software checks; target-device acceptance pending",
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in payload.items()}}
    payload["release-manifest.json"] = json.dumps(manifest, indent=2).encode()
    target = OUTPUT / "NextDraw-Portrait-Studio-Mac-and-Pi.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in payload.items():
            info = zipfile.ZipInfo("NextDraw-Portrait-Studio/" + name)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o100755 if name.endswith((".sh", ".command")) else 0o100644) << 16
            archive.writestr(info, data)
    print(f"Created {target} ({len(payload)} files)")
    return target


if __name__ == "__main__":
    build_release()
