"""Gemini style experiments using the existing client. No physical drawing entry point.

The browser sends a session key once; keys are never included in jobs or files.
All previews are rendered from the exported, fixed-width SVG pen paths.
"""
import hashlib
import json
import math
import copy
from pathlib import Path
import time
from xml.sax.saxutils import escape

import cv2
import numpy as np
from PIL import Image, ImageDraw

from ai_portrait import GEMINI_IMAGE_MODEL, configured_key, request_line_art, subject_prompt
from portrait_core import continuous_route, estimate_svg, plot_settings
from text_portrait import (centerlines, DEFAULT_WORDS, LANGUAGES, darkness_map,
                          ascii_paths, fill_words, clean_words)
from dither_portrait import linear_luminance, floyd_steinberg, black_run_strokes
from ai_text_portrait import text_art_prompt
from portrait_style_catalog import STYLE_ORDER, ADDITIONAL_STYLE_CATEGORIES, CATEGORY_LABELS, LABELS, RECIPES, REFERENCES, style_catalog
from portrait_style_catalog import AI_GUIDED_STYLES
from word_portrait import approved_preset, outline_paths
from word_prompts import word_prompt


PAPERS = {"A5": (148., 210.), "A6": (105., 148.)}
COMMON = """Use the supplied photograph as the identity reference. Draw only the visitor's
head, full hair silhouette and a little neck. Preserve facial proportions, expression,
hairline, hairstyle and beard exactly. No beautification or invented glasses. White
background, with clear white margins around the complete hair and chin. Omit the room,
clothing, shoulders, text and decorations. Black ink only, uniform fine pen strokes.
No broad strokes or solid black regions. This image will become real pen centerlines.
"""
PROMPTS = {
    "continuous": subject_prompt("single", 1),
    "contour": COMMON + "Create a clean contour portrait. Separate strokes and pen lifts are allowed. "
    "Use accurate outlines of eyes, brows, nose, lips, jaw, hair locks and beard. "
    "No artificial lines joining separate features. No shading, grey, hatching or stippling. "
    "Use moderate sparse detail, prioritising likeness.",
    "hatching": COMMON + "Create a restrained crosshatched pen portrait. Use sparse clean contours "
    "and thin separated parallel strokes to describe facial volumes and hair. Add a second "
    "hatch direction only in darker shadows. White paper must remain clearly visible between "
    "all strokes, even in hair and beard. No grey washes, filled shadows or dense scribbles. "
    "Independent strokes and pen lifts are allowed. Prioritise likeness and economical ink.",
}
PROMPTS['dithering'] = COMMON + (
    'Create a FINISHED black-and-white dither-look portrait, visually guided by Floyd–Steinberg '
    'error diffusion. Use small discrete, fixed-weight black marks and white paper; higher local '
    'mark density means darker tone. Keep lighter facial areas sparse, midtones finely patterned '
    'and hair/beard recognisable without merging into filled black shapes. No grey shading, '
    'continuous face outline, hatching, letters, captions or stipple ornament. Separate small '
    'marks are allowed and must remain visible enough to vectorise. Preserve facial proportions.'
)
PROMPTS['ascii'] = text_art_prompt(style='ascii')
PROMPTS['words'] = text_art_prompt(style='word_portrait', words=DEFAULT_WORDS['English'], layout='Follow contours')
LIGHT_AI_PROMPTS = {
    'hatching': COMMON + (
        'Create a LIGHT, low-density crosshatched portrait with abundant white space. '
        'Use a few accurate contour lines and short, widely spaced parallel hatch strokes. '
        'Leave the forehead, cheeks and highlights mostly unmarked. Keep gaps at least four '
        'pen-stroke widths between neighbouring hatch lines. Use a second crossing direction '
        'only in a few small deepest-shadow patches, never across whole facial surfaces. '
        'Describe hair with a few separated flowing locks and the beard with its boundary '
        'and a small number of directional strokes; do not shade every strand. '
        'Keep the hair and beard interiors mostly white. No dense mesh, repeated overlapping '
        'hatches, broad outlines, solid black fill or grey shading. Preserve recognisable '
        'eyes, nose, lips, hair silhouette and beard shape. Separate pen lifts are allowed.'
    ),
    'dithering': COMMON + (
        'Create a balanced MEDIUM-LIGHT black-and-white dither-look portrait, visually inspired '
        'by Floyd–Steinberg error diffusion. Use a coarse scattering of small, isolated, '
        'fixed-weight black marks. Aim for about 70 to 75 percent white space inside the head '
        'bounding box. Leave forehead and cheek highlights mostly empty. Use moderate, visibly '
        'separated mark density throughout the hair mass and beard to show their full volume, '
        'parting, cheek boundary, moustache and bottom silhouette. Hair and beard must read '
        'as recognisable dark masses from a distance, rather than faint dotted outlines. '
        'Keep small white gaps between marks even in these darker regions. Concentrate '
        'extra marks at eyes, nostrils, lip seam and deepest shadows without darkening the whole face. '
        'Do not merge marks into dense clusters, lace, maze patterns or large black patches. '
        'No continuous contours, hatching, lettering, grey shading, clothes or background. '
        'Preserve the face proportions and expression even when omitting minor texture.'
    ),
    'ascii': (
        'Create the FINISHED MEDIUM-LIGHT ASCII portrait from the supplied photograph. '
        'Show only the main visitor’s complete head, hair, beard and a little neck on pure '
        'white; omit shoulders, clothes and the room. Preserve the actual facial proportions, '
        'expression, hairline, hair silhouette and beard boundary. Use a coarse monospaced '
        'grid about 48 columns wide across the head, with large individually readable glyphs. '
        'Use only real ASCII characters from this palette: space . : - = + * # % @. '
        'Place at most one glyph in each cell and align glyphs in straight rows and columns. '
        'The alignment grid is INVISIBLE: do not draw cell borders, boxes, squares, table lines '
        'or any enclosure around a glyph. Leave bare white paper between the characters. '
        'Keep about half the cells empty overall. Leave the forehead and cheeks mostly white, '
        'but use more occupied cells and medium-weight +, = and * characters inside the hair '
        'and beard. Preserve their complete volume, hair parting, moustache, cheek boundary '
        'and lower beard silhouette; they must not disappear into faint dotted outlines. '
        'Use dots, colons and hyphens in lighter skin areas. Use @, # or % sparingly in the '
        'deepest hair and beard shadows, without forming solid blocks. '
        'Leave generous horizontal and vertical gaps between visible glyphs. Use one fixed '
        'fine pen width. All visible ink must belong to these actual ASCII characters. '
        'No independent facial outlines, normal hair strokes, pseudo-letters, continuous '
        'curves, stippling outside characters, solid fills, captions, borders or grey tones. '
        'Do not shrink characters into tiny texture to recover detail. Preserve likeness '
        'through the placement of fewer characters. Separate pen lifts are allowed.'
    ),
}
# One line, clean contours and cross-hatching use Style Refiner's recipes and label;
# Word portrait keeps this worktree's own prompt and label.
PROMPT_REVISION = 'economical-solo-contours-v2'
PROMPT_REVISIONS = {'words': 'word-reference-source-faithful-monochrome-v6'}
# Fixed Gemini seeds make repeat generations as similar as the API allows (best effort,
# not guaranteed identical). Each generation records the seed it used.
GEMINI_SEEDS = {'continuous': 1101, 'contour': 1102, 'hatching': 1103, 'words': 1104}
ECONOMICAL_AI_INSTRUCTIONS = {
    'contour': (
        '\nUse the economical stencil-like treatment of a small pen portrait. Keep the complete '
        'head silhouette and essential eye, nose, mouth and beard boundaries. Describe hair with '
        'a small number of long flowing locks, roughly eight to sixteen main curves across the '
        'whole hairstyle. Describe the beard with its boundary and only a few directional curves. '
        'Use simple eyebrow shapes. Omit individual eyebrow hairs, eyelashes, pores, wrinkles, '
        'tiny beard hairs, short scratch marks and secondary parallel contours. Leave the forehead, '
        'cheeks and the interiors of hair and beard white. Preserve the distinctive proportions '
        'and expression through placement of the essential contours.'
    ),
}
PHOTO_ENHANCEMENT_STYLES = frozenset(('continuous', 'contour', 'words'))
PHOTO_ENHANCEMENT = (
    'Create an enhanced sketch from the UPLOADED PHOTOGRAPH in image 1, in the requested art style. '
    'This input is a photograph, not an existing sketch. Preserve the person’s identity, '
    'facial proportions, head angle and expression. Improve clarity and likeness of the eyes, '
    'hair and beard in the sketch; do not beautify or change the photographed features. '
    'Remove background noise and retain the subject’s composition. Return only the finished '
    'sketch on plain white: no labels, frame or photo collage. The output must remain '
    'suitable for one fixed-width black pen. Follow these style constraints:\n'
)


