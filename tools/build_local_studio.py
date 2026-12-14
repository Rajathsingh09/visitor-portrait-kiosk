"""Adapt the user-supplied reference, keeping its actual local renderers."""
import json
from pathlib import Path
import re
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
source=Path.home()/'Downloads'/'portrait-studio.html'
html=source.read_text(encoding='utf-8')
families={'archivoblack':'Archivo Black','bebasneue':'Bebas Neue','caveat':'Caveat',
          'dmserifdisplay':'DM Serif Display','hankengrotesk':'Hanken Grotesk','ibmplexmono':'IBM Plex Mono',
          'oswald':'Oswald','playfairdisplay':'Playfair Display','spacegrotesk':'Space Grotesk','spacemono':'Space Mono'}
css=[]; records=[]
catalog_path=ROOT/'assets'/'fonts'/'web-catalog.json'
catalog=json.loads(catalog_path.read_text()) if catalog_path.exists() else {}
def download(url,target):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url,timeout=30) as response: data=response.read()
            target.write_bytes(data);return
        except Exception:
            if attempt==2:raise
            time.sleep(.5)
for family,name in families.items():
    if family not in catalog:
        catalog[family]=json.load(urllib.request.urlopen('https://api.github.com/repos/google/fonts/contents/ofl/'+family,timeout=30))
        catalog_path.write_text(json.dumps(catalog,indent=2),encoding='utf-8')
    items=catalog[family]
    fonts=[i for i in items if i['name'].endswith('.ttf') and 'Italic' not in i['name']]
    variable=[i for i in fonts if '[' in i['name']]
    chosen=variable[:1] if variable else [i for i in fonts if any(s in i['name'] for s in ('-Regular.','-SemiBold.','-Bold.'))]
    for item in chosen:
        filename='web-'+family+'-'+re.sub('[^a-zA-Z0-9.-]','_',item['name'])
        target=ROOT/'assets'/'fonts'/filename
        if not target.exists() or target.stat().st_size==0:download(item['download_url'],target)
        weight='100 900' if '[' in item['name'] else '600' if 'SemiBold' in item['name'] else '700' if '-Bold' in item['name'] else '400'
        css.append(f"@font-face{{font-family:'{name}';font-style:normal;font-weight:{weight};font-display:swap;src:url('/fonts/{filename}') format('truetype');}}")
        records.append({'file':filename,'source':item['download_url']})
    license_item=next(i for i in items if i['name']=='OFL.txt')
    target=ROOT/'assets'/'fonts'/('web-'+family+'-OFL.txt')
    if not target.exists() or target.stat().st_size==0:download(license_item['download_url'],target)
for family,name in [('notosansdevanagari','Noto Sans Devanagari'),('notosanskannada','Noto Sans Kannada')]:
    css.append(f"@font-face{{font-family:'{name}';font-weight:100 900;src:url('/fonts/{family}.ttf') format('truetype');}}")
