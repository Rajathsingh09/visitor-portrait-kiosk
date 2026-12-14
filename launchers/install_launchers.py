"""Create a Mac application wrapper or a Linux desktop entry after setup."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from tempfile import TemporaryDirectory

from backend.config.environment import PROJECT_ROOT


def applescript_string(value):
    return '"' + str(value).replace('\\', '\\\\').replace('"', '\\"') + '"'


def desktop_string(value):
    escaped = str(value)
    for char in ('\\', '"', '`', '$'):
        escaped = escaped.replace(char, '\\' + char)
    return '"' + escaped + '"'


def install_launchers():
    project = PROJECT_ROOT
    python = project / ".venv/bin/python"
    if sys.platform == "darwin":
        application = Path.home() / "Applications/NextDraw Portrait Studio.app"
        application.parent.mkdir(parents=True, exist_ok=True)
        # 'quoted form' makes paths containing spaces or punctuation safe in the shell.
        script = (
            'on run\n  do shell script "cd " & quoted form of '
            + applescript_string(project) + ' & " && " & quoted form of '
            + applescript_string(python)
            + ' & " -m launchers.launch_studio >/dev/null 2>&1 </dev/null"\nend run\n'
        )
        with TemporaryDirectory() as temp:
            source = Path(temp) / "studio-launcher.applescript"
            source.write_text(script, encoding="utf-8")
            subprocess.run(["osacompile", "-o", str(application), str(source)], check=True)
        plist_path = application / "Contents/Info.plist"
        with plist_path.open("rb") as handle:
            info = plistlib.load(handle)
        info["CFBundleIdentifier"] = "local.nextdraw.portrait-studio"
        info["CFBundleName"] = "NextDraw Portrait Studio"
        info["NSCameraUsageDescription"] = "Capture a visitor photo to create a continuous-line portrait for the NextDraw."
        with plist_path.open("wb") as handle:
            plistlib.dump(info, handle)
        subprocess.run(["codesign", "--force", "--sign", "-", str(application)], check=True)
        print(f"Application shortcut created: {application}")
    elif sys.platform.startswith("linux"):
        entry = ("[Desktop Entry]\nType=Application\nVersion=1.0\nName=NextDraw Portrait Studio\n"
                 "Comment=Capture a photo and draw a continuous-line portrait\n"
                 f"Exec={desktop_string(python)} -m launchers.launch_studio\n"
                 f"Path={project}\nTerminal=false\nCategories=Graphics;\n")
        applications = Path.home() / ".local/share/applications"
        applications.mkdir(parents=True, exist_ok=True)
        target = applications / "nextdraw-portrait-studio.desktop"
        target.write_text(entry, encoding="utf-8")
        target.chmod(0o755)
        print(f"Application menu shortcut created: {target}")
    else:
        raise RuntimeError("Use the development launcher on Windows. Deployment targets are Mac and Raspberry Pi.")


if __name__ == "__main__":
    install_launchers()
