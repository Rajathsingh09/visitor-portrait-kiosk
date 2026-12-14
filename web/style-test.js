'use strict';
const el = id => document.getElementById(id);
const defaults = {English:'Jai Shri Ram', Hindi:'जय श्री राम', Kannada:'ಜೈ ಶ್ರೀ ರಾಮ'};
const categories = {
  ai: ['AI', 'Gemini creates the artwork or prepares a portrait for the local pattern renderer.'],
  hybrid: ['Offline + AI enhancement', 'Offline code prepares each sketch first. Gemini enhances that sketch using the original photo only as a likeness reference.'],
  offline: ['Pure offline', 'Offline renderers use the original photo. No AI calls or API cost for this category.']
};
const soloFour = new URLSearchParams(location.search).get('trial') === 'solo-four';
const lighterSolo = new URLSearchParams(location.search).get('trial') === 'lighter-solo';
const fourStyles = ['continuous','hatching','contour','words'];
const lighterStyles = ['contour','hatching','words'];
const fallbackStyles = lighterSolo ? lighterStyles : soloFour ? fourStyles : ['continuous','contour','hatching','dithering','ascii','words'];
let sourceData = null, running = false, catalog = null, previousLanguage = 'English', currentResult = null, sourceMatchesSaved = false, configuredKey = false;
let cameraStream = null, sheetUrl = null;

