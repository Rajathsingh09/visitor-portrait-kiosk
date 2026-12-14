"""Reviewed references and our pen-plotter adaptations, not copied lesson text."""
import hashlib
import json
from pathlib import Path
from backend.config.paths import resource

STYLE_ORDER = ('continuous', 'contour', 'hatching', 'dithering', 'ascii', 'words')
AI_GUIDED_STYLES = ('spiral', 'tsp', 'voronoi', 'delaunay', 'halftone', 'cmyk')
ADDITIONAL_STYLE_CATEGORIES = {
    style: ('ai', 'offline') for style in ('photo_qr', *AI_GUIDED_STYLES)
}
CATEGORY_LABELS = {'ai': 'AI', 'hybrid': 'Offline + AI enhancement', 'offline': 'Pure offline'}
LABELS = {'continuous': 'Continuous line', 'contour': 'Clean contour', 'hatching': 'Crosshatching',
          'dithering': 'Dithering', 'ascii': 'ASCII', 'words': 'Word sketching',
          'photo_qr': 'Photo QR art', 'spiral': 'Continuous wave spiral', 'tsp': 'TSP portrait',
          'voronoi': 'Voronoi mesh', 'delaunay': 'Delaunay mesh',
          'halftone': 'Circle halftone', 'cmyk': 'CMYK crosshatching'}

REFERENCES = {
    'gemini_editing': {'title':'Gemini — Image editing with reference images',
                       'url':'https://ai.google.dev/gemini-api/docs/image-generation#gemini-image-editing'},
    'contour': {'title': 'Study.com — Contour Line in Art (including transcript)',
                'url': 'https://study.com/academy/lesson/contour-line-in-art-definition-drawing-examples.html'},
    'drawing': {'title': 'National Gallery of Art — Explore the Basics of Drawing',
                'url': 'https://www.nga.gov/educational-resources/explore-basics-drawing'},
    'hatching': {'title': 'National Portrait Gallery — Hatching',
                 'url': 'https://www.npg.org.uk/collections/explore/glossary-of-art-terms/hatching1'},
    'floyd': {'title': 'Floyd–Steinberg dithering — error diffusion and serpentine scanning',
              'url': 'https://en.wikipedia.org/wiki/Floyd%E2%80%93Steinberg_dithering'},
    'floyd_lecture': {'title':'University of Wisconsin CS 559 — Floyd–Steinberg algorithm and equations',
                      'url':'https://research.cs.wisc.edu/graphics/Courses/559-f2004/docs/floyd-steinberg.pdf'},
    'ascii': {'title': 'ArtASCII — Character density, palette and image settings',
              'url': 'https://www.artascii.com/en/guides/image-ascii-settings.html'},
    'ascii_codes': {'title': 'RFC 20 — ASCII character set',
                    'url': 'https://www.rfc-editor.org/rfc/rfc20.html'},
    'shaping': {'title': 'HarfBuzz — Text shaping and writing systems',
                'url': 'https://harfbuzz.github.io/what-is-harfbuzz.html'},
    'glyphs': {'title': 'fontTools — Glyph outlines and pen paths',
               'url': 'https://fonttools.readthedocs.io/en/latest/pens/basePen.html'},
    'type_path': {'title': 'Adobe — Create type on a path',
                  'url': 'https://helpx.adobe.com/illustrator/desktop/design-with-text/edit-format-text/create-type-on-a-path.html'},
    'word_outline_example': {'title': 'Gandhi word-outline portrait — visual reference, artist unverified',
                             'url': 'https://getdrawings.com/images/mahatma-gandhi-drawing-3.jpg'},
    'photo_qr': {'title': 'Andrew T — Making your own dithered QR codes',
                 'url': 'https://www.andrewt.net/dithered-qr-codes/wtf/'},
    'qr_quiet': {'title': 'DENSO WAVE — Four-module QR quiet zone',
                 'url': 'https://www.qrcode.com/en/howto/code.html'},
    'qr_encoder': {'title': 'OpenCV — QRCodeEncoder',
                   'url': 'https://docs.opencv.org/4.x/d2/dbb/classcv_1_1QRCodeEncoder.html'},
    'spiral': {'title': 'DrawingBotV3 — Path finding modules',
               'url': 'https://docs.drawingbotv3.com/en/latest/pfms.html'},
    'tsp': {'title': 'Craig S. Kaplan and Robert Bosch — TSP Art',
            'url': 'https://archive.bridgesmathart.org/2005/bridges2005-301.html'},
    'mesh': {'title': 'OpenCV — Voronoi facets and Delaunay edges',
             'url': 'https://docs.opencv.org/4.13.0/df/dbf/classcv_1_1Subdiv2D.html'},
    'halftone': {'title': 'Modern Digital Halftoning — amplitude modulation',
                 'url': 'https://api.pageplace.de/preview/DT0400.9781420047547_A23978368/preview-9781420047547_A23978368.pdf#page=38'},
    'cmyk': {'title': 'DrawingBotV3 — CMYK Separation',
             'url': 'https://docs.drawingbotv3.com/en/latest/cmyk.html'},
}