def comparison_categories(data):
    values = data.get('categories')
    if values is None:
        return tuple(CATEGORY_LABELS) if data.get('hybrid', True) else ('ai',)
    if (not isinstance(values, list) or not values or
            any(not isinstance(v, str) or v not in CATEGORY_LABELS for v in values)):
        raise ValueError('Choose AI, Offline + AI enhancement, or Pure offline.')
    return tuple(v for v in CATEGORY_LABELS if v in values)


def comparison_styles(data):
    values=data.get('styles',list(STYLE_ORDER))
    all_styles=(*STYLE_ORDER,*ADDITIONAL_STYLE_CATEGORIES)
    if not isinstance(values,list) or not values or any(not isinstance(v,str) or v not in all_styles for v in values):
        raise ValueError('Choose one or more supported sketch styles.')
    return tuple(s for s in all_styles if s in values)


def enhancement_prompt(style, data):
    return ('Enhance the OFFLINE SKETCH in image 1; do not replace it with another art style. '
            'Image 2 is the original photograph for identity and facial proportions only. '
            'Improve the existing sketch’s likeness, eyes, hair and beard, remove background noise, '
            'and retain its composition and characteristic marks. Return only the finished enhanced '
            'sketch on plain white: no labels, frame or photo collage. The output must remain '
            'suitable for one fixed-width black pen. Follow these style constraints:\n'
            + ('For the word-contour output, replace any dense tone-fill arrangement in the offline '
               'guide with sparse readable words following selected facial contours. Preserve likeness '
               'and framing, not the guide’s grid or letter density.\n' if style=='words' else '')
            + sketch_prompts(data)[style])


def text_options(data):
    language = data.get('language', 'English')
    if language not in LANGUAGES:
        raise ValueError('Choose English, Hindi, or Kannada for Word sketching.')
    if data.get('word_size', 'Standard') not in ('Standard', 'Large'):
        raise ValueError('Choose Standard or Large lettering for Word sketching.')
    words, tokens = clean_words(data.get('words', DEFAULT_WORDS[language]), language)
    if len(words) > 20:
        raise ValueError('Enter up to 20 characters, including spaces, for Word sketching.')
    return language, words, tokens


def sketch_prompts(data):
    language, words, _ = text_options(data)
    detail = 'Coarse' if data.get('word_size') == 'Large' else 'Standard'
    return {**PROMPTS, 'words': text_art_prompt(style='word_portrait', words=words, language=language,
                                             layout='Follow contours', detail=detail)}


AI_TONE_GUIDE_PROMPT = (
    'Create a clean, realistically shaded colour head portrait of the same person in the uploaded photo. '
    'This image is a tone reference for a pen plotter. Show the complete head, natural hair silhouette, '
    'beard and a small amount of neck, centred on a pure white background. Remove the room and clothing. '
    'Preserve the exact face shape, head angle, eye spacing, expression, hair part and beard boundary. '
    'Make both eyes and the mouth clear. Open the deep facial shadows and preserve separation between the hair, '
    'beard and skin. Use natural skin and hair colours, soft even light and smooth continuous shading. '
    'Keep bright areas distinct from midtones and keep the entire silhouette inside the frame. '
    'Do not draw ink strokes, patterns, dots, mesh, text, frames or decorative marks.'
)