async function api(path, data) {
  const response = await fetch(path, {method:data?'POST':'GET', headers:data?{'Content-Type':'application/json'}:{}, body:data?JSON.stringify(data):undefined});
  const value = await response.json();
  if (!response.ok) throw Error(value.error || 'Request failed');
  return value;
}
function text(tag, value, cls) {
  const node=document.createElement(tag); node.textContent=value;
  if(cls) node.className=cls;
  return node;
}
function selectedCategories() { return Object.keys(categories).filter(id=>el('category-'+id).checked); }
function savedMatches() {
  const layout=currentResult?.layout;
  return sourceMatchesSaved&&layout&&layout.paper===el('paper').value&&layout.orientation===el('orientation').value&&layout.coverage===Number(el('coverage').value);
}
function matchesWordPrompt(variant, spec) {
  return variant.prompt_revision===(catalog?.prompt_revisions?.words??catalog?.prompt_revision) ||
    (Boolean(spec?.approved)&&variant.ai_prompt===spec.approved_prompt&&el('wordSize').value==='Standard');
}
function readyVariant(category,style) {
  if(!savedMatches())return false;
  const spec=[...(catalog?.styles||[]),...(catalog?.additional_styles||[])].find(item=>item.id===style);
  const expected=category==='ai'?spec?.ai_prompt:spec?.enhancement_prompt;
  return (currentResult?.variants||[]).some(v=>v.name===category+'-'+style&&
    (category==='offline'||(style==='words'?matchesWordPrompt(v,spec):v.ai_prompt===expected))&&
    (category!=='hybrid'||v.hybrid_direction==='offline_then_ai_v1')&&
    (style!=='words'||(v.language===el('language').value&&v.words===el('words').value.trim().replace(/\s+/g,' ').normalize('NFC')&&
      (v.word_size||'Standard')===el('wordSize').value)));
}
function updateRequests() {
  const values=selectedCategories(), count=values.filter(c=>c!=='offline').reduce((n,c)=>n+fallbackStyles.filter(s=>!readyVariant(c,s)).length,0);
  el('requestCount').textContent=count?`${count} Gemini images needed · completed matching previews are reused`:'0 new API calls';
  el('run').textContent=count?(savedMatches()?'Generate missing results with Gemini':'Generate comparison with Gemini'):(values.includes('offline')?'Generate offline comparison':'Selected previews are ready');
  el('key').disabled=running;
  for(const id of ['pasteKey','desktopKey','clearSessionKey'])el(id).disabled=running;
}
function controls(disabled) {
  running=disabled;
  for(const id of ['run','photoQr','paper','orientation','coverage','file','words','language','wordSize',...Object.keys(categories).map(c=>'category-'+c)]) el(id).disabled=disabled;
  document.querySelectorAll('.generate-style').forEach(button=>button.disabled=disabled);
  updateRequests();
}
async function setPhoto(blob) {
  const url=URL.createObjectURL(blob);
  try {
    const image=new Image(); image.src=url; await image.decode();
    const scale=Math.min(1,1280/Math.max(image.width,image.height)), canvas=document.createElement('canvas');
    canvas.width=Math.round(image.width*scale); canvas.height=Math.round(image.height*scale);
    const ctx=canvas.getContext('2d'); ctx.fillStyle='white'; ctx.fillRect(0,0,canvas.width,canvas.height); ctx.drawImage(image,0,0,canvas.width,canvas.height);
    sourceData=canvas.toDataURL('image/png'); sourceMatchesSaved=false; el('source').src=sourceData; el('source').hidden=false; el('run').disabled=false; updateRequests();
    if(soloFour){currentResult=null; el('summary').replaceChildren(); el('results').replaceChildren(); el('combined').hidden=true;}
    el('photoQr').disabled=false;
    el('status').textContent='Reference ready. Every direct Gemini request receives this same photo.';
  } finally { URL.revokeObjectURL(url); }
}
function duration(seconds) { const s=Math.round(seconds); return `${Math.floor(s/60)} min ${s%60} sec`; }
function syncKeyStatus(health) {
  configuredKey=health.key_configured;
  el('clearSessionKey').hidden=!health.session_key;
  if(configuredKey)el('key').placeholder='Gemini key available for this server session';
}
el('pasteKey').addEventListener('click',async()=>{
  try{
    if(!navigator.clipboard?.readText)throw Error('Clipboard API unavailable');
    const value=(await navigator.clipboard.readText()).trim();
    if(!value)throw Error('Clipboard empty');
    el('key').value=value;el('key').focus();
    el('keyStatus').textContent='Key pasted and hidden. No API request has been sent.';
  }catch(error){
    el('keyStatus').textContent='Browser clipboard access failed. Use Enter key in desktop dialog, then paste there with Ctrl+V.';
  }
});
el('desktopKey').addEventListener('click',async()=>{
  el('desktopKey').disabled=true;
  el('keyStatus').textContent='The private key dialog is open on your desktop. Paste with Ctrl+V and choose OK.';
  try{
    const result=await api('/api/style-test/key-dialog',{});
    const health=await api('/api/style-test/status');syncKeyStatus(health);
    el('keyStatus').textContent=result.cancelled?'Key entry cancelled.':
      'Gemini key ready for this server session. It is not written to disk or returned to the browser.';
  }catch(error){el('keyStatus').textContent=error.message;}
  finally{el('desktopKey').disabled=false;}
});
el('clearSessionKey').addEventListener('click',async()=>{
  try{syncKeyStatus(await api('/api/style-test/clear-session-key',{}));el('key').value='';el('keyStatus').textContent='The in-memory session key has been cleared.';}
  catch(error){el('keyStatus').textContent=error.message;}
});
function referenceLinks(parent, sources) {
  const list=document.createElement('div'); list.className='references';
  for(const source of sources||[]) {
    const link=document.createElement('a'); link.href=source.url; link.textContent=source.title;
    link.target='_blank'; link.rel='noopener noreferrer'; list.append(link);
  }
  parent.append(list);
}
function instructions(item) {
  const details=document.createElement('details'); details.append(text('summary','Sketch instructions & references'));
  if(item.sketch_instructions) details.append(text('p',item.sketch_instructions));
  if(item.category!=='ai'&&item.offline_recipe) details.append(text('p',item.offline_recipe));
  if(item.limitation) details.append(text('p',item.limitation,'note'));
  if(item.ai_prompt) details.append(text('p','Prompt sent to Gemini:'),text('pre',item.ai_prompt));
  referenceLinks(details,item.references);
  return details;
}
function showCatalog() {
  el('catalog').replaceChildren();
  for(const style of catalog?.styles||[]) {
    const item=document.createElement('article'); item.append(text('strong',style.label),text('p',style.instructions),text('p',style.offline_recipe),text('p',style.limitation,'note'));
    const prompt=document.createElement('details'); prompt.append(text('summary','Default Gemini sketch prompt'),text('p','The selected words and language are inserted when generating Word sketching.','note'),text('pre',style.ai_prompt)); item.append(prompt);
    if(style.enhancement_prompt){const enhancement=document.createElement('details');enhancement.append(text('summary','Offline sketch → Gemini enhancement prompt'),text('pre',style.enhancement_prompt));item.append(enhancement);}
    referenceLinks(item,style.references); el('catalog').append(item);
  }
  for(const style of catalog?.additional_styles||[]) {
    const item=document.createElement('article');item.append(text('strong',style.label),text('p',style.instructions),text('p',style.offline_recipe),text('p',style.limitation,'note'));
    if(style.ai_prompt){
      const prompt=document.createElement('details');
      prompt.append(text('summary','Gemini sketch prompt'),text('pre',style.ai_prompt));
      item.append(prompt);
    }
    referenceLinks(item,style.references);el('catalog').append(item);
  }
}
function showApprovedWordReference() {
  const style=catalog?.styles?.find(item=>item.id==='words');
  const panel=el('approvedWordReference');
  if(!style?.approved||!style.reference_preview){panel.hidden=true;return;}
  const image=document.createElement('img');
  image.src=style.reference_preview;image.alt='Approved CR7 word portrait from the earlier solo photo';
  image.style.height='420px';
  const link=document.createElement('a');link.href=style.reference_svg;link.textContent='Save approved reference SVG';
  panel.replaceChildren(text('h2','Approved Word sketching reference'),image,
    text('p','Earlier solo reference selected by you. Use Balanced lettering for its original drawing instructions.','note'),link);
  panel.hidden=false;
}
function showResults(result) {
  currentResult=result;
  el('results').replaceChildren();
  const available=[...(catalog?.styles||fallbackStyles.map(id=>({id,label:id}))),...(catalog?.additional_styles||[])];
  const styles=(soloFour||lighterSolo)?fallbackStyles.map(id=>available.find(style=>style.id===id)).filter(Boolean):available;
  for(const [category,[heading,description]] of Object.entries(categories)) {
    if(lighterSolo&&category!=='ai')continue;
    const selected=result.categories||['ai','hybrid','offline'];
    if(!selected.includes(category)) continue;
    const section=document.createElement('section'); section.className='category'; section.dataset.category=category;
    section.append(text('h2',heading),text('p',description,'note'));
    const grid=document.createElement('div'); grid.className='comparison-grid'; section.append(grid);
    for(const style of styles) {
      if(style.categories&&!style.categories.includes(category))continue;
      const item=(result.variants||[]).find(v=>v.name===category+'-'+style.id);
      const failure=(result.errors||[]).find(v=>(v.category||'ai')===category&&v.style===style.id);
      const card=document.createElement('article'); card.className='card'; card.dataset.style=style.id;
      card.append(text('h3',style.label));
      if(category==='ai'&&style.ai_guided)card.append(text('p','AI portrait · locally drawn pattern','note'));
      const matchesPreset=item&&(style.id==='words'?
        matchesWordPrompt(item,style)&&(item.word_size||'Standard')===el('wordSize').value:
        item.ai_prompt===style.ai_prompt);
      const usesApprovedSize=style.id!=='words'||el('wordSize').value==='Standard';
      if(style.approved&&category==='ai'&&matchesPreset&&usesApprovedSize)card.append(text('p','Approved · locked','note'));
      if(item&&category==='ai'&&!matchesPreset)card.append(text('p','Earlier saved output. Generate to apply the current lighter instructions.','note'));
      if(!item) {
        if(category==='hybrid'){
          const offline=(result.variants||[]).find(v=>v.name==='offline-'+style.id);
          if(offline){const input=document.createElement('img');input.src=offline.preview_url;input.alt=`Offline input sketch awaiting Gemini enhancement: ${style.label}`;card.append(input,text('p','Offline input sketch · Gemini enhancement pending','note'));}
        }
        card.append(text('p',failure?failure.error:'Not generated in this saved run. Generate a new comparison to include this style.',failure?'error':'pending'));
        if(category!=='offline'){
          const generate=text('button','Generate this style with Gemini');generate.type='button';generate.className='generate-style';generate.disabled=running;
          generate.addEventListener('click',()=>{el('category-'+category).checked=true;updateRequests();startComparison([category],[style.id]);});
          card.append(generate,text('p',style.ai_guided?'Uses one shared Gemini portrait for matching previews.':'1 Gemini image. Completed matching previews are kept.','note'));
        }
        if(category==='offline'&&style.categories){
          const generate=text('button','Generate offline preview');generate.type='button';generate.className='generate-style';generate.disabled=running;generate.addEventListener('click',()=>startComparison(['offline'],[style.id]));card.append(generate);
        }
        grid.append(card); continue;
      }
      const image=document.createElement('img'); image.src=item.preview_url; image.alt=`Actual SVG pen strokes: ${heading}, ${style.label}`; card.append(image);
      const facts=document.createElement('p'); facts.className='facts';
      if(item.timing_status!=='deferred') facts.append(text('span',item.seconds==null?'Drawing time unavailable':`${duration(item.seconds)} estimated drawing`),document.createElement('br'));
      facts.append(document.createTextNode(`${item.stroke_count.toLocaleString()} SVG ${item.stroke_count===1?'path':'paths'} · ${item.geometric_ink_m.toFixed(2)} m of ink path`),document.createElement('br'),document.createTextNode(`${item.artwork_width_mm} × ${item.artwork_height_mm} mm · ${item.layout.paper} ${item.layout.orientation} · ${Math.round(item.layout.coverage*100)}%`));
      card.append(facts);
      if(item.words) card.append(text('p',`${item.language}: ${item.words} · ${item.word_size||'Standard'} lettering`,'note'));
      if(item.style==='photo_qr'&&category==='ai')card.append(text('p','Gemini artwork · no scan destination configured','note'));
      if(item.ai_guide_url){
        const guide=text('a','View shared Gemini portrait');
        guide.href=item.ai_guide_url;
        card.append(guide);
      }
      if(item.style==='photo_qr'&&category==='offline'){
        card.append(text('p','Offline · $0 API cost · photo shown as a QR pattern','note'));
        card.append(text('p',item.qr_pen_preview_scan_verified?'Pen preview decoded successfully; physical scanning is untested.':'The digital check did not decode this artwork. Treat it as QR-style image art; physical scanning is untested.',item.qr_pen_preview_scan_verified?'note':'note error'));
        if(item.qr_payload_is_demo)card.append(text('p','Encoded text is a demo message, not a destination website.','note'));
      }
      if(item.timing_error) card.append(text('p','Timing blocked: NextDraw’s native dependency needs approval under Windows App Control.','note error'));
      const link=document.createElement('a'); link.href=item.svg_url; link.download=''; link.textContent='Save pen-ready SVG'; card.append(link,instructions(item)); grid.append(card);
      if(item.layers?.length){
        const layers=document.createElement('details');
        layers.append(text('summary','Four pen layers'));
        for(const layer of item.layers){
          const row=document.createElement('p');
          const preview=text('a',layer.label+' preview');
          preview.href=layer.preview_url;
          const svg=text('a','Save SVG');
          svg.href=layer.svg_url; svg.download='';
          row.append(preview,document.createTextNode(' · '),svg);
          layers.append(row);
        }
        card.append(layers);
      }
      if(item.offline_draft_url){const draft=document.createElement('a');draft.href=item.offline_draft_url;draft.target='_blank';draft.rel='noopener';draft.textContent='View offline input sketch';card.append(document.createElement('br'),draft);}
    }
    el('results').append(section);
  }
  const cost=result.api_estimate_usd===undefined?'':` Existing app API cost estimate: $${result.api_estimate_usd.toFixed(4)} before tax.`;
  el('summary').replaceChildren(text('p',`${result.requests?.length||0} Gemini images generated in this saved run.${cost} No physical drawing started.`));
  if(result.reused_ai_images) el('summary').append(text('p',`${result.reused_ai_images} completed AI previews reused without new API calls.`,'note'));
  if(result.archived_ai_first_hybrid_count) el('summary').append(text('p','The previous AI-first hybrid previews were archived. The middle group now requires offline sketches followed by Gemini enhancement.','note'));
  if(!result.driver_available) el('summary').append(text('p','Driver timing is unavailable. Preview generation and SVG export are available; these are not verified drawing durations.','error'));
  updateRequests();
}

