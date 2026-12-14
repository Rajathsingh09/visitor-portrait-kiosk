"""Local, shaped text -> real pen paths. No AI request or SVG text dependency."""
from functools import lru_cache
import json
import math
from pathlib import Path
import time
import unicodedata
from xml.sax.saxutils import escape

import cv2
import numpy as np
from PIL import Image, ImageDraw
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.pens.basePen import BasePen

from backend.config.paths import resource

LANGUAGES = {'English': ('notosans', 'en'), 'Hindi': ('notosansdevanagari', 'hi'),
             'Kannada': ('notosanskannada', 'kn')}
DEFAULT_WORDS = {'English': 'Jai Shri Ram', 'Hindi': 'जय श्री राम', 'Kannada': 'ಜೈ ಶ್ರೀ ರಾಮ'}
ASCII_RAMP = ' .:-=+*#%@'
TEXT_STYLES = ('ascii', 'word_portrait')
DETAILS = {'Coarse': (48, 5.2), 'Standard': (72, 4.0), 'Fine': (96, 3.1)}


class OutlinePen(BasePen):
    def __init__(self, glyphs):
        super().__init__(glyphs)
        self.paths, self.current = [], []

    def _moveTo(self, point):
        self._endPath()
        self.current = [point]

    def _lineTo(self, point):
        self.current.append(point)

    def _curveToOne(self, a, b, end):
        start = np.array(self.current[-1]); a, b, end = map(np.array, (a, b, end))
        for t in np.linspace(0, 1, 13)[1:]:
            self.current.append(tuple((1-t)**3*start+3*(1-t)**2*t*a+3*(1-t)*t*t*b+t**3*end))

    def _qCurveToOne(self, control, end):
        start = np.array(self.current[-1]); control, end = map(np.array, (control, end))
        for t in np.linspace(0, 1, 11)[1:]:
            self.current.append(tuple((1-t)**2*start+2*(1-t)*t*control+t*t*end))

    def _closePath(self):
        if self.current:
            self.current.append(self.current[0])
        self._endPath()

    def _endPath(self):
        if len(self.current) > 2:
            self.paths.append(np.array(self.current, dtype=float))
        self.current = []


@lru_cache(maxsize=3)
def font_for(language):
    if language not in LANGUAGES:
        raise ValueError('Choose English, Hindi, or Kannada.')
    name, code = LANGUAGES[language]
    path = resource('fonts') / (name+'.ttf')
    data = path.read_bytes()
    face = hb.Face(data)
    font = hb.Font(face); font.scale = (face.upem, face.upem)
    hb.ot_font_set_funcs(font)
    tt = TTFont(path)
    return font, tt, code


def centerlines(ink):
    """Walk every skeleton edge, including loops and punctuation dots."""
    skeleton = cv2.ximgproc.thinning(np.uint8(ink > 0)*255)
    yy, xx = np.where(skeleton)
    pixels = set(zip(xx.tolist(), yy.tolist()))
    graph = {}
    for x, y in pixels:
        graph[(x,y)] = [(x+dx,y+dy) for dx,dy in
            ((-1,-1),(0,-1),(1,-1),(-1,0),(1,0),(-1,1),(0,1),(1,1))
            if (x+dx,y+dy) in pixels and not
            (dx and dy and ((x+dx,y) in pixels or (x,y+dy) in pixels))]
    used, curves = set(), []
    def edge(a,b):
        return tuple(sorted((a,b)))
    def walk(start,next_node):
        path, previous, node = [start], start, next_node
        used.add(edge(previous,node))
        while True:
            path.append(node)
            if len(graph[node]) != 2:
                break
            candidates = [n for n in graph[node] if edge(node,n) not in used]
            if not candidates:
                break
            previous,node = node,candidates[0]
            used.add(edge(previous,node))
        return np.array(path,dtype=float)
    for node in sorted(graph):
        if not graph[node]:
            x,y = node
            curves.append(np.array([[x-.4,y],[x+.4,y]]))
        if len(graph[node]) == 2:
            continue
        for neighbor in graph[node]:
            if edge(node,neighbor) not in used:
                curves.append(walk(node,neighbor))
    for node in sorted(graph):
        for neighbor in graph[node]:
            if edge(node,neighbor) not in used:
                curves.append(walk(node,neighbor))
    return [cv2.approxPolyDP(c.astype(np.float32).reshape(-1,1,2),.65,False).reshape(-1,2).astype(float)
            if len(c)>2 else c for c in curves]


