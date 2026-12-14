"""Comparable local records for preparation, simulation and completed physical plots."""
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading

from backend.server.events import record_event

FIELDS = ("event", "time_utc", "run_id", "drawing_style", "source_sha256", "settings_sha256",
          "requested_height_mm", "height_mm", "width_mm", "grid_rows", "grid_columns",
          "black_pixels", "stroke_count", "pen_lifts", "distance_m", "penup_distance_m",
          "total_distance_m", "seconds", "processing_seconds", "ai_seconds", "api_cost_usd", "actual_seconds",
          "comparison_reference_svg", "comparison_exact_source", "comparison_same_settings", "svg")
_lock = threading.Lock()


def source_digest(bgr):
    return hashlib.sha256(str(bgr.shape).encode() + bgr.tobytes()).hexdigest()


def append_metrics(result, event="prepared", actual_seconds=None):
    """CSV is a convenience export; the per-portrait JSON remains the primary record."""
    svg = Path(result["svg"])
    row = {**result, "event": event, "time_utc": datetime.now(timezone.utc).isoformat(),
           "run_id": svg.stem, "drawing_style": result.get("drawing_style", "line_art"),
           "actual_seconds": actual_seconds,
           "api_cost_usd": result.get("api_cost_usd", result.get("cost_estimate", {}).get("estimated_usd", 0)),
           "settings_sha256": hashlib.sha256(json.dumps(result.get("settings", {}), sort_keys=True).encode()).hexdigest()}
    try:
        path = svg.parent / "comparison-metrics.csv"
        with _lock:
            empty = not path.exists() or path.stat().st_size == 0
            with path.open("a", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
                if empty:
                    writer.writeheader()
                writer.writerow(row)
    except OSError as error:
        record_event("metrics_csv_unavailable", reason=str(error), svg=str(svg))