function closeCamera() {
  cameraStream?.getTracks().forEach(track=>track.stop());
  cameraStream=null;
  el('video').srcObject=null;
  el('video').hidden=true;
  el('capture').hidden=true;
}

async function showA4Sheet(result) {
  const variants=fourStyles.map(style=>(result.variants||[]).find(item=>item.name==='ai-'+style));
  if(variants.some(item=>!item)) return;
  const centers=[[85,60],[212,60],[85,150],[212,150]];
  const ns='http://www.w3.org/2000/svg';
  const sheet=document.createElementNS(ns,'svg');
  for(const [name,value] of Object.entries({width:'297mm',height:'210mm',viewBox:'0 0 297 210',
    fill:'none',stroke:'#191919','stroke-width':'.35','stroke-linecap':'round','stroke-linejoin':'round'})) sheet.setAttribute(name,value);
  for(const [index,item] of variants.entries()) {
    const response=await fetch(item.svg_url);
    if(!response.ok) throw Error('Could not load a panel for the A4 sheet.');
    const source=new DOMParser().parseFromString(await response.text(),'image/svg+xml');
    const paths=Array.from(source.getElementsByTagNameNS(ns,'path'),element=>element.getAttribute('d'));
    const number='-?(?:\\d+(?:\\.\\d*)?|\\.\\d+)';
    const coordinates=new RegExp(`([ML])\\s*(${number})\\s*,\\s*(${number})`,'g');
    let left=Infinity,top=Infinity,right=-Infinity,bottom=-Infinity;
    for(const path of paths) {
      if(!path||path.replace(coordinates,'').trim()) throw Error('Unexpected SVG pen commands.');
      for(const [, , tx, ty] of path.matchAll(coordinates)) {
        const x=Number(tx),y=Number(ty);
        left=Math.min(left,x); right=Math.max(right,x); top=Math.min(top,y); bottom=Math.max(bottom,y);
      }
    }
    if(!Number.isFinite(left)||right<=left||bottom<=top) throw Error('A panel has no drawable area.');
    const scale=Math.min(.72,81/(right-left),83/(bottom-top));
    const [cx,cy]=centers[index];
    const group=document.createElementNS(ns,'g');
    group.setAttribute('id',fourStyles[index]);
    group.setAttribute('transform',`translate(${cx} ${cy}) scale(${scale}) translate(${-(left+right)/2} ${-(top+bottom)/2})`);
    group.setAttribute('stroke-width',String(.35/scale));
    for(const d of paths){const path=document.createElementNS(ns,'path');path.setAttribute('d',d);group.append(path);}
    sheet.append(group);
  }
  if (currentResult!==result) return;
  if(sheetUrl) URL.revokeObjectURL(sheetUrl);
  sheetUrl=URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(sheet)],{type:'image/svg+xml'}));
  const img=document.createElement('img'); img.src=sheetUrl; img.alt='Four Solo styles fitted to one landscape A4 sheet';
  img.style.cssText='display:block;max-width:100%;width:760px;background:white;margin:12px 0';
  const link=text('a','Save the A4 comparison SVG'); link.href=sheetUrl; link.download='solo-four-style-a4.svg';
  el('combined').replaceChildren(text('h2','A4 landscape sheet'),img,link);
  el('combined').hidden=false;
}
for(const id of Object.keys(categories)) el('category-'+id).addEventListener('change',updateRequests);
el('language').addEventListener('change',()=>{
  if(!el('words').value.trim()||el('words').value===defaults[previousLanguage]) el('words').value=defaults[el('language').value];
  previousLanguage=el('language').value;
  updateRequests();
});
for(const id of ['words','wordSize','paper','orientation','coverage'])el(id).addEventListener('input',updateRequests);
el('file').addEventListener('change',async()=>{
  if(el('file').files[0]) try { closeCamera(); await setPhoto(el('file').files[0]); } catch(error) { el('status').textContent=error.message; }
});
async function startComparison(chosen=selectedCategories(),styles=fallbackStyles){
  if(running||!sourceData) return;
  if(!chosen.length) { el('status').textContent='Choose at least one category.'; return; }
  const visitorWords=el('words').value.trim().replace(/\s+/g,' ').normalize('NFC');
  if(styles.includes('words')&&(!visitorWords||[...visitorWords].length>20)) {
    el('status').textContent='Enter 1 to 20 characters, including spaces, for Word sketching.';
    el('words').focus(); return;
  }
  const needsAI=chosen.some(c=>c!=='offline'&&styles.some(s=>!readyVariant(c,s)));
  if(needsAI&&!configuredKey&&!el('key').value.trim()){
    el('key').disabled=false;el('key').focus();el('status').textContent='Enter the Gemini key in the private field, then generate. Completed previews are kept.';return;
  }
  const data={image:sourceData, api_key:el('key').value, paper:el('paper').value, orientation:el('orientation').value, coverage:Number(el('coverage').value), categories:chosen, styles, resume_id:savedMatches()?currentResult.batch_id:null, language:el('language').value, words:visitorWords, word_size:el('wordSize').value};
  if(!visitorWords) delete data.words;
  controls(true); el('status').textContent='Starting the comparison…';
  try {
    const task=await api('/api/style-test/start',data); el('key').value=''; data.api_key=''; let job;
    do { await new Promise(resolve=>setTimeout(resolve,1000)); job=await api('/api/style-test/job?id='+encodeURIComponent(task.id)); el('status').textContent=job.message||'Preparing…'; } while(job.state==='preparing');
    if(job.result){sourceMatchesSaved=true;showResults(job.result);if(soloFour)await showA4Sheet(job.result);}
    if(job.state==='error') throw Error(job.error);
    el('status').textContent='Comparison ready. Inspect likeness and pen paths before choosing styles.';
  } catch(error) { el('status').textContent=error.message; }
  finally { data.api_key=''; controls(false);document.querySelectorAll('.generate-style').forEach(button=>button.disabled=false); }
}
el('run').addEventListener('click',()=>startComparison());
el('photoQr').addEventListener('click',()=>startComparison(['offline'],['photo_qr']));
(async()=>{
  try {
    catalog=await api('/api/style-test/catalog'); showCatalog(); showApprovedWordReference(); updateRequests();
    const health=await api('/api/style-test/status');syncKeyStatus(health);
    if(lighterSolo) {
      document.querySelector('h1').textContent='Lighter solo styles';
      document.querySelector('header p').textContent='Clean contour, Light crosshatching, and sparse readable Word sketching from the same saved photo.';
      for(const id of ['hybrid','offline'])el('category-'+id).checked=false;
      el('category-ai').checked=true;
      el('category-ai').closest('[role=group]').hidden=true;
      el('photoQr').parentElement.hidden=true;
    }
    if(soloFour) {
      document.querySelector('h1').textContent='Solo style test';
      document.querySelector('header p').textContent='One line, Crosshatching, Clean contours, and Word sketch on one A4 landscape sheet.';
      for (const id of ['hybrid','offline']) el('category-'+id).checked=false;
      el('category-ai').checked=true;
      el('category-ai').closest('[role=group]').hidden=true;
      el('photoQr').parentElement.hidden=true;
      el('requestCount').textContent='4 Gemini images from one new Solo photo';
      el('soloCamera').hidden=false;
      el('paper').value='A5'; el('orientation').value='portrait'; el('coverage').value='0.7';
      el('paper').closest('.row').hidden=true;
      el('words').value='';
      el('status').textContent='Take a new Solo photo or upload it to begin.';
      el('openCamera').addEventListener('click',async()=>{
        try{closeCamera();cameraStream=await navigator.mediaDevices.getUserMedia({video:true,audio:false});
            el('video').srcObject=cameraStream;el('video').hidden=false;el('capture').hidden=false;
        }catch(error){el('status').textContent='Camera unavailable. Use the file picker to upload your new photo.';}
      });
      el('capture').addEventListener('click',async()=>{
        const video=el('video');if(!video.videoWidth)return;
        const canvas=document.createElement('canvas');canvas.width=video.videoWidth;canvas.height=video.videoHeight;
        canvas.getContext('2d').drawImage(video,0,0);closeCamera();
        const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',.92));
        if(blob) await setPhoto(blob);
      });
      window.addEventListener('pagehide',closeCamera);
      return;
    }
    const latest=await api('/api/style-test/latest');
    if(latest.result) {
      const result=latest.result, options=result.layout;
      el('paper').value=options.paper; el('orientation').value=options.orientation; el('coverage').value=String(options.coverage);
      if(result.text_options) { el('language').value=result.text_options.language; el('words').value=result.text_options.words; el('wordSize').value=result.text_options.word_size||'Standard'; previousLanguage=result.text_options.language; }
      const response=await fetch(result.source_url); if(!response.ok) throw Error('Could not load saved source photo.');
      await setPhoto(await response.blob());sourceMatchesSaved=true;showResults(result);el('status').textContent='Saved comparison restored. Generate the missing AI styles individually or complete all selected groups.';
    } else {
      const response=await fetch('/api/sample-photo'); if(!response.ok) throw Error('Upload the reference photo to begin.');
      await setPhoto(await response.blob());
    }
  } catch(error) { el('status').textContent=error.message; }
})();
