"""AI composes the finished text art; local code only traces its existing ink."""
import json
import math
from pathlib import Path
import time
import unicodedata

import cv2
import numpy as np
from PIL import Image,ImageDraw

from backend.svg.text import centerlines,paths_svg,LANGUAGES


from backend.prompts.text_art import text_art_prompt


def prepare_ai_art(bgr,artwork,report=print,style='word_portrait',words='',language='English',
                   layout='Tone fill',detail='Standard',scope='Face only',height_mm=150,
                   subject_mode='single',provider='AI',usage=None,ai_seconds=None,prompt='',started=None):
    from backend.svg.portrait import OUTPUT,estimate_svg,plot_settings
    from backend.plotter.metrics import source_digest,append_metrics
    started=started or time.perf_counter()
    words=unicodedata.normalize('NFC',' '.join(str(words).split()))
    if style not in ('ascii','word_portrait') or language not in LANGUAGES:
        raise ValueError('Unsupported AI text style or language.')
    if not math.isfinite(height_mm) or not 40<=height_mm<=170:
        raise ValueError('Choose a height from 40 to 170 mm.')
    if artwork is None or artwork.ndim!=3:
        raise ValueError('AI did not provide a usable text-art image.')
    gray=cv2.cvtColor(artwork,cv2.COLOR_BGR2GRAY)
    # This is vectorisation, not a new word layout: preserve the AI composition.
    scale=min(1,2048/max(gray.shape))
    if scale<1: gray=cv2.resize(gray,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    ink=np.uint8(gray<180)*255
    y,x=np.where(ink)
    if len(x)<30 or len(x)>ink.size*.65:
        raise ValueError('The AI artwork has too little usable lettering or too much solid fill. No drawing was started.')
    left,right,top,bottom=int(x.min()),int(x.max())+1,int(y.min()),int(y.max())+1
    report('Tracing the AI-composed letters directly into pen strokes...')
    paths=centerlines(ink[top:bottom,left:right])
    if not paths or len(paths)>100000:
        raise ValueError('The AI lettering has too many strokes to process. Try a simpler composition.')
    height=min(height_mm,240*(bottom-top)/(right-left)); width=height*(right-left)/(bottom-top)
    factor=height/max(1,bottom-top-1); offset=np.array([(297-width)/2,(210-height)/2])
    strokes=[p*factor+offset for p in paths if len(p)>=2]
    if not all(np.isfinite(p).all() and ((p>=[10,10])&(p<=[279,200])).all() for p in strokes):
        raise ValueError('The AI lettering exceeds the tested drawing area.')
    OUTPUT.mkdir(exist_ok=True)
    base=OUTPUT/f'ai-{style}-{time.strftime("%Y%m%d-%H%M%S")}-{time.time_ns()%1000000:06d}'
    svg=base.with_suffix('.svg'); svg.write_text(paths_svg(strokes,'AI-composed text portrait'),encoding='utf-8')
    cv2.imwrite(str(base.with_suffix('.ai.png')),artwork)
    cv2.imwrite(str(base.with_suffix('.photo.png')),bgr)
    if prompt: base.with_suffix('.prompt.txt').write_text(prompt,encoding='utf-8')
    report(f'Estimating {len(strokes):,} AI letter strokes, without a two-minute cap...')
    estimate=estimate_svg(svg)
    if not math.isfinite(estimate['seconds']) or estimate['pen_lifts']<1:
        raise ValueError('The driver could not estimate the AI text drawing.')
    preview=Image.new('RGB',(297*8,210*8),'white'); pen=ImageDraw.Draw(preview)
    for path in strokes: pen.line([tuple(p*8) for p in path],fill='#151515',width=2)
    preview.save(base.with_suffix('.png'))
    result={'svg':str(svg),'photo':str(base.with_suffix('.photo.png')),'preview':str(base.with_suffix('.png')),
            'ai_image':str(base.with_suffix('.ai.png')),'mode':'ai','provider':provider,
            'drawing_style':style,'text_engine':'AI finished artwork','words':words,'language':language,
            'text_layout':layout,'text_detail':detail,'text_scope':scope,'subject_mode':subject_mode,
            'height_mm':round(height,1),'width_mm':round(width,1),'requested_height_mm':height_mm,
            'stroke_count':len(strokes),'words_verified':False,'time_limit_seconds':None,
            'api_cost_usd':(usage or {}).get('estimated_usd'),'cost_estimate':usage or {},'ai_seconds':ai_seconds,
            'source_sha256':source_digest(bgr),'settings':plot_settings(),**estimate,
            'processing_seconds':round(time.perf_counter()-started,2)}
    if style=='ascii': result.update(grid_columns='AI',grid_rows='AI')
    base.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUTPUT/'latest.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    append_metrics(result)
    return result