@lru_cache(maxsize=384)
def word_paths(text, language='English'):
    """HarfBuzz shapes whole words before outlines become stroke centre lines."""
    font, tt, code = font_for(language)
    buffer = hb.Buffer(); buffer.add_str(text); buffer.guess_segment_properties(); buffer.language = code
    hb.shape(font,buffer)
    glyphs, order = tt.getGlyphSet(), tt.getGlyphOrder()
    paths, x, y = [], 0, 0
    for info, pos in zip(buffer.glyph_infos, buffer.glyph_positions):
        if info.codepoint == 0:
            raise ValueError(f'The {language} font cannot draw part of “{text}”. Choose the matching language or remove unsupported characters such as emoji.')
        pen = OutlinePen(glyphs); glyphs[order[info.codepoint]].draw(pen)
        for path in pen.paths:
            paths.append(path+[x+pos.x_offset,y+pos.y_offset])
        x += pos.x_advance; y += pos.y_advance
    ascent, descent = tt['hhea'].ascent, tt['hhea'].descent
    if not paths:
        return (), max(x/(ascent-descent),.25), 0.0
    cloud = np.vstack(paths)
    ascent = max(ascent,float(cloud[:,1].max())); descent = min(descent,float(cloud[:,1].min()))
    height = ascent-descent; scale = 112/height; pad = 5
    left = min(0,float(cloud[:,0].min()))
    width = max(x,float(cloud[:,0].max()))-left
    ink = np.zeros((123,math.ceil(width*scale)+pad*2+1),np.uint8)
    polygons = [np.rint(np.column_stack(((p[:,0]-left)*scale+pad,(ascent-p[:,1])*scale+pad))).astype(np.int32) for p in paths]
    cv2.fillPoly(ink,polygons,255)
    curves = tuple((c-[pad,pad])/112 for c in centerlines(ink))
    return curves, width/height, float(np.count_nonzero(ink))/max(1,width*scale*112)


def clean_words(words, language):
    words = unicodedata.normalize('NFC', ' '.join(str(words).split()))
    if not words or len(words)>160:
        raise ValueError('Enter 1 to 160 characters for the word portrait.')
    if any(unicodedata.category(c).startswith('C') and c not in '\u200c\u200d' for c in words):
        raise ValueError('Use readable words without control characters.')
    tokens = words.split()
    for token in tokens:
        curves, width, _ = word_paths(token,language)
        if not curves:
            raise ValueError('The words contain no drawable letters.')
        if width>35:
            raise ValueError('A word is too long. Add spaces between shorter words.')
    return words, tokens


def darkness_map(crop):
    gray = cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY).astype(np.float32)/255
    foreground = gray[gray<.985]
    if foreground.size:
        low,high = np.percentile(foreground,[2,98])
        if high-low>.1:
            gray = np.clip((gray-low)/(high-low),0,1)
    detail = cv2.GaussianBlur(gray,(0,0),2)-gray
    return np.clip(1-gray+.45*detail,0,1)


def ascii_paths(darkness,width,height,columns):
    rows = max(2,round(height/width*columns*.52))
    small = cv2.resize(darkness,(columns,rows),interpolation=cv2.INTER_AREA)
    glyphs = sorted([(word_paths(c),c) for c in ASCII_RAMP if c!=' '],key=lambda item:item[0][2])
    strokes, count, lines = [], 0, []
    cell_w,cell_h = width/columns,height/rows
    for row in range(rows):
        text = ''
        for col in range(columns):
            tone = float(small[row,col])
            if tone<.08:
                text += ' '; continue
            (curves,glyph_width,_),char = glyphs[min(len(glyphs)-1,int(tone*len(glyphs)))]
            size = min(cell_h*.95,cell_w*.88/glyph_width)
            origin = np.array([col*cell_w+(cell_w-glyph_width*size)/2,row*cell_h+(cell_h-size)/2])
            strokes.extend([p*size+origin for p in curves]); count += 1; text += char
        lines.append(text)
    return strokes, {'grid_columns':columns,'grid_rows':rows,'character_count':count,'ascii_text':'\n'.join(lines)}


