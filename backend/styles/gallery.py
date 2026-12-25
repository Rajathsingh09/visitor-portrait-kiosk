"""The saved AI catalogue and first-pass drawing ranges."""
import csv
import json
import os
from dataclasses import dataclass
from pathlib import Path

from backend.styles.catalog import LABELS
from backend.config.paths import PROJECT_ROOT, DATA_ROOT
from backend.config.environment import project_path

ROOT = PROJECT_ROOT
OUTPUT = DATA_ROOT
PAPERS = {"A4": (210, 297), "A5": (148, 210), "A6": (105, 148), "POSTCARD": (90, 140)}
DEFAULT_PAPER = "A6"
MARGIN = 8
COVERAGE = 0.70
PEN_MM = 0.35
SINGLE_STROKE_STYLES = frozenset(("continuous", "tsp", "spiral"))
SIMPLE_STYLES = frozenset(("continuous", "hatching", "words", "contour"))
KIOSK_MOTION_SETTINGS = dict(speed_pendown=100, speed_penup=95, accel=95)
MOTION_PROFILE = "100-95-95-home-warmup-scaled-frame"


def layout(paper, orientation):
    width, height = PAPERS[paper]
    if orientation == "landscape":
        width, height = height, width
    return dict(paper=paper, orientation=orientation, width_mm=width, height_mm=height,
                margin_mm=MARGIN, coverage=COVERAGE, pen_width_mm=PEN_MM)


@dataclass(frozen=True)
class Style:
    key: str
    title: str
    preview: Path
    passes: tuple
    timings: dict[tuple[str, str], float]
    width: float
    height: float

    def quote(self, paper=DEFAULT_PAPER, orientation="portrait", subjects="single"):
        center = self.timings.get((paper, orientation))
        if center is None:
            # Older timing CSVs have only the A5 portrait reference.
            config = layout(paper, orientation)
            scale = min((config["width_mm"] - 2 * MARGIN) * COVERAGE / self.width,
                        (config["height_mm"] - 2 * MARGIN) * COVERAGE / self.height)
            center = self.timings["A5", "portrait"] * (0.5 + 0.5 * scale)
        group = subjects == "group"
        return {"low_seconds": round(center * (0.65 if group else 0.80)),
                "high_seconds": round(center * (1.85 if group else 1.30)),
                "level": "simple" if self.key in SIMPLE_STYLES else "complex"}


def load_styles():
    root = project_path(os.environ.get('KIOSK_STYLE_LIBRARY'), 'assets/styles')
    comparison = json.loads((root / 'catalog.json').read_text(encoding='utf-8'))
    timings = project_path(os.environ.get('KIOSK_STYLE_TIMINGS'), 'assets/styles/standard-style-timings.csv')
    times = {}
    with timings.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if row["mode"] == "ai":
                page = row.get("paper", "A5"), row.get("orientation", "portrait")
                times.setdefault(row["style"], {})[page] = float(row["drawing_seconds"])

    def asset(url):
        path = (root / url).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError("Style asset is outside its catalogue.")
        return path

    styles = {}
    for item in comparison["variants"]:
        if item["category"] != "ai":
            continue
        key = item["style"]
        layers = tuple((layer["label"], layer["color"], asset(layer["svg_url"]))
                       for layer in item.get("layers", ()) if layer["stroke_count"])
        styles[key] = Style(key, item.get('title', LABELS.get(key, key)), asset(item["preview_url"]),
                            layers or (("Black", "#191919", asset(item["svg_url"])),),
                            times[key], item["artwork_width_mm"], item["artwork_height_mm"])
    return styles, asset(comparison['sample_photo'])
