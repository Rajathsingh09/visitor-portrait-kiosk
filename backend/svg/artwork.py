"""Gemini artwork, fixed-fit pen paths, and local NextDraw plans."""
import json
import os
import re
from pathlib import Path
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw

from backend.generation.service import LEGACY_PATTERN_GUIDE, generate_image
from backend.svg.portrait import continuous_route, plot_settings
from backend.styles.catalog import AI_GUIDED_STYLES
from backend.svg.preparation import (fit_strokes, prepare_ai_guide,
                                 save_ai_photo_qr_variant, save_guided_variant, trace_art)
from backend.svg.text import word_paths
from backend.svg.words import outline_paths

from backend.styles.gallery import ROOT, SINGLE_STROKE_STYLES, layout
from experiments.generators.cmyk import PENS

SVG = "{http://www.w3.org/2000/svg}"
INKSCAPE = "{http://www.inkscape.org/namespaces/inkscape}"
ET.register_namespace("", SVG[1:-1])
ET.register_namespace("inkscape", INKSCAPE[1:-1])
NUMBER = r"(-?(?:\d+(?:\.\d*)?|\.\d+))"
COORDINATE = re.compile(r"([ML])\s*" + NUMBER + r"\s*,\s*" + NUMBER)


def write_atomic(path, contents):
    temporary = path.with_name(path.name + ".part")
    temporary.write_bytes(contents)
    temporary.replace(path)


def write_json(path, value):
    write_atomic(path, json.dumps(value, ensure_ascii=False).encode("utf-8"))


def read_generation(folder):
    metadata = folder / "generation.json"
    return json.loads(metadata.read_text(encoding="utf-8")) if metadata.is_file() else {}


def language(text):
    if any("\u0c80" <= char <= "\u0cff" for char in text):
        return "Kannada"
    if any("\u0900" <= char <= "\u097f" for char in text):
        return "Hindi"
    return "English"


def generate(folder, payload):
    image = folder / "gemini.png"
    if image.is_file():
        return
    words = payload["words"]
    photo = cv2.imread(str(folder / "capture.jpg"))
    if photo is None:
        raise ValueError("The saved visitor photo could not be opened.")
    result, metadata = generate_image(photo, payload["style"], words=words,
        language=language(words), subject_mode=payload["subjects"],
        subject_count=payload.get("subject_count"))
    success, encoded = cv2.imencode(".png", result)
    if not success:
        raise ValueError("Could not save the generated artwork.")
    # Recovery can reuse a saved image only after its rendering pipeline was recorded.
    write_json(folder / "generation.json", metadata)
    write_atomic(image, encoded.tobytes())


def parse_svg(path):
    strokes = []
    for element in ET.parse(path).iter(SVG + "path"):
        commands = COORDINATE.findall(element.attrib["d"])
        if (len(commands) < 2 or commands[0][0] != "M" or any(c != "L" for c, _, _ in commands[1:])
                or COORDINATE.sub("", element.attrib["d"]).strip()):
            raise ValueError("The SVG contains unexpected pen commands.")
        strokes.append(np.asarray([(float(x), float(y)) for _, x, y in commands]))
    return strokes


def cmyk_layers(image):
    """Vectorize the four visible ink colors in the finished Gemini sketch."""
    hue, saturation, value = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2HSV))
    palette = np.uint8([[tuple(bytes.fromhex(color[1:])) for _, _, color, _ in PENS[:3]]])
    ink_hues = cv2.cvtColor(palette, cv2.COLOR_RGB2HSV)[0, :, 0].astype(np.int16)
    distances = np.abs(hue[:, :, None].astype(np.int16) - ink_hues)
    distances = np.minimum(distances, 180 - distances)
    nearest = distances.argmin(axis=2)
    layers = []
    for index, (ink, label, color, _) in enumerate(PENS):
        if ink == "black":
            mask = (saturation < 55) & (value < 180)
        else:
            mask = (saturation >= 55) & (value >= 80) & (nearest == index) & (distances[:, :, index] <= 22)
        binary = cv2.cvtColor(np.uint8(~mask) * 255, cv2.COLOR_GRAY2BGR)
        try:
            paths = trace_art(binary, min_length=5, keep_dots=False)
        except ValueError as error:
            raise ValueError(f"The CMYK sketch cannot be plotted in {label}: {error}") from error
        layers.append((label, color, paths))
    return layers