def fill_words(darkness,width,height,tokens,language,pitch):
    strokes, count, index = [], 0, 0
    bayer = np.array([[0,2],[3,1]])
    for _ in range(2):
        bayer = np.block([[4*bayer,4*bayer+2],[4*bayer+3,4*bayer+1]])
    rows = max(1,int(height/pitch)); cell_h = height/rows
    for row in range(rows):
        x = 0.0; column = 0
        while x<width:
            curves, native_w, _ = word_paths(tokens[index%len(tokens)],language)
            nominal = cell_h*.96; cell_w = native_w*nominal+.75
            if cell_w>width:
                raise ValueError('This word is wider than the portrait. Use shorter words or Fine detail.')
            if x+cell_w>width:
                break
            h,w = darkness.shape
            a,b = int(x/width*w),max(1,int((x+cell_w)/width*w))
            c,d = int(row/rows*h),max(1,int((row+1)/rows*h))
            tone = float(darkness[c:d,a:b].mean())**1.8
            # Fixed lettering size and pen width. Ordered sampling controls only
            # occupancy: dark areas pack words; light areas leave wider gaps.
            threshold = (bayer[row%8,column%8]+.5)/64
            if tone>threshold:
                size = nominal*.94
                origin = np.array([x+(cell_w-native_w*size)/2,row*cell_h+(cell_h-size)/2])
                strokes.extend([p*size+origin for p in curves])
                count += 1
            x += cell_w; index += 1; column += 1
    return strokes, {'word_count':count,'grid_rows':rows,'tone_method':'word_spacing_and_density','constant_letter_size':True}


def contour_words(crop,width,height,tokens,language,pitch):
    # Sample edges at a bounded resolution; the uploaded picture is preserved.
    gray = cv2.cvtColor(crop,cv2.COLOR_BGR2GRAY)
    scale = min(1,640/max(gray.shape)); gray = cv2.resize(gray,None,fx=scale,fy=scale)
    edges = cv2.Canny(cv2.GaussianBlur(gray,(3,3),0),55,130)
    curves = centerlines(edges)
    physical = [c*[width/gray.shape[1],height/gray.shape[0]] for c in curves if len(c)>2]
    physical.sort(key=lambda p:np.linalg.norm(np.diff(p,axis=0),axis=1).sum(),reverse=True)
    strokes, count, index = [], 0, 0
    size = pitch*.8
    for route in physical[:{'Coarse':80,'Standard':140,'Fine':220}[min(DETAILS,key=lambda k:abs(DETAILS[k][1]-pitch))]]:
        if route[-1,0]<route[0,0]: route = route[::-1]
        delta = np.diff(route,axis=0); lengths = np.linalg.norm(delta,axis=1)
        keep = np.r_[True,lengths>1e-6]; route = route[keep]
        if len(route)<2: continue
        lengths = np.linalg.norm(np.diff(route,axis=0),axis=1); arc = np.r_[0,np.cumsum(lengths)]
        cursor = 0.0
        while True:
            paths,native_w,_ = word_paths(tokens[index%len(tokens)],language)
            advance = native_w*size+.8
            if cursor+advance>arc[-1]: break
            for path in paths:
                s = np.clip(cursor+path[:,0]*size,0,arc[-1])
                ix = np.minimum(np.searchsorted(arc,s,side='right')-1,len(route)-2)
                tangent = (route[ix+1]-route[ix])/lengths[ix,None]
                point = route[ix]+tangent*(s-arc[ix])[:,None]
                normal = np.column_stack((-tangent[:,1],tangent[:,0]))
                placed = point+normal*((path[:,1]-.5)*size)[:,None]
                if np.all((placed>=[0,0])&(placed<=[width,height])): strokes.append(placed)
            count += 1; index += 1; cursor += advance
    return strokes, {'word_count':count,'contour_count':min(len(physical),220)}