GROUP_PHOTO_CONTEXT = (
    'GROUP PHOTO COMPOSITION\n'
    'Include EVERY person visible in the uploaded photograph in one shared portrait. '
    'Count the people yourself; do not select only the central or largest face. '
    'Preserve each identity, actual expression, head angle, relative head size, left-to-right '
    'position, closeness, touching and overlaps. Do not separate the people into individual '
    'panels, rearrange heads, combine faces or invent hidden features. Apply the selected '
    'style to each person while retaining their photographed arrangement. References to '
    'the person, visitor, head or face in the following style instructions apply to every '
    'person in this group. Remove the room, clothing and blank photographic padding. '
    'Keep every complete head and its actual hair silhouette within clear white margins. '
    'Preserve the group composition without omitting people or details merely to meet a '
    'time target. Use only black on white, with no coloured accents. Do not invent or '
    'embellish anatomy, accessories, marks, symbols or decorations. Existing small facial '
    'marks must retain their observed count, shape, size and position in black; add no text '
    'or emblems to them. Follow the selected art treatment below.'
)


def comparison_prompts(data):
    prompts = {**sketch_prompts(data), **LIGHT_AI_PROMPTS}
    prompts['photo_qr'] = (
        'Create black-on-white QR portrait art based on the uploaded photograph. Build the entire '
        'face from crisp square black and white pixel cells of one consistent size. Make the hair '
        'silhouette, beard, eyes and expression recognisable. Show the head only and replace the '
        'room and clothing with white. Use exactly three classic concentric square finder patterns '
        'in the top-left, top-right and bottom-left corners of the square design. Make the face '
        'read clearly in the space between them with binary error-diffusion-like pixel texture. '
        'Use a visibly regular grid, generous white margins, and flat pure black and white. '
        'No outlines, smooth grayscale, frame, text or extra decoration. This is visual art.'
    )
    prompts.update({style: AI_TONE_GUIDE_PROMPT for style in AI_GUIDED_STYLES})
    prompts = {style: prompt + ECONOMICAL_AI_INSTRUCTIONS.get(style, '')
               for style, prompt in prompts.items()}
    prompts = {style: (PHOTO_ENHANCEMENT + prompt if style in PHOTO_ENHANCEMENT_STYLES else prompt)
               for style, prompt in prompts.items()}
    language, words, _ = text_options(data)
    prompts['words'] = word_prompt(words, language)
    subject_mode = data.get('subject_mode', 'single')
    if subject_mode not in ('single', 'group'):
        raise ValueError('Choose a single or group portrait.')
    if subject_mode == 'group':
        prompts['words'] = approved_preset()['subject_prompts']['group'] + '\n\n' + prompts['words']
        for style in ('continuous', 'contour', 'hatching'):
            recipe = prompts[style].replace(
                '\nSINGLE VISITOR: Draw only the main centred person in the cropped photograph.', '')
            prompts[style] = GROUP_PHOTO_CONTEXT + '\n\n' + recipe
    return prompts


def layout_options(data):
    paper = data.get("paper", "A5")
    orientation = data.get("orientation", "portrait")
    if paper not in PAPERS or orientation not in ("portrait", "landscape"):
        raise ValueError("Choose A5/A6 and portrait/landscape.")
    coverage = float(data.get("coverage", .70))
    if not math.isfinite(coverage) or not .1 <= coverage <= 1:
        raise ValueError("Portrait size must be between 10% and 100%.")
    width, height = PAPERS[paper]
    if orientation == "landscape":
        width, height = height, width
    return dict(paper=paper, orientation=orientation, coverage=coverage,
                width_mm=width, height_mm=height, margin_mm=8., pen_width_mm=.35)


def fit_strokes(strokes, layout):
    strokes = [np.asarray(p, dtype=float) for p in strokes if len(p) >= 2]
    if not strokes:
        raise ValueError("No drawable strokes found.")
    all_points = np.concatenate(strokes)
    if all_points.ndim != 2 or all_points.shape[1] != 2 or not np.isfinite(all_points).all():
        raise ValueError("Invalid pen coordinates.")
    lo, hi = all_points.min(0), all_points.max(0)
    span = hi - lo
    if span.max() < 1e-6:
        raise ValueError("The artwork has no measurable size.")
    page = np.array([layout["width_mm"], layout["height_mm"]])
    available = (page - 2 * layout["margin_mm"]) * layout["coverage"]
    scale = min(available / np.maximum(span, 1e-6))
    return [(p - (lo + hi) / 2) * scale + page / 2 for p in strokes]


DOT_PEN_PITCH = 2.5  # pixels between spiral turns in a filled dot, close to Gemini's line width


def solid_dots(ink):
    """Small solid marks (bindi, pupils, moles) as (centre_x, centre_y, radius) in pixels.

    Thinning shrinks a filled dot to a speck that the length filter discards,
    so dots are found separately: an opening removes thin lines and keeps
    filled areas; only small, compact, well-filled shapes count as dots.
    """
    solid = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)))
    count, _, stats, centres = cv2.connectedComponentsWithStats(solid, connectivity=8)
    dots = []
    for index in range(1, count):
        x, y, w, h, area = stats[index]
        diameter = math.sqrt(4 * area / math.pi)
        if 5 <= diameter <= 40 and max(w, h) <= 1.8 * min(w, h) and area >= .55 * w * h:
            dots.append((float(centres[index][0]), float(centres[index][1]), diameter / 2))
    return dots


def dot_spiral(cx, cy, radius, pitch=DOT_PEN_PITCH):
    """One pen-down spiral from the dot's edge to its centre that fills it."""
    outer = max(radius - pitch / 2, .8)
    turns = max(1., outer / pitch)
    angle = np.linspace(0, 2 * math.pi * turns, max(12, int(36 * turns)))
    r = outer * (1 - angle / angle[-1])
    return np.column_stack([cx + r * np.cos(angle), cy + r * np.sin(angle)])


