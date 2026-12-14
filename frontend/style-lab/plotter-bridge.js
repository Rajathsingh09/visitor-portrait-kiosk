// Local-only bridge. Image styling remains the supplied reference's canvas code.
let penJob=null,deviceReady=false,preparingPen=false;
const penMessage=text=>$('#plotMessage').textContent=text;
const durationText=seconds=>`${Math.floor(seconds/60)} min ${Math.round(seconds%60)} sec`;
const plotSnapshot=()=>JSON.stringify({style:state.styleId,params:P[state.styleId],aspect:state.aspect,zoom:state.zoom,x:state.posX,y:state.posY,detail:state.detail,contrast:state.contrast,brightness:state.brightness,texts:state.texts,mode});
async function localApi(path,data){
  const response=await fetch(path,{method:data?'POST':'GET',headers:data?{'Content-Type':'application/json'}:{},body:data?JSON.stringify(data):undefined});
  const result=await response.json();if(!response.ok)throw Error(result.error||'The local request failed.');return result;
}
async function refreshPlotter(){
  try{const d=await localApi('/api/status');deviceReady=d.devices.length>0;
    $('#plotterStatus').textContent=`Local processing · No AI calls · ₹0 API cost · ${deviceReady?'NextDraw '+d.devices.join(', '):'Plotter disconnected — previews and SVG export work'}`;
    $('#drawPen').disabled=!deviceReady||!penJob||d.drawing;
    $('#bPlot').disabled=mode==='none'||preparingPen||d.drawing||!['ascii','words'].includes(state.styleId);
  }catch(e){$('#plotterStatus').textContent=e.message;$('#drawPen').disabled=true;}
}
async function preparePen(){
  if(preparingPen||mode==='none')return;
  if(!['ascii','words'].includes(state.styleId)){status('Plotter export supports ASCII and Word portrait. Other styles can be saved as images.',true);return;}
  if(mode==='live')$('#bFreeze').click();
  preparingPen=true;$('#bPlot').disabled=true;penJob=null;
  const snapshot=plotSnapshot(),st=styleById(state.styleId),params={...P[st.id]};
  try{
    await document.fonts.ready;
    const analysis=analyse(1280),canvas=document.createElement('canvas');canvas.width=W*2;canvas.height=H*2;
    const context=canvas.getContext('2d');
    // Preserve positive photo tones when moving from a bright-ink screen effect
    // to a dark pen on light paper. No page-sized filled background is plotted.
    const luminance=color=>{const rgb=hex2rgb(color);return .299*rgb[0]+.587*rgb[1]+.114*rgb[2];};
    if(luminance(params.ink)>luminance(params.bg))params.invert=!params.invert;
    params.bg='#ffffff';params.ink='#111111';
    st.render(context,canvas.width,canvas.height,analysis,params);
    const colors=state.texts.map(t=>t.color);try{state.texts.forEach(t=>t.color='#111111');drawTexts(context,canvas.width,canvas.height,false);}finally{state.texts.forEach((t,i)=>t.color=colors[i]);}
    const image=canvas.toDataURL('image/png'),source=ac.toDataURL('image/png');canvas.width=canvas.height=0;
    status('Tracing the exact local lettering and estimating pen travel…');
    const task=await localApi('/api/prepare',{image,source,style:st.id,parameters:{...params,photo:{contrast:state.contrast,detail:state.detail,brightness:state.brightness}}});
    let job;
    do{await new Promise(resolve=>setTimeout(resolve,500));job=await localApi('/api/job?id='+encodeURIComponent(task.id));}while(job.state==='preparing');
    if(job.state==='error')throw Error(job.error);
    if(plotSnapshot()!==snapshot)throw Error('Settings changed during preparation. Prepare again to use the new settings.');
    penJob={...job.result,taskId:task.id};
    $('#penPreview').src=penJob.preview_url;$('#svgDownload').href=penJob.svg_url;
    $('#plotFacts').textContent=`${durationText(penJob.seconds)} estimated · ${penJob.pen_lifts.toLocaleString()} pen strokes · ${penJob.height_mm} mm high · ₹0 API cost`;
    penMessage('Inspect this pen-stroke preview before drawing. There is no two-minute cap for lettering.');
    $('#plotReview').showModal();status('Pen preview ready. The photo was processed locally.');await refreshPlotter();
  }catch(e){status(e.message,true);}finally{preparingPen=false;await refreshPlotter();}
}
$('#bPlot').addEventListener('click',preparePen);
$('#closePlot').addEventListener('click',()=>$('#plotReview').close());
$('#drawPen').addEventListener('click',async()=>{
  if(!penJob||!deviceReady)return;
  if(!confirm(`Is fresh paper secured, the pen at its tested height, and the drawing area clear?\nEstimated time: ${durationText(penJob.seconds)}.\nClick OK to draw the displayed pen preview.`))return;
  try{
    $('#drawPen').disabled=true;$('#closePlot').disabled=true;penMessage('Connecting to NextDraw…');
    await localApi('/api/draw',{id:penJob.taskId,confirmed:true});
    let job;do{await new Promise(resolve=>setTimeout(resolve,700));job=await localApi('/api/job?id='+penJob.taskId);penMessage('Drawing. Use the hardware pause button to pause the arm.');}while(job.state==='drawing');
    if(job.state==='error')throw Error(job.error);
    penMessage(`Finished in ${durationText(job.actual_seconds)}. Replace the sheet before the next drawing.`);
  }catch(e){penMessage(e.message);}finally{$('#closePlot').disabled=false;penJob=null;await refreshPlotter();}
});
async function initLocalStudio(){
  await refreshPlotter();setInterval(refreshPlotter,3000);
  try{const response=await fetch('/api/sample-photo');if(!response.ok)return;const blob=await response.blob();
    state.styleId='words';selectStyle('words');loadFile(new File([blob],'saved-photo.png',{type:'image/png'}));
  }catch(e){status('Upload a photo or start the camera to begin.');}
}
