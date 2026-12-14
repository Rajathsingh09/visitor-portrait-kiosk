"""User's local canvas studio + offline SVG preparation + official USB driver."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import io
import importlib
import json
import math
import mimetypes
from pathlib import Path
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

import cv2
import numpy as np
from PIL import Image,ImageDraw

from backend.config.paths import resource,DATA_ROOT
from backend.svg.portrait import estimate_svg,draw_svg,plot_settings
from backend.svg.text import centerlines,paths_svg

WEB=resource('web'); FONTS=resource('fonts')
OUTPUT=DATA_ROOT/'local-studio'; OUTPUT.mkdir(parents=True,exist_ok=True)
JOBS={}; LOCK=threading.Lock(); PREPARE=threading.Lock(); DRAW=threading.Lock()
POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='local-portrait')
STYLE_OUTPUT=DATA_ROOT/'style-tests'
STYLE_JOBS={}
STYLE_SESSION_KEY=''
KEY_DIALOG=threading.Lock()
STYLE_RELOAD=False
STYLE_RELOAD_STAMP=None
STYLE_RELOAD_LOCK=threading.Lock()


def style_backend():
    """Optional development reload preserves in-memory keys between prompt edits."""
    global STYLE_RELOAD_STAMP
    with STYLE_RELOAD_LOCK:
        modules=[importlib.import_module(name) for name in
                 ('backend.generation.text_art','backend.styles.catalog','backend.svg.preparation')]
        if STYLE_RELOAD and not PREPARE.locked():
            stamp=tuple(Path(module.__file__).stat().st_mtime_ns for module in modules)
            if STYLE_RELOAD_STAMP is not None and stamp!=STYLE_RELOAD_STAMP:
                modules=[importlib.reload(module) for module in modules]
            STYLE_RELOAD_STAMP=stamp
        return modules[-1]


def style_key_configured():
    from backend.generation.gemini import configured_key
    return bool(STYLE_SESSION_KEY or configured_key('Gemini'))


def enter_style_key_on_desktop():
    """Explicit user entry only. Keep the key in server memory, never return it."""
    global STYLE_SESSION_KEY
    if not KEY_DIALOG.acquire(False):
        raise ValueError('The private desktop key dialog is already open.')
    root=None
    try:
        import tkinter as tk
        from tkinter import simpledialog
        root=tk.Tk();root.withdraw();root.attributes('-topmost',True)
        key=simpledialog.askstring('Gemini key — private desktop entry',
            'Paste your Gemini API key here (Ctrl+V).\nIt stays in memory until the test server closes.\nIt is never written to a file or returned to the browser.',
            parent=root,show='*')
        if key is not None:
            key=key.strip()
            if not key or any(c.isspace() for c in key):
                raise ValueError('Paste only the API key, without spaces or surrounding instructions.')
            with LOCK:STYLE_SESSION_KEY=key
        return {'key_configured':style_key_configured(),'cancelled':key is None,'session_only':True}
    finally:
        if root is not None:root.destroy()
        KEY_DIALOG.release()


def style_test_worker(identity, data):
    from backend.svg.preparation import run_comparison
    folder=STYLE_OUTPUT/identity
    try:
        photo=decode_image(data.pop('image',None))
        if not data.get('api_key'):
            with LOCK:data['api_key']=STYLE_SESSION_KEY
        resume_id=data.pop('resume_id',None)
        resume_folder=STYLE_OUTPUT/resume_id if resume_id else None
        def report(message):
            with LOCK:STYLE_JOBS[identity]['message']=message
        result=run_comparison(photo,data,folder,report,resume_folder=resume_folder)
        with LOCK:STYLE_JOBS[identity].update(state='ready',message='Comparison ready.',result=result)
    except Exception as error:
        # Provider errors are redacted by the existing API client. Never expose input data.
        safe=str(error).replace(str(data.get('api_key') or '\0'),'[key]')
        partial=folder/'comparison.json'
        with LOCK:
            STYLE_JOBS[identity].update(state='error',error=safe)
            if partial.exists():STYLE_JOBS[identity]['result']=json.loads(partial.read_text(encoding='utf-8'))
    finally:
        data.clear()
        PREPARE.release()


def decode_image(data):
    if not isinstance(data,str) or len(data)>18_000_000 or not data.startswith('data:image/png;base64,'):
        raise ValueError('Use a PNG image under 12 MB.')
    try:
        raw=base64.b64decode(data.split(',',1)[1],validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            w,h=image.size
            if w<10 or h<10 or w>3200 or h>3200 or w*h>8_000_000:
                raise ValueError('Use an image up to 3200 pixels per side and 8 million pixels.')
            return cv2.cvtColor(np.array(image.convert('RGB')),cv2.COLOR_RGB2BGR)
    except (OSError,ValueError) as error:
        raise ValueError('The image could not be read or is too large.') from error


def prepare_plot(data):
    if data.get('style') not in ('ascii','words'):
        raise ValueError('Plotter export currently supports ASCII and Word portrait. Other styles can be saved as images.')
    image=decode_image(data.get('image'))
    gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    # The browser renders black-on-white specifically for the plotter.
    border=np.r_[gray[0],gray[-1],gray[:,0],gray[:,-1]]
    if np.median(border)<180:
        raise ValueError('Use the black-pen preview on white paper for plotting.')
    ink=np.uint8(gray<160)*255
    yy,xx=np.where(ink)
    if len(xx)<20 or len(xx)>ink.size*.65:
        raise ValueError('No usable lettering found, or the picture contains too much solid fill.')
    x0,x1,y0,y1=int(xx.min()),int(xx.max())+1,int(yy.min()),int(yy.max())+1
    strokes=centerlines(ink[y0:y1,x0:x1])
    if not strokes or len(strokes)>120000:
        raise ValueError('Too many small strokes. Reduce Letters across and prepare again.')
    height=150.; width=height*(x1-x0)/(y1-y0)
    if width>240: height*=240/width; width=240.
    factor=height/max(1,y1-y0-1); offset=np.array([(297-width)/2,(210-height)/2])
    strokes=[p*factor+offset for p in strokes if len(p)>1]
    if not all(np.isfinite(p).all() and ((p>=[10,10])&(p<=[279,200])).all() for p in strokes):
        raise ValueError('The drawing exceeds the tested page area.')
    identity=hashlib.sha256(ink.tobytes()+json.dumps(plot_settings(),sort_keys=True).encode()).hexdigest()[:16]
    svg=OUTPUT/f'local-{identity}.svg'; svg.write_text(paths_svg(strokes,'Local photo-to-text portrait'),encoding='utf-8')
    info=estimate_svg(svg)
    if info['pen_lifts']<1 or not math.isfinite(info['seconds']):
        raise ValueError('The driver could not estimate this drawing.')
    preview=Image.new('RGB',(2376,1680),'white'); pen=ImageDraw.Draw(preview)
    for p in strokes: pen.line([tuple(v*8) for v in p],fill='#151515',width=2)
    preview.save(OUTPUT/f'local-{identity}.png')
    cv2.imwrite(str(OUTPUT/f'local-{identity}.source.png'),image)
    if data.get('source'):
        source=decode_image(data['source'])
        cv2.imwrite(str(OUTPUT/f'local-{identity}.photo.png'),source)
    info.update(id=identity,state='ready',style=data['style'],svg=str(svg),
                svg_url=f'/output/local-{identity}.svg',preview_url=f'/output/local-{identity}.png',
                api_cost_usd=0,ai_used=False,settings=plot_settings(),stroke_count=len(strokes),
                height_mm=round(height,1),width_mm=round(width,1),parameters=data.get('parameters',{}))
    (OUTPUT/f'local-{identity}.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    return info


def prepare_worker(identity,data):
    try:
        result=prepare_plot(data)
        with LOCK:JOBS[identity].update(state='ready',result=result)
    except Exception as error:
        with LOCK:JOBS[identity].update(state='error',error=str(error))
    finally:PREPARE.release()


def device_status():
    from serial.tools.list_ports import comports
    ports=[p.device for p in comports() if '04D8:FD92' in p.hwid.upper()]
    return {'app':'Portrait Studio Local','devices':ports,'drawing':DRAW.locked(),'ai_used':False,'api_cost_usd':0}


def draw_worker(identity,result):
    try:
        seconds=draw_svg(result['svg'],'ascii' if result['style']=='ascii' else 'word_portrait')
        with LOCK:JOBS[identity].update(state='done',actual_seconds=seconds)
    except Exception as error:
        with LOCK:JOBS[identity].update(state='error',error=str(error))
    finally:DRAW.release()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def send(self,value,status=200):
        self.bytes(json.dumps(value,ensure_ascii=False).encode(), 'application/json; charset=utf-8', status)

    def bytes(self,data,kind,status=200):
        self.send_response(status); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cross-Origin-Resource-Policy','same-origin'); self.end_headers(); self.wfile.write(data)

    def do_GET(self):
        url=urllib.parse.urlsplit(self.path); path=urllib.parse.unquote(url.path)
        if path=='/api/status':return self.send(device_status())
        if path=='/api/style-test/status':
            return self.send({'provider':'Gemini','key_configured':style_key_configured(),
                              'session_key':bool(STYLE_SESSION_KEY)})
        if path=='/api/style-test/catalog':
            backend=style_backend()
            from backend.styles.catalog import style_catalog
            catalog=style_catalog(backend.comparison_prompts({}))
            catalog['prompt_revision']=backend.PROMPT_REVISION
            catalog['prompt_revisions']=backend.PROMPT_REVISIONS
            for style in catalog['styles']:style['enhancement_prompt']=backend.enhancement_prompt(style['id'],{})
            return self.send(catalog)
        if path=='/api/style-test/latest':
            from backend.svg.preparation import load_saved_comparison
            candidates=sorted(STYLE_OUTPUT.glob('*/comparison.json'),key=lambda p:p.stat().st_mtime,reverse=True)
            for saved in candidates:
                try:return self.send({'result':load_saved_comparison(saved.parent)})
                except (OSError,ValueError):continue
            return self.send({'result':None})
        if path=='/api/style-test/job':
            identity=urllib.parse.parse_qs(url.query).get('id',[''])[0]
            with LOCK:job=dict(STYLE_JOBS.get(identity,{}))
            return self.send(job if job else {'error':'Unknown style test'},200 if job else 404)
        if path=='/api/job':
            identity=urllib.parse.parse_qs(url.query).get('id',[''])[0]
            with LOCK:job=dict(JOBS.get(identity,{}))
            return self.send(job if job else {'error':'Unknown drawing'},200 if job else 404)
        target=None
        if path=='/':target=WEB/'portrait-studio.html'
        elif path=='/style-test':target=WEB/'style-test.html'
        elif path=='/style-test.js':target=WEB/'style-test.js'
        elif path=='/api/sample-photo':target=OUTPUT/'demo-source.png'
        elif path.startswith('/style-test-output/'):
            pieces=path.removeprefix('/style-test-output/').split('/')
            if len(pieces)==2:
                candidate=(STYLE_OUTPUT/pieces[0]/pieces[1]).resolve()
                if (len(pieces[0])==20 and all(c in '0123456789abcdef' for c in pieces[0])
                    and candidate.parent==STYLE_OUTPUT.resolve()/pieces[0]
                    and candidate.suffix in ('.svg','.png')):target=candidate
        elif path.startswith('/fonts/'):
            candidate=(FONTS/path.removeprefix('/fonts/')).resolve()
            if candidate.parent==FONTS.resolve() and candidate.suffix in ('.ttf','.woff2','.css'):target=candidate
        elif path.startswith('/output/'):
            candidate=(OUTPUT/path.removeprefix('/output/')).resolve()
            if candidate.parent==OUTPUT.resolve() and candidate.suffix in ('.svg','.png'):target=candidate
        if target and target.is_file():
            return self.bytes(target.read_bytes(),mimetypes.guess_type(target.name)[0] or 'application/octet-stream')
        self.send({'error':'Not found'},404)

    def do_POST(self):
        origin=self.headers.get('Origin')
        if origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'):
            return self.send({'error':'Use the local studio window.'},403)
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=20_000_000:raise ValueError('The request is too large.')
            data=json.loads(self.rfile.read(size))
            if not isinstance(data,dict):raise ValueError('Use a JSON object.')
            if self.path=='/api/style-test/key-dialog':
                return self.send(enter_style_key_on_desktop())
            if self.path=='/api/style-test/clear-session-key':
                global STYLE_SESSION_KEY
                with LOCK:STYLE_SESSION_KEY=''
                return self.send({'key_configured':style_key_configured(),'session_key':False})
            if self.path=='/api/style-test/start':
                style_backend()
                from backend.svg.preparation import layout_options,comparison_categories,comparison_styles,text_options
                from backend.generation.gemini import configured_key
                layout_options(data)
                categories=comparison_categories(data)
                comparison_styles(data)
                text_options(data)
                resume_id=data.get('resume_id')
                if resume_id is not None:
                    if (not isinstance(resume_id,str) or len(resume_id)!=20 or
                        any(c not in '0123456789abcdef' for c in resume_id) or
                        not (STYLE_OUTPUT/resume_id/'comparison.json').is_file()):
                        raise ValueError('The saved comparison could not be resumed. Reload the page.')
                if not isinstance(data.get('api_key',''),str):raise ValueError('Use a Gemini session key.')
                if any(c!='offline' for c in categories) and not resume_id and not data.get('api_key','').strip() and not style_key_configured():
                    raise ValueError('Enter your Gemini key in the private field first.')
                if not isinstance(data.get('hybrid',True),bool):raise ValueError('Choose a valid comparison mode.')
                if DRAW.locked():raise ValueError('Wait for the current drawing to finish.')
                if not PREPARE.acquire(False):raise ValueError('Another preparation is running.')
                identity=hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:20]
                with LOCK:STYLE_JOBS[identity]={'id':identity,'state':'preparing','message':'Starting Gemini comparison…'}
                POOL.submit(style_test_worker,identity,data)
                return self.send({'id':identity,'state':'preparing'})
            if self.path=='/api/prepare':
                if DRAW.locked():raise ValueError('Wait for the current drawing to finish.')
                if not PREPARE.acquire(False):raise ValueError('An estimate is already running.')
                identity=hashlib.sha256(str(time.time_ns()).encode()).hexdigest()[:20]
                with LOCK:JOBS[identity]={'id':identity,'state':'preparing'}
                POOL.submit(prepare_worker,identity,data)
                return self.send({'id':identity,'state':'preparing'})
            if self.path=='/api/draw':
                if data.get('confirmed') is not True:raise ValueError('Confirm paper and pen readiness first.')
                with LOCK:job=JOBS.get(data.get('id'))
                if not job or job.get('state')!='ready':raise ValueError('Prepare and inspect the pen preview first.')
                if not device_status()['devices']:raise ValueError('The NextDraw is disconnected. Previews and SVG export still work.')
                if not DRAW.acquire(False):raise ValueError('The plotter is already drawing.')
                job['state']='drawing'
                threading.Thread(target=draw_worker,args=(data['id'],job['result']),daemon=True).start()
                return self.send({'state':'drawing'})
            return self.send({'error':'Not found'},404)
        except (ValueError,TypeError,KeyError) as error:self.send({'error':str(error)},400)


def open_studio(url):
    if sys.platform=='win32':
        for path in (Path('C:/Program Files/Google/Chrome/Application/chrome.exe'),Path('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')):
            if path.exists():
                subprocess.Popen([str(path),'--app='+url,'--window-size=1400,1000'],creationflags=subprocess.CREATE_NO_WINDOW)
                return
    webbrowser.open(url)


def main():
    global STYLE_RELOAD
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8781);parser.add_argument('--serve-only',action='store_true');parser.add_argument('--reload-styles',action='store_true');args=parser.parse_args()
    STYLE_RELOAD=args.reload_styles
    url=f'http://127.0.0.1:{args.port}/'
    try:
        status=json.load(urllib.request.urlopen(url+'api/status',timeout=1))
        if status.get('app')=='Portrait Studio Local':
            if not args.serve_only:open_studio(url)
            return
    except Exception:pass
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    if not args.serve_only:threading.Timer(.3,lambda:open_studio(url)).start()
    server.serve_forever()


if __name__=='__main__':
    if sys.stdout is None:sys.stdout=(OUTPUT/'server.log').open('a',encoding='utf-8')
    if sys.stderr is None:sys.stderr=(OUTPUT/'errors.log').open('a',encoding='utf-8')
    main()