def trace_art(bgr, min_length=5., maximum_curves=12000, keep_dots=None):
    height, width = bgr.shape[:2]
    scale = min(1., 1024 / max(height, width))
    if scale < 1:
        bgr = cv2.resize(bgr, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    ink = np.uint8(cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) < 180) * 255
    density = float(np.count_nonzero(ink) / ink.size)
    if density > .50:
        raise ValueError("The AI artwork contains too much filled black for a pen drawing.")
    strokes = [p for p in centerlines(ink)
               if len(p) >= 2 and np.linalg.norm(np.diff(p, axis=0), axis=1).sum() >= min_length]
    # Line styles drop short specks, which would also delete filled dots; add them back
    # as small spirals. Styles traced with min_length=0 already keep every mark.
    if keep_dots if keep_dots is not None else min_length > 0:
        strokes += [dot_spiral(*dot) for dot in solid_dots(ink)]
    if not strokes or len(strokes) > maximum_curves:
        raise ValueError("No usable lines or too many strokes; try less detail.")
    return strokes


def offline_contour(bgr):
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (round(gray.shape[1] * 512 / max(gray.shape)),
                             round(gray.shape[0] * 512 / max(gray.shape))))
    smooth = cv2.bilateralFilter(gray, 9, 45, 45)
    edges = cv2.Canny(smooth, 65, 140)
    return [p for p in centerlines(edges) if len(p) > 1 and
            np.linalg.norm(np.diff(p, axis=0), axis=1).sum() >= 7]


