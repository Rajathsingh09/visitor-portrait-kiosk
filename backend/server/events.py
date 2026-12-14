"""Small durable run log; never log credentials or image bytes."""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from backend.config.paths import DATA_ROOT

LOG_PATH = DATA_ROOT / "portrait-events.jsonl"
_lock = threading.Lock()


def record_event(event, **fields):
    entry = {"time_utc": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    text = json.dumps(entry, ensure_ascii=False, default=str)
    text = re.sub(r"(?:AQ\.|AIza|sk-)[A-Za-z0-9_-]+", "[redacted]", text)
    try:
        with _lock, LOG_PATH.open("a", encoding="utf-8") as output:
            output.write(text + "\n")
    except OSError:
        pass
