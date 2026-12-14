"""Use the saved group photo to verify a group preview; never moves the arm."""
import getpass
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import cv2
from backend.svg.portrait import PortraitEngine,OUTPUT

key=getpass.getpass('Gemini session key (hidden): ')
source=OUTPUT/'portrait-20261202-190819-892000.photo.png'
photo=cv2.imread(str(source))
if photo is None:raise RuntimeError('The source group photo could not be read.')
engine=PortraitEngine(print)
points=engine.detect_face_points(photo,'group')
print('Detected people:',len(points),flush=True)
try:
    result=engine.generate_ai(photo,key,print,provider='Gemini',subject_mode='group')
    print(json.dumps({name:result.get(name) for name in ('svg','preview','ai_image','face_count','seconds','pen_lifts','reference_scope','cost_estimate')}),flush=True)
finally:
    key=None