(ROOT/'assets'/'fonts'/'web-fonts.css').write_text('\n'.join(css),encoding='utf-8')
(ROOT/'assets'/'fonts'/'web-sources.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
html=re.sub(r'<link rel="stylesheet" href="https://fonts.googleapis.com/[^>]+>', '<link rel="stylesheet" href="/fonts/web-fonts.css">', html)
html=html.replace('<title>Portrait Studio</title>','<title>Portrait Studio Local</title>')
html=html.replace('id="bSave" disabled>Save image</button>', 'id="bSave" disabled>Save image</button><button class="btn" id="bPlot" disabled>Prepare pen drawing</button>')
html=html.replace('<p class="status" id="status"', '<p class="status" id="plotterStatus">Local processing · No AI calls · ₹0 API cost</p><p class="status" id="status"')
html=html.replace('</aside>', '</aside><dialog id="plotReview" style="max-width:780px;width:95%;background:var(--panel);color:var(--text);border:1px solid var(--line);border-radius:10px"><h2>Black-pen preview</h2><p id="plotFacts"></p><img id="penPreview" alt="Actual pen-stroke preview on white paper" style="display:block;max-width:100%;max-height:60vh;margin:auto"><p class="hint">One pen, black ink on white paper. Screen fonts may look bolder than pen strokes. Use the machine’s pause button during drawing.</p><div class="row" style="margin-top:1rem"><a class="btn" id="svgDownload" download>Save SVG</a><button class="btn primary" id="drawPen" disabled>Draw this preview</button><button class="btn" id="closePlot">Close</button></div><p id="plotMessage" role="status"></p></dialog>')
html=html.replace("const phrase =", "const phrase =")
html=html.replace("let phrase = Array.from((p.words || '').replace(/\\s+/g, ' ')); if (!phrase.some(c => c !== ' ')) phrase = Array.from('PARSEC ');",
                  "const graphemes = text => typeof Intl.Segmenter === 'function' ? [...new Intl.Segmenter(p.language === 'Hindi' ? 'hi' : p.language === 'Kannada' ? 'kn' : 'en', {granularity:'grapheme'}).segment(text)].map(s=>s.segment) : Array.from(text); let phrase = graphemes((p.words || '').replace(/\\s+/g, ' ')); if (!phrase.some(c => c !== ' ')) phrase = graphemes('Jai Shri Ram ');")
html=html.replace("{ key: 'words', label: 'Words or numbers to repeat', type: 'text', def: 'PARSEC ', max: 40 },",
                  "{ key: 'language', label: 'Language', type: 'select', def: 'English', options: [['English','English'],['Hindi','Hindi'],['Kannada','Kannada']] },\n    { key: 'words', label: 'Words or numbers to repeat', type: 'text', def: 'Jai Shri Ram ', max: 160 },")
html=html.replace('max = 30','max = 160')
html=html.replace("'Archivo Black','Arial Black',Impact,sans-serif", "'Archivo Black','Noto Sans Devanagari','Noto Sans Kannada','Arial Black',Impact,sans-serif")
# Same renderers, with a paper/pen palette rather than a bright terminal screen.
for style_id,next_id in [('ascii','dither'),('words','spiral')]:
    start=html.index("id: '"+style_id+"'");end=html.index("id: '"+next_id+"'",start)
    section=html[start:end]
    if style_id=='ascii':
        section=section.replace("def: '#262626'","def: '#ffffff'").replace("label: 'Character colour', type: 'color', def: '#ffffff'","label: 'Character colour', type: 'color', def: '#151515'")
        section=section.replace("label: 'Dense characters where the photo is dark', type: 'toggle', def: false","label: 'Dense characters where the photo is dark', type: 'toggle', def: true")
    else:
        section=section.replace("def: '#111111'","def: '#ffffff'").replace("label: 'Letter colour', type: 'color', def: PAPER","label: 'Letter colour', type: 'color', def: '#151515'")
        section=section.replace("label: 'Big letters where the photo is light', type: 'toggle', def: true","label: 'Big letters where the photo is light', type: 'toggle', def: false")
    html=html[:start]+section+html[end:]
html=html.replace("const change = v => { p[d.key] = v; invalidate({ thumbs: true }); };",
                  "const change = v => { p[d.key] = v; if(st.id==='words' && d.key==='language'){const defaults=['Jai Shri Ram ','जय श्री राम ','ಜೈ ಶ್ರೀ ರಾಮ ']; if(defaults.includes(p.words))p.words=({English:defaults[0],Hindi:defaults[1],Kannada:defaults[2]})[v];} invalidate({ thumbs: true }); }; ")
html=re.sub(r"if \(window.claude && typeof window.claude.use === 'function'\) \{.*?\n\}", '',html,flags=re.S)
html=html.replace("Promise.allSettled([...FONTS.map(loadFont),", "Promise.allSettled([document.fonts.load(\"400 32px 'Noto Sans Devanagari'\",'जय श्री राम'),document.fonts.load(\"400 32px 'Noto Sans Kannada'\",'ಜೈ ಶ್ರೀ ರಾಮ'),...FONTS.map(loadFont),")
bridge=(ROOT/'frontend'/'style-lab'/'plotter-bridge.js').read_text(encoding='utf-8')
html=html.replace('/* ───────────────────────── init ───────────────────────── */',bridge+'\n/* ───────────────────────── init ───────────────────────── */')
html=html.replace('requestAnimationFrame(loop);','requestAnimationFrame(loop);\ninitLocalStudio();')
(ROOT/'frontend'/'style-lab'/'portrait-studio.html').write_text(html,encoding='utf-8')
print('Local reference renderers, fonts, Indic graphemes and plotter bridge installed.')
