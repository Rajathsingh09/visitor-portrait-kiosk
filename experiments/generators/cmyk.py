"""Four registered pen separations with tone-controlled angled hatching."""

import math
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from PIL import Image, ImageChops, ImageDraw


PENS = (
    ('cyan', 'Cyan', '#00a6ce', 15),
    ('magenta', 'Magenta', '#d82476', 75),
    ('yellow', 'Yellow', '#e9b914', 0),
    ('black', 'Black', '#222222', 45),
)


def ink_planes(image):
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB).astype(np.float32) / 255
    luminance = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    subject = luminance[luminance < .97]
    if subject.size:
        low, high = np.percentile(subject, [3, 97])
        if high - low > .07:
            luminance = np.clip((luminance - low) / (high - low), 0, 1)
    smooth = cv2.GaussianBlur(luminance, (0, 0), 3)
    luminance = np.clip(luminance + .5 * (luminance - smooth), 0, 1)
    # Use black for neutral density and the colour inks for the residual differences.
    black = .96 * (1 - luminance) ** 1.34
    chroma = np.clip((rgb.max(axis=2, keepdims=True) - rgb) * 1.45, 0, 1)
    return np.dstack((chroma, black))


def hatch_plane(plane, artwork, origin, angle, pitch, phase):
    radians = math.radians(angle)
    direction = np.array([math.cos(radians), math.sin(radians)])
    normal = np.array([-direction[1], direction[0]])
    half_diagonal = np.linalg.norm(artwork) / 2
    line_count = math.ceil(half_diagonal / pitch) + 1
    slots = np.arange(-line_count, line_count + 1)
    distances = np.arange(-half_diagonal, half_diagonal + .18, .18)
    points = ((slots[:, None, None] + phase / 4) * pitch * normal
              + distances[None, :, None] * direction + artwork / 2)
    height, width = plane.shape
    coordinates = points / artwork * [width - 1, height - 1]
    inside = np.all((points >= 0) & (points <= artwork), axis=2)
    tones = cv2.remap(plane, coordinates[..., 0].astype(np.float32),
                      coordinates[..., 1].astype(np.float32), cv2.INTER_LINEAR,
                      borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    # Stagger short hatch segments across rows so midtones retain fine detail.
    base = np.array([[0, 2], [3, 1]])
    screen = np.block([[4 * base, 4 * base + 2], [4 * base + 3, 4 * base + 1]])
    blocks = np.floor(distances / .9).astype(int)
    thresholds = (screen[(slots[:, None] + phase) % 4, (blocks[None, :] + phase * 2) % 4] + .5) / 16
    ink = inside & (tones > thresholds)
    paths = []
    for index, row in enumerate(ink):
        transitions = np.diff(np.r_[False, row, False].astype(np.int8))
        runs = list(zip(np.flatnonzero(transitions == 1), np.flatnonzero(transitions == -1) - 1))
        if index % 2:
            runs.reverse()
        for start, end in runs:
            if end - start >= 2:
                endpoints = [end, start] if index % 2 else [start, end]
                paths.append(points[index, endpoints] + origin)
    return paths


def cmyk_hatches(image, layout, nominal_pitch=.60):
    planes = ink_planes(image)
    page = np.array([layout['width_mm'], layout['height_mm']])
    available = (page - 2 * layout['margin_mm']) * layout['coverage'] - layout['pen_width_mm']
    aspect = np.array([image.shape[1], image.shape[0]])
    artwork = aspect * min(available / aspect)
    origin = (page - artwork) / 2
    pitch = max(nominal_pitch, layout['pen_width_mm'] * 1.5)
    layers = []
    for channel, (key, label, color, angle) in enumerate(PENS):
        paths = hatch_plane(planes[..., channel], artwork, origin, angle, pitch, channel)
        layers.append(dict(key=key, label=label, color=color, angle=angle, paths=paths))
    if not any(layer['paths'] for layer in layers):
        raise ValueError('The photo has no visible tones for CMYK hatching.')
    return layers


def render_layers(layers, layout, dpi=16):
    """Render on a shared page and approximate transparent pen overlap."""
    size = tuple(round(layout[key] * dpi) for key in ('width_mm', 'height_mm'))
    pen_width = max(1, round(layout['pen_width_mm'] * dpi))
    combined = Image.new('RGB', size, 'white')
    pages = []
    for layer in layers:
        page = Image.new('RGB', size, 'white')
        pen = ImageDraw.Draw(page)
        for path in layer['paths']:
            pen.line([tuple(point * dpi) for point in path], fill=layer['color'], width=pen_width)
        pages.append(page)
        combined = ImageChops.multiply(combined, page)
    return combined, pages


def layer_svg(layers, layout):
    """Use identical page coordinates in the composite and every pen separation."""
    width, height = (layout[key] for key in ('width_mm', 'height_mm'))
    namespace = 'http://www.inkscape.org/namespaces/inkscape'
    root = ET.Element('svg', {
        'xmlns': 'http://www.w3.org/2000/svg', 'xmlns:inkscape': namespace,
        'width': f'{width:g}mm', 'height': f'{height:g}mm', 'viewBox': f'0 0 {width:g} {height:g}',
    })
    for index, layer in enumerate(layers, 1):
        group = ET.SubElement(root, 'g', {
            'id': layer['key'], 'inkscape:groupmode': 'layer',
            'inkscape:label': f'{index} {layer["label"]}', 'stroke': layer['color'],
            'stroke-width': str(layout['pen_width_mm']), 'fill': 'none',
            'stroke-linecap': 'round', 'stroke-linejoin': 'round',
            'style': 'mix-blend-mode:multiply',
        })
        for start, end in layer['paths']:
            ET.SubElement(group, 'path', {'d': f'M {start[0]:.4f},{start[1]:.4f} L {end[0]:.4f},{end[1]:.4f}'})
    return ET.tostring(root, encoding='unicode')
