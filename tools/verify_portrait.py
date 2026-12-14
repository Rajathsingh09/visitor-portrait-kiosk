"""Read-only validation: this never connects to or moves the plotter."""
import json
import re
import xml.etree.ElementTree as ET
from backend.svg.portrait import OUTPUT, estimate_svg

portrait = json.loads((OUTPUT / "latest.json").read_text())
root = ET.parse(portrait["svg"]).getroot()
paths = root.findall(".//{http://www.w3.org/2000/svg}path")
style = portrait.get("drawing_style", "line_art")
assert len(paths) == (portrait["stroke_count"] if style == "floyd_steinberg" else 1)
assert all(len(re.findall("[Mm]", path.get("d"))) == 1 for path in paths)
assert all(path.get("fill", "none") == "none" for path in paths)
coordinates = [tuple(map(float, pair)) for pair in
               re.findall(r"([-\d.]+),([-\d.]+)", " ".join(path.get("d") for path in paths))]
assert coordinates
assert all(0 < x < 297 and 0 < y < 210 for x, y in coordinates)
estimate = estimate_svg(portrait["svg"])
assert estimate["seconds"] <= 110
assert estimate["pen_lifts"] == len(paths)
print("Verified style, stroke count, paper bounds and timing:", style, estimate)