def paths_svg(strokes,title):
    paths = ''.join('<path d="'+' '.join(('M' if i==0 else 'L')+f' {x:.3f},{y:.3f}' for i,(x,y) in enumerate(p))+'"/>' for p in strokes)
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210">'
            f'<title>{escape(title)}</title><g fill="none" stroke="black" stroke-width="0.22" stroke-linecap="round" stroke-linejoin="round">'+paths+'</g></svg>')


def generate_text(bgr,crop,report=print,style='ascii',words='',language='English',layout='Tone fill',
                  detail='Standard',height_mm=150,metadata=None):
    from backend.svg.portrait import OUTPUT, estimate_svg, plot_settings
    from backend.plotter.metrics import source_digest, append_metrics
    if style not in TEXT_STYLES or detail not in DETAILS or layout not in ('Tone fill','Follow contours'):
        raise ValueError('Choose a supported text portrait style, layout, and detail.')
    if language not in LANGUAGES or not math.isfinite(height_mm) or not 40<=height_mm<=170:
        raise ValueError('Choose a supported language and a height from 40 to 170 mm.')
    started = time.perf_counter(); aspect = crop.shape[1]/crop.shape[0]
    height = min(height_mm,240/aspect); width = height*aspect
    report('Shaping letters and building real pen strokes locally...')
    extra = {}; clean = ''
    if style=='ascii':
        strokes,extra = ascii_paths(darkness_map(crop),width,height,DETAILS[detail][0])
    else:
        clean,tokens = clean_words(words,language)
        strokes,extra = (contour_words(crop,width,height,tokens,language,DETAILS[detail][1]) if layout=='Follow contours'
                        else fill_words(darkness_map(crop),width,height,tokens,language,DETAILS[detail][1]))
    strokes = [p for p in strokes if len(p)>=2]
    if not strokes:
        raise ValueError('No text strokes fit this image. Try Tone fill, a darker image, or finer detail.')
    if len(strokes)>100000:
        raise ValueError('Too many letter strokes. Choose a coarser detail level.')
    offset = np.array([(297-width)/2,(210-height)/2]); strokes = [p+offset for p in strokes]
    if not all(np.isfinite(p).all() and ((p>=[10,10])&(p<=[279,200])).all() for p in strokes):
        raise ValueError('The text would exceed the drawing area. Choose a smaller image size.')
    OUTPUT.mkdir(exist_ok=True)
    base = OUTPUT / f'{style}-{time.strftime("%Y%m%d-%H%M%S")}-{time.time_ns()%1000000:06d}'
    svg = base.with_suffix('.svg'); svg.write_text(paths_svg(strokes,'ASCII portrait' if style=='ascii' else clean),encoding='utf-8')
    report(f'Estimating {len(strokes):,} letter strokes; text portraits have no two-minute cap...')
    estimate = estimate_svg(svg)
    if estimate['pen_lifts']<1 or not math.isfinite(estimate['seconds']):
        raise ValueError('The driver could not estimate a drawable text portrait.')
    cv2.imwrite(str(base.with_suffix('.photo.png')),bgr)
    image = Image.new('RGB',(297*8,210*8),'white'); draw = ImageDraw.Draw(image)
    for path in strokes: draw.line([tuple(p*8) for p in path],fill='#151515',width=2)
    image.save(base.with_suffix('.png'))
    ascii_text = extra.pop('ascii_text',None)
    if ascii_text is not None: base.with_suffix('.txt').write_text(ascii_text,encoding='utf-8')
    result = {'svg':str(svg),'photo':str(base.with_suffix('.photo.png')),'preview':str(base.with_suffix('.png')),
              'drawing_style':style,'mode':'local','api_cost_usd':0,'time_limit_seconds':None,
              'height_mm':round(height,1),'width_mm':round(width,1),'requested_height_mm':height_mm,
              'stroke_count':len(strokes),'words':clean,'language':language,'text_layout':layout,'text_detail':detail,
              'source_sha256':source_digest(bgr),'settings':plot_settings(),**estimate,**extra,**(metadata or {})}
    result['processing_seconds'] = round(time.perf_counter()-started,2)
    base.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUTPUT/'latest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    append_metrics(result)
    return result