def offline_hatch(bgr):
    """Three tone thresholds control line occupancy, with constant pen width."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = cv2.resize(gray, (round(gray.shape[1] * 512 / max(gray.shape)),
                             round(gray.shape[0] * 512 / max(gray.shape))))
    gray = cv2.GaussianBlur(gray, (0, 0), 1.5)
    height, width = gray.shape
    radius = math.hypot(width, height)
    offsets = np.arange(-radius, radius + 1, 5.)
    along = np.arange(-radius, radius + 1, 1.)
    strokes = []
    for angle, threshold in ((45, 185), (135, 115), (0, 65)):
        rad = math.radians(angle)
        direction = np.array([math.cos(rad), math.sin(rad)])
        normal = np.array([-direction[1], direction[0]])
        for row, offset in enumerate(offsets):
            points = np.array([width / 2, height / 2]) + offset * normal + along[:, None] * direction
            inside = ((points >= 0) & (points <= [width - 1, height - 1])).all(axis=1)
            sampled = cv2.remap(gray, points[:, 0].astype(np.float32)[None],
                                points[:, 1].astype(np.float32)[None], cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_CONSTANT, borderValue=255)[0]
            occupied = inside & (sampled < threshold)
            transitions = np.diff(np.r_[False, occupied, False].astype(np.int8))
            runs = list(zip(np.where(transitions == 1)[0], np.where(transitions == -1)[0] - 1))
            if row % 2:
                runs.reverse()
            for start, end in runs:
                if end - start >= 4:
                    stroke = points[[start, end]]
                    strokes.append(stroke[::-1] if row % 2 else stroke)
    return strokes


def svg_paths(strokes, layout, title):
    body = "".join('<path d="M ' + ' L '.join(f'{x:.4f},{y:.4f}' for x, y in p) + '"/>' for p in strokes)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{layout["width_mm"]:g}mm" '
            f'height="{layout["height_mm"]:g}mm" viewBox="0 0 {layout["width_mm"]:g} {layout["height_mm"]:g}">'
            f'<title>{escape(title)}</title><g fill="none" stroke="black" '
            f'stroke-width="{layout["pen_width_mm"]}" stroke-linecap="round" stroke-linejoin="round">'
            f'{body}</g></svg>')


def save_variant(folder, name, title, strokes, layout, simulate=True, preserve_coordinates=False, **metadata):
    strokes = strokes if preserve_coordinates else fit_strokes(strokes, layout)
    svg = folder / (name + '.svg')
    svg.write_text(svg_paths(strokes, layout, title), encoding='utf-8')
    # Filled QR cells need supersampling to avoid artificial gaps between hatch rows.
    dpi = 20 if preserve_coordinates else 6
    image = Image.new('RGB', (round(layout['width_mm'] * dpi), round(layout['height_mm'] * dpi)), 'white')
    pen = ImageDraw.Draw(image)
    for p in strokes:
        pen.line([tuple(v * dpi) for v in p], fill='#151515',
                 width=max(1, round(layout['pen_width_mm'] * dpi)), joint='curve')
    image.save(folder / (name + '.png'))
    settings = plot_settings()
    style = metadata.get('style')
    if style:
        settings.update(speed_pendown=80, accel=75,
                        reordering=0 if style in ('continuous', 'tsp', 'spiral') else 2)
    metric = dict(seconds=None, pen_lifts=None, timing_error=None, settings=settings)
    if simulate:
        try:
            metric.update(estimate_svg(svg, settings=settings))
        except (ImportError, OSError, RuntimeError) as error:
            metric['timing_error'] = str(error)
    else:
        metric['timing_error'] = 'NextDraw driver unavailable; no simulated time is reported.'
    if metadata.get('timing_status') == 'deferred':
        metric['timing_error'] = None
    points = np.concatenate(strokes)
    metric.update(name=name, title=title, stroke_count=len(strokes),
                  geometric_ink_m=round(sum(np.linalg.norm(np.diff(p, axis=0), axis=1).sum() for p in strokes)/1000, 5),
                  artwork_width_mm=round(float(np.ptp(points[:, 0])), 3),
                  artwork_height_mm=round(float(np.ptp(points[:, 1])), 3),
                  svg_url=f'/style-test-output/{folder.name}/{name}.svg',
                  preview_url=f'/style-test-output/{folder.name}/{name}.png',
                  layout=layout, **metadata)
    return metric


def offline_dither(bgr):
    luminance = linear_luminance(bgr)
    foreground = luminance[luminance < .995]
    low, high = np.percentile(foreground, [2, 98]) if foreground.size else (0., 1.)
    if high - low > .05:
        luminance = np.clip((luminance - low) / (high - low), 0, 1)
    rows = 96  # Existing starting detail, without silently shrinking to a time budget.
    aspect = bgr.shape[1] / bgr.shape[0]
    columns = max(2, round(rows * aspect))
    samples = cv2.resize(luminance, (columns, rows), interpolation=cv2.INTER_AREA)
    return black_run_strokes(floyd_steinberg(np.clip(samples, 0, 1)), 100 * aspect, 100)


def offline_strokes(style, image, data):
    if style == 'contour':
        return offline_contour(image)
    if style == 'continuous':
        curves = offline_contour(image)
        curves.sort(key=lambda p: np.linalg.norm(np.diff(p, axis=0), axis=1).sum(), reverse=True)
        return [continuous_route(curves[:300])]
    if style == 'hatching':
        return offline_hatch(image)
    if style == 'dithering':
        return offline_dither(image)
    width, height = 110 * image.shape[1] / image.shape[0], 110.
    if style == 'ascii':
        return ascii_paths(darkness_map(image), width, height, 72)[0]
    if style == 'words':
        language, _, tokens = text_options(data)
        return fill_words(darkness_map(image), width, height, tokens, language, 4.)[0]
    raise ValueError('Unknown sketch style.')


def driver_available():
    try:
        from nextdraw import NextDraw
        return True
    except (ImportError, OSError):
        return False


def style_metadata(style, category, data, prompt=None):
    recipe = RECIPES[style]
    metadata = dict(style=style, category=category, category_label=CATEGORY_LABELS[category],
                    subject_mode=data.get('subject_mode', 'single'),
                    sketch_instructions=recipe['instructions'], offline_recipe=recipe['offline_recipe'],
                    limitation=recipe['limitation'], references_checked_on='2026-12-07',
                    references=[REFERENCES[key] for key in recipe['references']])
    if prompt:
        metadata['ai_prompt'] = prompt
        metadata['prompt_revision'] = PROMPT_REVISIONS.get(style, PROMPT_REVISION)
    if category=='ai' and style in LIGHT_AI_PROMPTS:
        metadata['density_profile'] = 'Light' if style=='hatching' else 'Medium-light'
    if category=='hybrid':
        metadata['references'].append(REFERENCES['gemini_editing'])
    if style == 'words':
        language, words, _ = text_options(data)
        metadata.update(language=language, words=words, words_verified=category == 'offline',
                        word_size=data.get('word_size', 'Standard'),
                        subject_mode=data.get('subject_mode', 'single'))
        metadata['word_layout'] = 'Tone fill' if category=='offline' else 'Follow contours'
        if category == 'ai':
            metadata.update(word_layout='Letter outlines', interior_fill=False, render_revision=approved_preset()['revision'])
        if category=='offline':
            metadata['sketch_instructions'] = ('Offline density control: place repetitions of the supplied '
                'words in a tone-fill grid. This local renderer is unchanged; it does not produce the '
                'new AI word-contour layout.')
    if style == 'dithering':
        metadata['algorithm'] = 'Floyd–Steinberg, serpentine' if category == 'offline' else 'AI dither-like interpretation'
    return metadata


def add_offline_group(result, category, image, data, folder, report=lambda message: None):
    if category!='offline':
        raise ValueError('Hybrid results require offline preparation followed by a Gemini request.')
    existing = {v['name'] for v in result['variants']}
    for style in comparison_styles(data):
        if 'offline' not in ADDITIONAL_STYLE_CATEGORIES.get(style, ('offline',)):
            continue
        name = category + '-' + style
        if name in existing:
            continue
        report(f'{CATEGORY_LABELS[category]}: rendering {LABELS[style]}…')
        try:
            if style=='photo_qr':
                result['variants'].append(save_photo_qr_variant(folder,image,data,result['layout'],result['driver_available']))
                continue
            if style == 'spiral':
                result['variants'].append(save_spiral_variant(folder, image, data, result['layout']))
                continue
            if style == 'tsp':
                result['variants'].append(save_tsp_variant(folder, image, data, result['layout']))
                continue
            if style in ('voronoi', 'delaunay'):
                result['variants'].append(save_mesh_variant(folder, style, image, data, result['layout']))
                continue
            if style == 'halftone':
                result['variants'].append(save_halftone_variant(folder, image, data, result['layout']))
                continue
            if style == 'cmyk':
                result['variants'].append(save_cmyk_variant(folder, image, data, result['layout']))
                continue
            strokes = offline_strokes(style, image, data)
            result['variants'].append(save_variant(
                folder, name, LABELS[style], strokes, result['layout'], result['driver_available'],
                pipeline='Original photo → offline rendering',
                **style_metadata(style, category, data)))
        except ValueError as error:
            result['errors'].append(dict(category=category, style=style, error=str(error)))


def save_cmyk_variant(folder, image, data, layout, category='offline'):
    from cmyk_portrait import cmyk_hatches, layer_svg, render_layers

    name = category + '-cmyk'
    output = f'/style-test-output/{folder.name}/'
    layers = cmyk_hatches(image, layout)
    combined, previews = render_layers(layers, layout)
    combined.save(folder / (name + '.png'))
    (folder / (name + '.svg')).write_text(layer_svg(layers, layout), encoding='utf-8')
    exports = []
    for layer, preview in zip(layers, previews):
        base = name + '-' + layer['key']
        preview.save(folder / (base + '.png'))
        (folder / (base + '.svg')).write_text(layer_svg([layer], layout), encoding='utf-8')
        exports.append(dict(
            key=layer['key'], label=layer['label'], color=layer['color'], angle=layer['angle'],
            stroke_count=len(layer['paths']), preview_url=output + base + '.png',
            svg_url=output + base + '.svg',
        ))
    paths = [path for layer in layers for path in layer['paths']]
    points = np.concatenate(paths)
    return dict(
        name=name, title=LABELS['cmyk'], layout=layout, api_cost_usd=0,
        seconds=None, pen_lifts=None, timing_error=None, timing_status='deferred',
        pipeline='Colour photo → four ink separations → registered hatch layers',
        stroke_count=len(paths), geometric_ink_m=round(sum(np.linalg.norm(b-a) for a,b in paths)/1000, 5),
        artwork_width_mm=round(float(np.ptp(points[:, 0])), 3),
        artwork_height_mm=round(float(np.ptp(points[:, 1])), 3),
        preview_url=output + name + '.png', svg_url=output + name + '.svg', layers=exports,
        **style_metadata('cmyk', category, data),
    )


def save_halftone_variant(folder, image, data, layout, category='offline'):
    from halftone_portrait import circle_halftone

    paths, geometry = circle_halftone(image, layout)
    return save_variant(
        folder, category + '-halftone', LABELS['halftone'], paths, layout, False,
        preserve_coordinates=True, timing_status='deferred', api_cost_usd=0,
        pipeline='Photo tone → variable-area circular dots → pen fill paths',
        **style_metadata('halftone', category, data), **geometry,
    )


def save_mesh_variant(folder, style, image, data, layout, category='offline'):
    from mesh_portrait import portrait_mesh

    edges, points = portrait_mesh(image, style)
    return save_variant(
        folder, category + '-' + style, LABELS[style], fit_strokes(edges, layout), layout, False,
        preserve_coordinates=True, timing_status='deferred', api_cost_usd=0,
        pipeline='Photo tone → weighted stippling → ' + LABELS[style] + ' → SVG',
        mesh_points=points, **style_metadata(style, category, data),
    )


def save_tsp_variant(folder, image, data, layout, category='offline'):
    from tsp_portrait import tsp_portrait

    route = tsp_portrait(image)
    return save_variant(
        folder, category + '-tsp', LABELS['tsp'], fit_strokes([route], layout), layout, False,
        preserve_coordinates=True, timing_status='deferred', api_cost_usd=0,
        pipeline='Photo tone → weighted stippling → one closed TSP tour → SVG',
        tsp_points=len(route) - 1, **style_metadata('tsp', category, data),
    )


def save_spiral_variant(folder, image, data, layout, category='offline'):
    from spiral_portrait import wave_spiral
    path, geometry = wave_spiral(image, layout)
    return save_variant(
        folder, category + '-spiral', LABELS['spiral'], [path], layout, False,
        preserve_coordinates=True, timing_status='deferred', api_cost_usd=0,
        pipeline='Photo brightness → offline wave modulation → one SVG path',
        **style_metadata('spiral', category, data), **geometry,
    )


def save_ai_photo_qr_variant(folder, image, layout, metadata):
    from photo_qr import filled_cell_strokes
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    y, x = np.nonzero(gray < 150)
    if len(x) == 0:
        raise ValueError('Gemini returned no dark QR art cells.')
    crop = gray[y.min():y.max()+1, x.min():x.max()+1]
    span = (min(layout['width_mm'], layout['height_mm']) - 2 * layout['margin_mm']) * layout['coverage']
    grid = min(128, int(span / (layout['pen_width_mm'] * 1.25)))
    if grid < 21:
        raise ValueError('Increase paper coverage to leave room for the QR artwork.')
    side = max(crop.shape)
    top = (side - crop.shape[0]) // 2
    left = (side - crop.shape[1]) // 2
    square = np.full((side, side), 255, dtype=np.uint8)
    square[top:top+crop.shape[0], left:left+crop.shape[1]] = crop
    border = max(2, round(grid * .07))
    cells = cv2.resize(square, (grid - 2 * border,) * 2, interpolation=cv2.INTER_AREA) < 150
    paths, _ = filled_cell_strokes(np.pad(cells, border), layout)
    return save_variant(
        folder, 'ai-photo_qr', LABELS['photo_qr'], paths, layout, False,
        preserve_coordinates=True, timing_status='deferred',
        pipeline='Gemini QR portrait art → binary grid → pen fill strokes',
        **metadata,
    )


def save_photo_qr_variant(folder,image,data,layout,simulate):
    from photo_qr import DEMO_TEXT,photo_qr_bitmap,filled_cell_strokes,decode_art
    payload=data.get('qr_text',DEMO_TEXT)
    black,qr=photo_qr_bitmap(image,payload)
    strokes,physical=filled_cell_strokes(black,layout)
    qr['qr_raster_scan_verified']=decode_art(black,payload)
    bitmap=folder/'offline-photo_qr.bitmap.png'
    cv2.imwrite(str(bitmap),np.uint8(~black)*255)
    variant=save_variant(folder,'offline-photo_qr',LABELS['photo_qr'],strokes,layout,simulate,
                         preserve_coordinates=True,pipeline='Original photo → offline QR-constrained dithering → pen fill strokes',
                         **style_metadata('photo_qr','offline',data),**qr,**physical)
    pen_preview=cv2.imread(str(folder/'offline-photo_qr.png'))
    variant.update(qr_pen_preview_scan_verified=decode_art(pen_preview,payload),
                   qr_physical_scan_tested=False,qr_bitmap_url=f'/style-test-output/{folder.name}/{bitmap.name}')
    return variant


def save_comparison(result, path):
    result['api_estimate_usd'] = round(sum(r['cost_estimate'].get('estimated_usd', 0) for r in result['requests']), 6)
    result['billing_note'] = 'Existing app cost estimator, rates dated 2026-11-30; not a billing receipt.'
    result['total_api_estimate_usd'] = round(result.get('prior_api_estimate_usd',0)+result['api_estimate_usd'],6)
    result['pending'] = {c:[s for s in (*STYLE_ORDER,*ADDITIONAL_STYLE_CATEGORIES) if
                           c in ADDITIONAL_STYLE_CATEGORIES.get(s, CATEGORY_LABELS)
                           and not any(v['name']==c+'-'+s for v in result['variants'])]
                         for c in result.get('categories',CATEGORY_LABELS)}
    # Atomic replacement keeps the restore endpoint from reading a half-written result.
    temp = path.with_suffix('.json.part')
    temp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    temp.replace(path)


def prepare_ai_guide(image):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    visible = np.uint8(gray < 238)
    count, _, stats, _ = cv2.connectedComponentsWithStats(visible)
    if count < 2:
        raise ValueError('Gemini returned no visible portrait to render.')
    left, top, width, height, area = stats[1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])]
    if area < gray.size * .02:
        raise ValueError('The Gemini portrait is too small to render.')
    margin = max(3, round(max(width, height) * .015))
    return image[max(0, top-margin):top+height+margin, max(0, left-margin):left+width+margin]


def save_guided_variant(style, folder, image, data, layout, guide):
    if style in ('voronoi', 'delaunay'):
        variant = save_mesh_variant(folder, style, image, data, layout, 'ai')
    else:
        renderer = {
            'spiral': save_spiral_variant, 'tsp': save_tsp_variant,
            'halftone': save_halftone_variant, 'cmyk': save_cmyk_variant,
        }[style]
        variant = renderer(folder, image, data, layout, 'ai')
    variant.pop('api_cost_usd', None)
    variant.update(
        ai_prompt=AI_TONE_GUIDE_PROMPT, ai_workflow='portrait_guide',
        ai_guide_url=guide['preview_url'], pipeline='Gemini portrait → local pattern renderer → SVG',
    )
    return variant


def normalize_saved_comparison(saved):
    result=copy.deepcopy(saved)
    variants=result.get('variants',[])
    legacy=[v for v in variants if v['name'].startswith('hybrid-') and v.get('hybrid_direction')!='offline_then_ai_v1']
    result['variants']=[v for v in variants if v not in legacy]
    result['archived_ai_first_hybrid_count']=result.get('archived_ai_first_hybrid_count',0)+len(legacy)
    result['schema_version']=3
    return result


def load_saved_comparison(folder):
    saved=folder/'comparison.json'
    expanded=folder/'comparison-expanded.json'
    selected=expanded if expanded.exists() and expanded.stat().st_mtime>=saved.stat().st_mtime else saved
    result=normalize_saved_comparison(json.loads(selected.read_text(encoding='utf-8')))
    result['batch_id']=folder.name
    return result


def run_comparison(photo, data, folder, report=lambda message: None, resume_folder=None):
    """Same input for every direct request. Pure offline makes zero API requests."""
    categories = comparison_categories(data)
    styles=comparison_styles(data)
    for style in styles:
        supported = ADDITIONAL_STYLE_CATEGORIES.get(style, CATEGORY_LABELS)
        if not any(category in supported for category in categories):
            raise ValueError(f'{LABELS[style]} is available in: {", ".join(CATEGORY_LABELS[c] for c in supported)}.')
    key = str(data.pop('api_key', '')).strip() or configured_key('Gemini')
    layout = layout_options(data)
    prompts = comparison_prompts(data)
    language, words, _ = text_options(data)
    folder.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(folder / 'source.png'), photo)
    result = dict(schema_version=3, batch_id=folder.name, variants=[], requests=[], errors=[], layout=layout,
                  source_sha256=hashlib.sha256(photo.tobytes()).hexdigest(),
                  source_url=f'/style-test-output/{folder.name}/source.png', settings=plot_settings(),
                  driver_available=driver_available(), physical_drawing_started=False,
                  categories=list(categories), text_options=dict(language=language, words=words,
                                                                 word_size=data.get('word_size', 'Standard')))
    guide_image = None
    if resume_folder is not None:
        saved=load_saved_comparison(resume_folder)
        if saved.get('source_sha256')==result['source_sha256'] and saved.get('layout')==layout:
            for variant in saved.get('variants',[]):
                if variant['name'].endswith('-words') and (variant.get('language')!=language or variant.get('words')!=words):
                    continue
                if variant.get('name')=='offline-photo_qr':
                    from photo_qr import DEMO_TEXT
                    if variant.get('qr_payload')!=data.get('qr_text',DEMO_TEXT):
                        continue
                if variant.get('category') in ('ai','hybrid'):
                    style=variant['style']
                    if variant['category'] not in ADDITIONAL_STYLE_CATEGORIES.get(style, CATEGORY_LABELS):
                        continue
                    expected=prompts[style] if variant['category']=='ai' else enhancement_prompt(style,data)
                    if variant.get('ai_prompt')!=expected:
                        continue
                result['variants'].append(variant)
            result['categories']=[c for c in CATEGORY_LABELS if c in categories or c in saved.get('categories',[])]
            result['reused_ai_images']=sum(v['name'].startswith(('ai-','hybrid-')) for v in result['variants'])
            result['prior_api_estimate_usd']=saved.get('total_api_estimate_usd',saved.get('api_estimate_usd',0))
            result['archived_ai_first_hybrid_count']=saved.get('archived_ai_first_hybrid_count',0)
            old_guide = saved.get('portrait_guide', {})
            guide_batch = old_guide.get('batch_id', '')
            if (old_guide.get('prompt') == AI_TONE_GUIDE_PROMPT and len(guide_batch) == 20
                    and all(char in '0123456789abcdef' for char in guide_batch)):
                guide_path = resume_folder.parent / guide_batch / 'ai-portrait-guide.png'
                if guide_path.is_file():
                    guide_image = cv2.imread(str(guide_path))
                    if guide_image is not None:
                        result['portrait_guide'] = old_guide
    destination = folder / 'comparison.json'
    # Offline controls survive even if a later provider request fails.
    if 'offline' in categories:
        add_offline_group(result, 'offline', photo, data, folder, report)
    save_comparison(result, destination)
    ready={v['name'] for v in result['variants']}
    tasks=[(category,style) for category in ('ai','hybrid') if category in categories
           for style in styles if category in ADDITIONAL_STYLE_CATEGORIES.get(style, CATEGORY_LABELS)
           and category+'-'+style not in ready]
    if not key and any(s not in AI_GUIDED_STYLES or guide_image is None for _,s in tasks):
        raise ValueError('Enter the Gemini API key in the private test field. It is used only for this run.')
    for category,style in tasks:
        if style in AI_GUIDED_STYLES:
            report(f'Rendering {LABELS[style]} from the shared Gemini portrait…' if guide_image is not None
                   else 'Gemini: preparing a shared colour portrait for the plotter patterns…')
            try:
                if guide_image is None:
                    usage = {}
                    image, elapsed = request_line_art(photo, key, lambda text: None, provider='Gemini',
                                                      usage=usage, prompt_override=AI_TONE_GUIDE_PROMPT)
                    result['requests'].append(dict(
                        category='ai', style='portrait_guide', model=GEMINI_IMAGE_MODEL, seconds=elapsed,
                        input_kind='original_photo', input_sha256=result['source_sha256'],
                        cost_estimate=usage, prompt=AI_TONE_GUIDE_PROMPT,
                    ))
                    guide_image = prepare_ai_guide(image)
                    if not cv2.imwrite(str(folder / 'ai-portrait-guide.png'), guide_image):
                        raise ValueError('Could not save the Gemini portrait guide.')
                    result['portrait_guide'] = dict(
                        batch_id=folder.name, prompt=AI_TONE_GUIDE_PROMPT,
                        preview_url=f'/style-test-output/{folder.name}/ai-portrait-guide.png',
                    )
                result['variants'].append(save_guided_variant(
                    style, folder, guide_image, data, layout, result['portrait_guide'],
                ))
            except ValueError as error:
                result['errors'].append(dict(category='ai', style=style, error=str(error)))
                # A failed shared guide would affect every remaining guided style.
                if 'portrait_guide' not in result:
                    save_comparison(result, destination)
                    raise
            save_comparison(result, destination)
            continue
        report(f'Gemini: {CATEGORY_LABELS[category]} — {LABELS[style]} ({len(result["requests"])+1}/{len(tasks)})…')
        prompt=prompts[style] if category=='ai' else enhancement_prompt(style,data)
        input_image=photo
        extra={}
        draft=None
        if category=='hybrid':
            try:
                draft=save_variant(folder,'draft-'+style,LABELS[style]+' offline draft',
                                   offline_strokes(style,photo,data),layout,False)
                input_image=cv2.imread(str(folder/('draft-'+style+'.png')))
                extra['reference_bgr']=photo
            except ValueError as error:
                result['errors'].append(dict(category=category,style=style,error=str(error)))
                save_comparison(result,destination)
                continue
        usage = {}
        seed = GEMINI_SEEDS.get(style)
        try:
            image, elapsed = request_line_art(input_image, key, lambda text: None, provider='Gemini',
                                             usage=usage, prompt_override=prompt, seed=seed, **extra)
            # Save the unaltered provider image; only the separate SVG conversion follows.
            cv2.imwrite(str(folder / (category+'-'+style+'.ai.png')), image)
            result['requests'].append(dict(category=category,style=style, model=GEMINI_IMAGE_MODEL, seconds=elapsed,
                                           input_kind='offline_sketch' if category=='hybrid' else 'original_photo',
                                           input_sha256=hashlib.sha256(input_image.tobytes()).hexdigest(),
                                           cost_estimate=usage, prompt=prompt, seed=seed))
            if style == 'photo_qr':
                metadata = style_metadata(style, category, data, prompt)
                metadata['sketch_instructions'] = 'Gemini renders the portrait as QR-inspired black and white artwork.'
                metadata['limitation'] = 'This artwork has no configured scan destination.'
                result['variants'].append(save_ai_photo_qr_variant(folder, image, layout, metadata))
                save_comparison(result, destination)
                continue
            # Punctuation and isolated dither marks must survive vectorisation.
            if style == 'words' and category == 'ai':
                strokes = outline_paths(image, layout)
            else:
                strokes = trace_art(image, min_length=0., maximum_curves=100000) if style in ('dithering','ascii','words') else trace_art(image)
            if style == 'continuous':
                if len(strokes) > 600:
                    raise ValueError('The continuous drawing is too detailed. Try a sparser generation.')
                strokes = [continuous_route(strokes)]
            metadata=style_metadata(style,category,data,prompt)
            if category=='hybrid':
                metadata.update(hybrid_direction='offline_then_ai_v1',offline_draft_url=draft['preview_url'])
            result['variants'].append(save_variant(
                folder, category+'-'+style, LABELS[style], strokes, layout, result['driver_available'],
                preserve_coordinates=style == 'words' and category == 'ai',
                pipeline='Offline sketch → Gemini enhancement → SVG' if category=='hybrid' else 'Gemini finished artwork → offline vectorization',
                **metadata))
        except ValueError as error:
            result['errors'].append(dict(category=category, style=style, error=str(error)))
            save_comparison(result,destination)
            # Do not spend further requests after authentication, quota or transport failures.
            if 'HTTP ' in str(error) or 'Could not reach Gemini' in str(error) or 'too long to respond' in str(error):
                raise
        save_comparison(result, destination)
    return result


def extend_saved_comparison(folder):
    """Add local previews to a saved experiment without a new API call or overwriting it."""
    result = normalize_saved_comparison(json.loads((folder / 'comparison.json').read_text(encoding='utf-8')))
    data = result.get('text_options', {})
    result.setdefault('errors', [])
    saved_prompts = {request['style']:request.get('prompt') for request in result['requests']}
    for variant in result['variants']:
        category, style = variant['name'].split('-', 1)
        variant.update(style_metadata(style, category, data, saved_prompts.get(style) if category=='ai' else None))
        variant['title'] = LABELS[style]
    result.update(schema_version=3, batch_id=folder.name, categories=list(CATEGORY_LABELS))
    photo = cv2.imread(str(folder / 'source.png'))
    if photo is not None:
        add_offline_group(result, 'offline', photo, data, folder)
    result['expanded_without_api_calls'] = True
    result['pending_ai_styles'] = [s for s in STYLE_ORDER if not any(v['name']=='ai-'+s for v in result['variants'])]
    result.setdefault('text_options', dict(language='English', words=DEFAULT_WORDS['English']))
    save_comparison(result, folder / 'comparison-expanded.json')
    return result