def live_layers(folder, payload, config):
    key = payload["style"]
    image = cv2.imread(str(folder / "gemini.png"))
    if image is None:
        raise ValueError("The saved Gemini image could not be opened.")
    if (key in AI_GUIDED_STYLES
            and read_generation(folder).get("generation_pipeline", LEGACY_PATTERN_GUIDE) == LEGACY_PATTERN_GUIDE):
        # Existing jobs may already have paid for a tonal guide and have no final SVG yet.
        if payload["subjects"] == "group":
            # The solo guide crop selects its largest component. Keep every head
            # when Gemini returns a group with disconnected silhouettes.
            y, x = np.nonzero(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) < 238)
            if not len(x):
                raise ValueError("Gemini returned no visible subjects.")
            guide = image[y.min():y.max() + 1, x.min():x.max() + 1]
        else:
            guide = prepare_ai_guide(image)
        rendered = save_guided_variant(key, folder, guide, payload, config, {"preview_url": ""})
        if rendered.get("layers"):
            return [(entry["label"], entry["color"], parse_svg(folder / Path(entry["svg_url"]).name))
                    for entry in rendered["layers"] if entry["stroke_count"]]
        return [("Black", "#191919", parse_svg(folder / Path(rendered["svg_url"]).name))]
    if key == "photo_qr":
        variant = save_ai_photo_qr_variant(folder, image, config, {})
        return [("Black", "#191919", parse_svg(folder / Path(variant["svg_url"]).name))]
    if key == "words":
        return [("Black", "#191919", outline_paths(image, config))]
    if key == "cmyk":
        return cmyk_layers(image)
    if key in ("spiral", "tsp"):
        paths = trace_art(image, maximum_curves=600, keep_dots=False)
        return [("Black", "#191919", paths if len(paths) == 1 else [continuous_route(paths, max_bridge=6)])]
    detailed = key in ("ascii", "dithering", "halftone")
    paths = trace_art(image, min_length=0 if detailed else 5,
                      maximum_curves=100000 if detailed else 12000)
    if key == "continuous":
        if len(paths) > 600:
            raise ValueError("This continuous drawing is too detailed to route. Try another style.")
        paths = [continuous_route(paths)]
    return [("Black", "#191919", paths)]


def caption_strokes(payload, config, artwork):
    caption = payload["caption"]
    if not caption:
        return []
    curves, _, _ = word_paths(caption, language(caption))
    curves = [path for path in curves if len(path) > 1]
    if not curves:
        raise ValueError("The caption has no drawable characters.")
    side = payload["caption_position"]
    if side == "left":
        curves = [np.column_stack((path[:, 1], -path[:, 0])) for path in curves]
    elif side == "right":
        curves = [np.column_stack((-path[:, 1], path[:, 0])) for path in curves]
    low, high = artwork.min(axis=0), artwork.max(axis=0)
    margin = config["margin_mm"]
    w, h = config["width_mm"], config["height_mm"]
    area = {
        "top": ([margin, margin], [w - margin, low[1] - 2]),
        "bottom": ([margin, high[1] + 2], [w - margin, h - margin]),
        "left": ([margin, margin], [low[0] - 2, h - margin]),
        "right": ([high[0] + 2, margin], [w - margin, h - margin]),
    }[side]
    bounds = np.asarray(area, dtype=float)
    points = np.concatenate(curves)
    span = np.maximum(np.ptp(points, axis=0), 1e-6)
    thickness_axis = 0 if side in ("left", "right") else 1
    scale = min((bounds[1] - bounds[0] - 0.35) / span)
    scale = min(scale, 4 / span[thickness_axis])
    if span[thickness_axis] * scale < 2.0:
        raise ValueError("The caption is too long for that edge. Use fewer characters.")
    midpoint = (points.max(axis=0) + points.min(axis=0)) / 2
    return [(path - midpoint) * scale + bounds.mean(axis=0) for path in curves]