RECIPES = {
    'cmyk': {
        'references': ['cmyk', 'hatching'],
        'instructions': 'Render the colour portrait in four registered layers of angled hatching.',
        'offline_recipe': 'Separate the photo into cyan, magenta, yellow and black. Control the '
        'number of hatch segments by tone and export each pen separately on the same page.',
        'limitation': 'The combined preview approximates overlapping inks. Pen colours and paper '
        'affect the printed result.',
    },
    'halftone': {
        'references': ['halftone'],
        'instructions': 'Place circular dots on an evenly spaced grid. Use larger dots for shadows '
        'and smaller dots or white paper for highlights.',
        'offline_recipe': 'Sample the brightness of each grid cell. Map its darkness to dot area '
        'and fill each dot with a tight spiral and a circular rim.',
        'limitation': 'The fixed pen width sets the smallest visible mark.',
    },
    'voronoi': {
        'references': ['mesh', 'tsp'],
        'instructions': 'Use smaller polygonal cells in dark regions and larger cells in highlights.',
        'offline_recipe': 'Place points by photo tone and local contrast. Draw each shared Voronoi '
        'cell boundary once and clip it to the portrait silhouette.',
        'limitation': 'Fine facial detail is represented by changes in cell size.',
    },
    'delaunay': {
        'references': ['mesh', 'tsp'],
        'instructions': 'Draw a triangular mesh with smaller triangles in dark regions.',
        'offline_recipe': 'Triangulate the same tone-weighted point field as Voronoi. Draw the '
        'shared triangle edges once and clip them to the portrait silhouette.',
        'limitation': 'The straight triangle edges give fine facial details a geometric appearance.',
    },
    'tsp': {
        'references': ['tsp'],
        'instructions': 'Render the portrait as one closed tour through points placed by photo darkness and local contrast.',
        'offline_recipe': 'Relax weighted stipples into their Voronoi regions. Visit the points with a nearest-neighbour '
        'tour, then shorten it by replacing pairs of edges using 2-opt.',
        'limitation': 'Fine facial details appear through the density and direction of the route.',
    },
    'spiral': {
        'references': ['spiral'],
        'instructions': 'Trace one outward spiral from the centre of the sheet. Add larger waves where the photograph is darker.',
        'offline_recipe': 'Sample photo brightness at each point of an Archimedean spiral and use it to set radial wave amplitude.',
        'limitation': 'Fine details are represented by variations in line texture.',
    },
    'photo_qr': {
        'references': ['photo_qr', 'qr_quiet', 'qr_encoder'],
        'instructions': 'Represent the photo with a binary QR-like pixel pattern. Keep the QR function '
        'patterns and data-module centres intact. The first pass diffuses forced QR-bit error; '
        'the second dithers the remaining photo pixels. No AI is used.',
        'offline_recipe': 'Use the installed OpenCV encoder, version 6 / H, with three photo subpixels '
        'per module and four clear modules on every side. Fill black cells with close parallel '
        'strokes from the same fixed-width pen; retain the quiet zone when fitting the page.',
        'limitation': 'This is a visual photo-art prototype with demo text, not the original image '
        'stored in a QR payload. Artistic QR images may fail scanning. Digital raster and pen-preview '
        'checks are reported separately; physical phone scanning is untested.'},
    'continuous': {
        'references': ['contour'],
        'instructions': 'Follow the visible silhouette and important interior edges in one connected stroke. '
        'Keep recognisable eyes, nose, lips, hair and beard. Leave surfaces unshaded. '
        'Use the established economical contour prompt for Gemini.',
        'offline_recipe': 'Detect contours locally, retain up to 300 strongest curves, then connect them into '
        'one pen-down route. Short bridges and retracing are necessary and may affect likeness.',
        'limitation': 'A prompt alone does not guarantee continuity; the exported SVG is joined into one path.'},
    'contour': {
        'references': ['contour', 'drawing'],
        'instructions': 'Describe the silhouette and essential interior edges with separate clean lines. '
        'Keep eyes, nose, mouth, hair and beard distinct. Pen lifts are allowed. Do not shade the surfaces.',
        'offline_recipe': 'Use the existing bilateral smoothing, Canny edges and skeleton tracing. '
        'Keep separate paths rather than connecting unrelated features.',
        'limitation': 'Offline contours detect image edges; they do not understand facial anatomy.'},
    'hatching': {
        'references': ['hatching', 'drawing'],
        'instructions': 'Build tone from separated parallel strokes; cross a second set over darker areas. '
        'Describe facial volume and hair while retaining white gaps. Use one fixed pen width and no grey wash.',
        'offline_recipe': 'Keep the existing 45, 135 and 0 degree hatch layers and tone thresholds. '
        'Dark regions receive more hatch layers; white areas receive no marks.',
        'limitation': 'Our offline angle and threshold choices are a project recipe, not a museum-defined algorithm.'},
    'dithering': {
        'references': ['floyd_lecture','floyd'],
        'instructions': 'Represent the portrait in binary black marks and white paper. Local mark density '
        'carries tone. Preserve highlights and the hair/beard boundary. No grey paint, broad outlines or variable pen width.',
        'offline_recipe': 'Linearise sRGB luminance; diffuse quantisation error with weights 7/16, 3/16, '
        '5/16 and 1/16, mirrored on alternate rows. Use the existing 96-row starting grid. '
        'Merge adjacent black cells into runs and lift the pen across white gaps. Keep the selected paper scale.',
        'limitation': 'AI produces a dither-like interpretation. Only the offline renderer executes '
        'the specified Floyd–Steinberg algorithm.'},
    'ascii': {
        'references': ['ascii', 'ascii_codes', 'glyphs'],
        'instructions': 'Construct the image from a regular grid of real printable ASCII symbols. '
        'Use heavier glyphs for dark samples, lighter glyphs or spaces for highlights. '
        'The symbol palette is space, dot, colon, hyphen, equals, plus, asterisk, hash, percent and at-sign. '
        'No separate face outlines or pseudo-letters.',
        'offline_recipe': 'Use the existing 72-column Standard renderer, calibrated glyph ink density and '
        'character aspect ratio. Convert the actual glyphs to fixed-width pen paths.',
        'limitation': 'ASCII is a restricted character palette; Hindi and Kannada belong in Word sketching. '
        'AI character accuracy requires visual review.'},
    'words': {
        'references': ['type_path', 'word_outline_example', 'shaping', 'glyphs'],
        'instructions': 'For AI, use the approved bold typographic composition with shaped words '
        'defining the hair, beard and facial features. Preserve the supplied spelling and script. '
        'The pen conversion follows the letters’ outer boundaries and counters and retains narrow '
        'details as single strokes. Letter interiors stay white on the plotted version.',
        'offline_recipe': 'Use the existing Standard tone-fill renderer. Shape complete English, Hindi '
        'or Kannada words with HarfBuzz and Noto fonts before extracting pen paths. Density placement is '
        'our project algorithm; HarfBuzz supplies correct glyph selection and placement.',
        'limitation': 'AI lettering is not automatically verified. Local shaping preserves the supplied '
        'words, but small text and dense pen marks still require visual review.'},
}


