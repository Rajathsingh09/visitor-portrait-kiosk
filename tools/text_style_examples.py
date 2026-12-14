"""Same-photo offline examples. Never opens the camera or moves the machine."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import cv2
from PIL import Image, ImageDraw, ImageChops
from backend.svg import portrait as portrait_core
from backend.svg.text import DEFAULT_WORDS

folder=Path(__file__).resolve().parents[1]/'output'/'text-art-examples'
folder.mkdir(parents=True,exist_ok=True)
source=json.loads((portrait_core.OUTPUT/'latest.json').read_text(encoding='utf-8'))['photo']
photo=cv2.imread(source)
if photo is None: raise SystemExit('No saved source photo found.')
engine=portrait_core.PortraitEngine(lambda _:None)
results=[]
cases=[('ascii','English','Tone fill')]+[('word_portrait',lang,'Tone fill') for lang in DEFAULT_WORDS]+[('word_portrait','English','Follow contours')]
with patch.object(portrait_core,'OUTPUT',folder):
    for style,language,layout in cases:
        result=engine.generate_text(photo,lambda _:None,style=style,language=language,
                                    words=DEFAULT_WORDS[language],layout=layout,detail='Standard')
        results.append(result)
        print(json.dumps({k:result[k] for k in ('drawing_style','language','text_layout','seconds','pen_lifts','preview')},ensure_ascii=True),flush=True)
engine.face.close(); engine.hair.close()
(folder/'examples.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
labels=['ASCII','Words / English','Words / Hindi','Words / Kannada','Words / Follow contours']
sheet=Image.new('RGB',(1500,1460),'#eeeae0'); draw=ImageDraw.Draw(sheet)
for i,(result,label) in enumerate(zip(results,labels)):
    image=Image.open(result['preview']).convert('RGB')
    bounds=ImageChops.difference(image,Image.new('RGB',image.size,'white')).getbbox()
    image=image.crop(bounds); image.thumbnail((455,600))
    x=(i%3)*500+(500-image.width)//2; y=(i//3)*730+64
    sheet.paste(image,(x,y)); draw.text(((i%3)*500+20,(i//3)*730+18),label,fill='#172d23',font_size=25)
    draw.text(((i%3)*500+20,(i//3)*730+675),f"Estimate: {result['seconds']/60:.1f} minutes",fill='#172d23',font_size=22)
sheet.save(folder/'styles-comparison.png')