def pen_warmup_stroke():
    # In machine coordinates. The home origin is at the edge of XY travel.
    # This spiral fills a 2.8 mm disk and takes about 2 s at the kiosk profile.
    steps = np.arange(349)
    angle = steps * (np.pi / 12)
    radius = 1.4 * (1 - np.abs(2 * steps / steps[-1] - 1))
    return 2 + np.column_stack((radius * np.cos(angle), radius * np.sin(angle)))


def export_svg(file, groups, width, height, *, warmup=False):
    document = ET.Element(SVG + "svg", width=f"{width}mm", height=f"{height}mm",
                          viewBox=f"0 0 {width} {height}")
    if warmup:
        groups = [("Pen warm-up", groups[0][1], [pen_warmup_stroke()]), *groups]
    for index, (name, color, strokes) in enumerate(groups):
        group = ET.SubElement(document, SVG + "g", {"id": name.lower().replace(" ", "-"), "fill": "none",
                              "stroke": color, "stroke-width": "0.35", "stroke-linecap": "round",
                              "stroke-linejoin": "round"})
        if warmup:
            group.set(INKSCAPE + "groupmode", "layer")
            group.set(INKSCAPE + "label", f"{index} {name}" if index else "0+G4 Pen warm-up")
        for line in strokes:
            coordinates = " L ".join(f"{x:.4f},{y:.4f}" for x, y in line)
            ET.SubElement(group, SVG + "path", d="M " + coordinates)
    write_atomic(file, ET.tostring(document, encoding="utf-8", xml_declaration=True))


def render_png(file, layers, width, height):
    scale = 6
    size = (width * scale, height * scale)
    image = Image.new("RGB", size, "white")
    for _, color, strokes in layers:
        ink = Image.new("RGB", size, "white")
        draw = ImageDraw.Draw(ink)
        for line in strokes:
            draw.line([tuple(point * scale) for point in line], fill=color, width=2, joint="curve")
        image = ImageChops.multiply(image, ink)
    temporary = file.with_suffix(".part")
    image.save(temporary, format="PNG")
    temporary.replace(file)


def prepare(folder, payload, style, demo):
    config = layout(payload["paper_size"], payload["orientation"])
    if demo:
        saved_group = ROOT / "portraits" / "portrait-20261203-151356-704900.svg"
        if style.key == "continuous" and payload["subjects"] == "group" and saved_group.is_file():
            layers = [("Black", "#191919", parse_svg(saved_group))]
        else:
            layers = [(name, color, parse_svg(file)) for name, color, file in style.passes]
    else:
        layers = live_layers(folder, payload, config)
    flat = [path for _, _, paths in layers for path in paths]
    if style.key == "words" and not demo:
        artwork = layers
    else:
        fitted = iter(fit_strokes(flat, config))
        artwork = [(name, color, [next(fitted) for _ in paths]) for name, color, paths in layers]
    extras = caption_strokes(payload, config, np.concatenate([p for _, _, paths in artwork for p in paths]))
    if extras:
        for index, (name, color, paths) in enumerate(artwork):
            if name == "Black":
                artwork[index] = (name, color, paths + extras)
                break
        else:
            artwork.append(("Black", "#191919", extras))
    width, height = config["width_mm"], config["height_mm"]
    export_svg(folder / "portrait.svg", artwork, width, height)
    render_png(folder / "preview.png", artwork, width, height)
    settings = plot_settings()
    settings.update(speed_pendown=80, accel=75)
    if style.key not in SINGLE_STROKE_STYLES:
        settings["reordering"] = 2
    write_json(folder / "profile.json", settings)
    passes = []
    for index, (name, color, paths) in enumerate(artwork):
        # The sheet's long edge stays along machine X for every paper size.
        # Rotate portrait artwork before adding the machine-home warm-up.
        if config["orientation"] == "portrait":
            paths = [np.column_stack((height - path[:, 1], path[:, 0])) for path in paths]
            w, h = height, width
        else:
            w, h = width, height
        file = f"pass-{index}.svg"
        export_svg(folder / file, [(name, color, paths)], w, h, warmup=True)
        passes.append({"name": name, "file": file})
    return passes
