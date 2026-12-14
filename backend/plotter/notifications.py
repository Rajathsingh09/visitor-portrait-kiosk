"""Completion callbacks for local development drawings."""
import base64
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from backend.config.paths import DEFAULT_DATA

LAST_COMPLETION = DEFAULT_DATA / "development-last-drawing.json"


def show_message(message):
    if sys.platform == "win32":
        quoted_message = message.replace("'", "''")
        script = ("$popup=New-Object -ComObject WScript.Shell; "
                  f"$null=$popup.Popup('{quoted_message}',30,'NextDraw drawing finished',64)")
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        shell = Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.Popen([str(shell), "-NoProfile", "-EncodedCommand", encoded],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    elif sys.platform == "darwin":
        script = f"display notification {json.dumps(message)} with title \"NextDraw drawing finished\""
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["notify-send", "NextDraw drawing finished", message],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def notify_completion(svg, seconds):
    """Record and show one completion alert after a successful physical run."""
    if (getattr(sys, "frozen", False) or os.environ.get("NEXTDRAW_DEPLOYED") == "1"
            or os.environ.get("NEXTDRAW_COMPLETION_ALERTS", "1").lower() in ("0", "false", "off")):
        return False
    if not math.isfinite(seconds) or seconds < 0:
        return False
    try:
        total = round(seconds)
        message = f"Drawing finished in {total // 60} min {total % 60} sec."
        svg = Path(svg)
        record = {"svg": str(svg), "actual_seconds": round(seconds, 2),
                  "finished_at": time.time(), "message": message}
        pending = svg.with_suffix(".completion.part")
        pending.write_text(json.dumps(record, indent=2), encoding="utf-8")
        pending.replace(svg.with_suffix(".completion.json"))
        LAST_COMPLETION.parent.mkdir(parents=True, exist_ok=True)
        pending = LAST_COMPLETION.with_suffix(".part")
        pending.write_text(json.dumps(record, indent=2), encoding="utf-8")
        pending.replace(LAST_COMPLETION)
        show_message(message)
        return True
    except Exception:
        logging.getLogger(__name__).warning("The completed drawing's development alert could not be shown.")
        return False


if __name__ == "__main__" and "--show-last" in sys.argv:
    if LAST_COMPLETION.exists():
        show_message(json.loads(LAST_COMPLETION.read_text(encoding="utf-8"))["message"])
    else:
        show_message("No completed development drawing has been recorded yet.")