def style_catalog(prompts):
    def entry(style):
        return dict(id=style,label=LABELS[style],
                    **{k:v for k,v in RECIPES[style].items() if k!='references'},
                    references=[REFERENCES[key] for key in RECIPES[style]['references']],
                    ai_prompt=prompts.get(style))
    styles=[entry(style) for style in STYLE_ORDER]
    approval=resource('approved-crosshatching.json')
    if approval.exists():
        locked=json.loads(approval.read_text(encoding='utf-8'))
        next(s for s in styles if s['id']=='hatching')['approved']=(
            hashlib.sha256(prompts['hatching'].encode()).hexdigest()==locked['prompt_sha256'])
    approval = resource('approved-word-portrait.json')
    if approval.exists():
        locked = json.loads(approval.read_text(encoding='utf-8'))
        next(s for s in styles if s['id'] == 'words')['approved'] = (
            hashlib.sha256(prompts['words'].encode()).hexdigest() == locked['default_prompt_sha256'])
    return {'checked_on':'2026-12-08','categories':CATEGORY_LABELS,'styles':styles,
            'additional_styles':[dict(entry(style),categories=list(categories),ai_guided=style in AI_GUIDED_STYLES)
                                 for style,categories in ADDITIONAL_STYLE_CATEGORIES.items()]}
