/* Local canvas. A document belongs to a chat. Git access is never implicit. */
(() => {
 'use strict';
 const formats=[['markdown','Markdown'],['code','Code'],['html','HTML'],['diagram','Flowchart'],['svg','SVG diagram'],['csv','Spreadsheet'],['slides','Presentation']];
 const ext={markdown:'.md',code:'.txt',html:'.html',diagram:'.txt',svg:'.svg',csv:'.csv',slides:'.pptx',photo:'.png'};
 const line=(...kids)=>box('canvas-line',...kids);
 const guard=fn=>async(...args)=>{try{await fn(...args)}catch(e){notify(e.message)}};
 const btn=(name,fn,cl='')=>button(name,guard(fn),cl);
 const savedDrafts=new Map();
 let active=null;

 function openView(title){
  active?.dispose?.();
  const cid=chat.id,body=box('canvas-body');
  const back=action('x','Back to files',()=>{active?.dispose?.();active=null;repaintPanel(true)});
  const node=box('local-canvas',box('canvas-heading',el('strong','',title),back),body);
  const view=active={cid,node,body,leaf:chat.leaf};
  openInfo('resources');
  return view
 }
 function resources(root){
  if(!chat?.id){active=null;return}
  if(active?.cid!==chat.id||active?.leaf!==chat.leaf){active?.dispose?.();active=null}
  if(active){root.append(active.node);return}
  const group=box('canvas-launch',panelRow('Canvas','write',()=>library()));
  if(images().length)group.append(panelRow('Compare images','image',()=>compare()));
  if(S.desktop)group.append(panelRow('Code workspace','code',()=>workspace()));
  root.append(group)
 }
 function actions(row,message){
  if(message.role!=='assistant'||!message.content?.trim())return;
  row.append(action('write','Open in canvas',()=>{
   const title=compactText(chat.title).slice(0,95)||'Draft';
   const blocks=[...message.content.matchAll(/^\x60\x60\x60([^\n]*)\n([\s\S]*?)^\x60\x60\x60[ \t]*$/gm)];
   const choices=blocks.map((m,i)=>{
    const lang=m[1].trim().toLowerCase();
    const format=({__proto__:null,md:'markdown',markdown:'markdown',html:'html',svg:'svg',csv:'csv',slides:'slides',mermaid:'diagram',flowchart:'diagram'})[lang]||'code';
    return {title:title+' · '+(lang.slice(0,12)||'Code')+' '+(i+1),format,content:m[2]}
   });
   choices.push({title,format:'markdown',content:message.content});
   if(choices.length===1&&!savedDrafts.has(chat.id))editor(choices[0]);
   else library(choices)
  }))
 }
 async function library(choices=[]){
  const {body,cid}=openView('Canvas');
  const saved=savedDrafts.get(cid);
  if(saved)body.append(btn('Resume unsaved changes',()=>editor(saved.record,saved.head),'primary'));
  const load=(record,head)=>{
   if(saved){
    const confirm=box('canvas-confirm',p('Discard your unsaved changes?'));
    confirm.append(line(btn('Keep editing',()=>editor(saved.record,saved.head)),
     btn('Discard changes',()=>{savedDrafts.delete(cid);editor(record,head)},'danger')));
    body.querySelector('.canvas-confirm')?.remove();body.prepend(confirm);confirm.scrollIntoView({block:'nearest'});
   }else editor(record,head)
  };
  if(choices.length){
   body.append(infoHeading('From reply'));
   for(const [i,record] of choices.entries()){
    body.append(panelRow(i===choices.length-1?'Entire reply':record.title,'file',()=>load(record)))
   }
  }
  body.append(btn('New document',()=>load({title:'Untitled',format:'markdown',content:''})));
  if(images().length){
   const files=images(),asset=select(files.map((f,i)=>[i,f.label]),files.length-1);
   body.append(infoHeading('Image editor'),line(asset,btn('Adjust image',()=>{
    const a=files[+asset.value];
    load({title:a.name.slice(0,110)+' edit',format:'photo',content:JSON.stringify({asset:a.id})})
   })))
  }
  try{
   const {documents}=await post('canvas',{id:cid,action:'list'});
   body.append(infoHeading('Saved in this chat',documents.length));
   if(!documents.length)body.append(small('Open a reply here or start a document. Save versions to compare changes later.'));
   for(const d of documents){
    const b=panelRow(d.title,'file',guard(async()=>{
     const record=await post('canvas',{id:cid,action:'read',doc:d.doc,rev:d.rev});
     if(body.isConnected&&chat?.id===cid)load(record,record)
    }));
    b.append(small('v'+d.rev+' · '+date(d.created)));body.append(b)
   }
  }catch(e){body.append(el('p','warning',e.message))}
 }
 function diffView(text){
  const out=el('pre','canvas-diff');
  if(!text){out.textContent='No text changes.';return out}
  if(text.split('\n').length>2500){out.textContent=text;return out}
  for(const s of text.split('\n')){
   out.append(el('span',s.startsWith('+')?'added':s.startsWith('-')?'removed':s.startsWith('@@')?'range':'',s+'\n'))
  }
  return out
 }
 function editor(record,head=null){
  const view=openView('Canvas'),{body,cid}=view;
  const photo=record.format==='photo';
  const title=input(record.title,'Title'),format=select(photo?[['photo','Image']]:formats,record.format);
  format.disabled=photo;
  title.maxLength=120;title.setAttribute('aria-label','Title');format.setAttribute('aria-label','Document format');
  const source=input(record.content,'Write here…',15),output=box('canvas-preview'),state=small('');
  source.spellcheck=false;source.className='canvas-source';source.setAttribute('aria-label','Document content');
  state.setAttribute('role','status');
  const versions=select([],''),history=line(versions);
  versions.setAttribute('aria-label','Compare with version');
  let saving=false,show=0,auto,stop,photoPreview,annotation;
  const extra=box('canvas-line'),tools=box('canvas-line'),adjust=box('canvas-adjust');
  const endPreview=()=>{stop?.();stop=null};
  view.dispose=()=>{
   endPreview();clearTimeout(photoPreview);
   if(auto&&savedDrafts.has(cid)&&title.value.trim())guard(()=>persist())()
  };
  function schedule(){
   clearTimeout(auto);
   auto=setTimeout(guard(async()=>{
    auto=null;
    if(active!==view||chat?.id!==cid||!savedDrafts.has(cid))return;
    if(saving)return schedule();
    if(title.value.trim())await persist()
   }),950)
  }
  function update(){
   show++;changed();schedule()
  }
  const fields=()=>({title:title.value.trim(),format:format.value,content:source.value});
  const api=(action,data={})=>post('canvas',{id:cid,action,...data});
  const edit=()=>{
   endPreview();++show;source.hidden=photo;output.hidden=!photo;
   if(photo)photoTools();else source.focus()
  };
  const changed=()=>{
   const now=fields(),dirty=!head||Object.keys(now).some(k=>now[k]!==head[k]);
   if(dirty)savedDrafts.set(cid,{head,record:now});else savedDrafts.delete(cid);
   state.textContent=dirty?'Unsaved':'Saved · v'+head.rev;
   save.disabled=saving||!dirty;
   reviewPatch.hidden=!S.desktop||!/^diff --git |^--- [^\n]+\n\+\+\+ /m.test(source.value);
   download.hidden=dirty;extra.hidden=dirty;
   runLive.hidden=!S.desktop||format.value!=='html';
   tools.hidden=format.value!=='markdown'||source.hidden;
   attach.disabled=dirty&&['photo','slides'].includes(format.value);
   source.classList.toggle('code',format.value!=='markdown');
   source.placeholder=({diagram:'Start -> Check -> Finish',csv:'Price,Tax,Total\n100,20,=A2+B2',slides:'# First slide\nSlide text\n# Next slide\nSlide text'})[format.value]||'Write here…';
   source.dir=format.value==='markdown'?'auto':'ltr'
  };
  const refresh=()=>{
   history.hidden=!head;
   if(head){
    versions.replaceChildren();
    for(let i=head.rev;i>=1;i--)versions.append(new Option('v'+i+(i===head.rev?' (latest)':''),i));
    versions.value=String(Math.max(1,head.rev-1));
    download.href='/file?'+new URLSearchParams({kind:'canvas',id:cid,doc:head.doc,rev:head.rev});
    extra.replaceChildren();
    for(const as of ({markdown:['docx','pdf'],csv:['xlsx']})[head.format]||[]){
     const link=el('a','canvas-download',as.toUpperCase());link.href=download.href+'&as='+as;extra.append(link)
    }
   }
   changed()
  };
  async function persist(copy=false){
   if(saving||active!==view||cid!==chat?.id)return;
   saving=true;save.disabled=true;clearTimeout(auto);auto=null;
   const prior=savedDrafts.get(cid);
   try{
    head=await api('save',{...fields(),...(copy?{}:{doc:head?.doc,rev:head?.rev})});
    if(active===view&&chat?.id===cid)refresh();
    else if(prior&&prior===savedDrafts.get(cid))savedDrafts.delete(cid)
   }finally{saving=false;if(active===view&&chat?.id===cid)changed()}
  }
  async function display(diff=false){
   endPreview();const n=++show,data=fields();
   const result=await api(diff?'diff':'preview',{...data,doc:head?.doc,rev:+versions.value});
   if(n!==show||active!==view)return;
   source.hidden=true;output.hidden=false;
   tools.hidden=true;
   if(diff)output.replaceChildren(diffView(result.diff));
   else if(result.rows)grid(result);
   else if(result.slides)deck(result.slides);
   else if(result.photo){
    const img=el('img');img.alt='Image preview';img.src='data:image/png;base64,'+result.photo;output.replaceChildren(annotation?annotation(img):img)
   }
   else{
    // HTML and markdown are rebuilt from an inert tag allowlist on the local server.
    output.innerHTML=result.html;
    if(['html','svg'].includes(data.format))output.prepend(small('Static preview · scripts, styles and external resources disabled. Export saves the original source.'))
   }
  }
  function grid({rows,values}){
   const table=el('table'),columns=Math.max(1,...rows.map(row=>row.length));
   const col=j=>(j>=26?String.fromCharCode(64+Math.floor(j/26)):'')+String.fromCharCode(65+j%26);
   const titles=el('tr');titles.append(el('th'));
   for(let j=0;j<columns;j++)titles.append(el('th','',col(j)));
   table.append(titles);
   const selected=small('Select a cell to edit its formula or value.'),formula=input('','Value or =SUM(A1:A5)');
   let position;
   const refreshGrid=()=>{
    source.value=rows.map(row=>row.map(v=>/[,"\r\n]/.test(v)?'"'+v.replaceAll('"','""')+'"':v).join(',')).join('\n');
    update();return display()
   };
   const apply=btn('Set cell',()=>{
    if(!position)throw Error('Choose a cell first.');
    const [i,j]=position;
    while(rows[i].length<=j)rows[i].push('');
    rows[i][j]=formula.value;
    return refreshGrid()
   });
   formula.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();apply.click()}};
   for(const [i,row] of values.entries()){
    const tr=el('tr');tr.append(el('th','',String(i+1)));
    for(let j=0;j<columns;j++){
     const td=el('td','canvas-cell',row[j]||''),label=col(j)+(i+1);
     td.title=label+' · '+(rows[i][j]||'');td.tabIndex=0;
     td.onclick=()=>{position=[i,j];formula.value=rows[i][j]||'';selected.textContent=label;formula.focus();formula.select()};
     td.onkeydown=e=>{if(e.key==='Enter')td.click()};tr.append(td)
    }
    table.append(tr)
   }
   output.replaceChildren(line(selected,formula,apply),line(
    btn('Add row',()=>{rows.push(Array(columns).fill(''));if(columns===1)rows.at(-1)[0]=' ';return refreshGrid()}),
    btn('Add column',()=>{if(!rows.length)rows.push(['']);for(const row of rows)while(row.length<=columns)row.push('');return refreshGrid()})),
    small('Reference cells by name. Use + − * /, SUM, AVERAGE, COUNT, MIN and MAX. XLSX exports calculated values.'),table)
  }
  function deck(slides){
   let i=0;
   const page=box('canvas-slide'),number=small('');
   const turn=n=>{
    i=Math.max(0,Math.min(slides.length-1,n));number.textContent=slides.length?(i+1)+' / '+slides.length:'';
    const slide=slides[i]||{heading:'Start each slide with # Title',lines:[]};
    page.replaceChildren(el('h2','',slide.heading),...slide.lines.map(v=>p(v)))
   };
   output.replaceChildren(page,line(btn('Previous',()=>turn(i-1)),number,btn('Next',()=>turn(i+1)),
    btn('Add slide',()=>{source.value+=(source.value?'\n\n':'')+'# Slide '+(slides.length+1)+'\n';edit();source.selectionStart=source.selectionEnd=source.value.length;update()})));
   turn(0)
  }
  function photoTools(){
   const recipe=JSON.parse(source.value);
   function paint(){
    source.value=JSON.stringify(recipe);update();
    clearTimeout(photoPreview);photoPreview=setTimeout(guard(()=>display()),200)
   }
   const mark=select([['off','View'],['ink','Draw'],['box','Outline'],['cover','Black box']],'off');
   mark.setAttribute('aria-label','Image annotation');
   annotation=img=>{
    const overlay=el('canvas'),layer=box('canvas-photo',img,overlay);
    let points;
    const mode=()=>{overlay.hidden=mark.value==='off'};
    mark.onchange=mode;mode();
    const point=e=>{
     const r=overlay.getBoundingClientRect();
     const fixed=x=>Math.round(10000*Math.max(0,Math.min(1,x)));
     return [fixed((e.clientX-r.left)/r.width),fixed((e.clientY-r.top)/r.height)]
    };
    overlay.onpointerdown=e=>{
     if(e.button!==0||points)return;
     if((recipe.annotations?.length||0)>=60){notify('Up to 60 annotations. Undo a mark first.');return}
     overlay.setPointerCapture(e.pointerId);
     overlay.width=overlay.clientWidth;overlay.height=overlay.clientHeight;
     points=[point(e)]
    };
    overlay.onpointermove=e=>{
     if(!points)return;
     if(points.length>=127)points.pop();points.push(point(e));
     const ctx=overlay.getContext('2d'),[w,h]=[overlay.width/10000,overlay.height/10000];
     ctx.clearRect(0,0,overlay.width,overlay.height);ctx.beginPath();
     ctx.strokeStyle='#ff5039';ctx.lineWidth=3;
     if(mark.value==='ink'){
      for(const [x,y] of points)ctx.lineTo(w*x,h*y);
      ctx.stroke()
     }else{
      const [x,y]=points[0],[u,v]=points.at(-1);
      ctx.rect(w*x,h*y,w*(u-x),h*(v-y));
      if(mark.value==='cover')ctx.fill();else ctx.stroke()
     }
    };
    overlay.onpointercancel=()=>{points=null;overlay.width=overlay.width};
    overlay.onpointerup=e=>{
     if(!points)return;
     points.push(point(e));(recipe.annotations??=[]).push({tool:mark.value,points});
     points=null;paint()
    };
    return layer
   };
   adjust.replaceChildren(line(btn('Rotate 90°',()=>{recipe.turns=((recipe.turns||0)+1)%4;paint()}),
    btn('Mirror',()=>{recipe.mirror=recipe.mirror?0:1;paint()}),
    btn('Reset',()=>{source.value=JSON.stringify({asset:recipe.asset});update();photoTools()})),
    line(mark,btn('Undo mark',()=>{recipe.annotations?.pop();paint()})),
    small('Marks stay in the same position on the canvas. Crop and rotate before drawing. The original remains in chat.'));
   for(const key of ['brightness','contrast','saturation','left','top','right','bottom']){
    const crop=['left','top','right','bottom'].includes(key);
    const value=el('input'),label=small('');value.type='range';value.min=0;value.max=crop?95:200;
    value.value=recipe[key]??(crop?0:100);
    const name=(crop?'Crop ':'')+key;
    value.setAttribute('aria-label',name);
    const caption=()=>{label.textContent=name+' · '+value.value+'%'};caption();
    value.oninput=()=>{recipe[key]=+value.value;caption();paint()};
    adjust.append(box('canvas-control',label,value))
   }
   guard(()=>display())()
  }
  for(const [name,before,after] of [['Heading','## ',''],['Bold','**','**'],['Italic','*','*'],['List','- ',''],['Quote','> ','']]){
   tools.append(btn(name,()=>{
    const a=source.selectionStart,b=source.selectionEnd;
    source.setRangeText(before+source.value.slice(a,b)+after,a,b);
    source.focus();source.setSelectionRange(a+before.length,b+before.length);update()
   }))
  }
  const runLive=btn('Run offline',async()=>{
   endPreview();const n=++show;
   const first=await api('live',{content:source.value});
   let closed=false,timer,busy=false;
   const finish=()=>{if(closed)return;closed=true;clearTimeout(timer);api('live',{session:first.session,close:true}).catch(()=>{})};
   if(n!==show||active!==view)return finish();
   stop=finish;
   const img=el('img','canvas-live'),value=input('','Type in selected field');
   img.alt='Interactive offline HTML preview';img.src='data:image/jpeg;base64,'+first.frame;
   const tick=guard(async(event={})=>{
    if(closed||busy)return;
    if(active!==view||!body.isConnected||n!==show)return finish();
    busy=true;clearTimeout(timer);
    try{
     const result=await api('live',{session:first.session,event});
     if(result.frame&&!closed)img.src='data:image/jpeg;base64,'+result.frame;
     if(!closed)timer=setTimeout(()=>tick(),450)
    }catch(e){finish();throw e}finally{busy=false}
   });
   img.onclick=e=>{const r=img.getBoundingClientRect();tick({x:Math.floor(900*(e.clientX-r.left)/r.width),y:Math.floor(600*(e.clientY-r.top)/r.height)})};
   img.onwheel=e=>{e.preventDefault();tick({scroll:Math.sign(e.deltaY)*180})};
   source.hidden=true;output.hidden=false;
   output.replaceChildren(small('Private WebKit preview · offline · click to interact'),img,
    line(value,btn('Set text',()=>tick({text:value.value})),btn('Stop',edit)));
   timer=setTimeout(()=>tick(),450)
  });
  const reviewPatch=btn('Review as Git patch',()=>workspace(source.value));
  const save=btn('Save version',()=>persist(),'primary');
  const download=el('a','canvas-download','Export');
  const preview=btn('Preview',()=>display()),attach=btn('Attach to chat',async()=>{
   let name=title.value.trim()||'Canvas';
   if(!/\.[\w]{1,12}$/.test(name))name+=ext[format.value];
   let content=source.value,mime='text/plain';
   if(photo||format.value==='slides'){
    const response=await fetch(download.href);
    if(!response.ok)throw Error('Could not export this version.');
    content=await response.blob();name=title.value.replace(/\.[\w]{1,12}$/,'')+ext[format.value];
    mime=photo?'image/png':'application/vnd.openxmlformats-officedocument.presentationml.presentation'
   }
   await upload([new File([content],name.replace(/[\\/]/g,'-'),{type:mime})]);
   if(panelCoversChat())closeInfo(false)
  });
  const restore=btn('Load version',async()=>{
   const n=++show;
   const item=await api('read',{doc:head.doc,rev:+versions.value});
   if(n!==show||active!==view)return;
   if(savedDrafts.has(cid))throw Error('Save your current edits first or reopen this document.');
   title.value=item.title;format.value=item.format;source.value=item.content;changed();edit()
  });
  history.append(btn('Compare',()=>display(true)),restore);
  source.oninput=update;title.oninput=()=>{changed();schedule()};
  format.onchange=()=>{edit();update()};
  source.onkeydown=e=>{
   if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){e.preventDefault();if(!save.disabled)save.click()}
  };
  body.append(line(btn('Documents',()=>library()),state),line(title,format),
   line(btn('Edit',()=>{edit();changed()}),preview,runLive,btn('Copy',()=>copyText(source.value)),attach),tools,source,output,adjust,
   line(save,btn('Save a copy',()=>persist(true)),download,extra),history);
  if(S.desktop)body.append(reviewPatch);
  refresh();edit();if(photo&&!head)schedule()
 }
 function images(){
  return (chat?.messages||[]).flatMap(m=>(m.attachments||[]).filter(a=>a.available&&isImage(a))
   .map(a=>({...a,label:(m.role==='assistant'?'Output':'Input')+' · '+a.name})))
 }
 function compare(files=images(),all=false){
  const {body,cid}=openView('Compare images');
  if(!all)body.append(btn('Include other branches',async()=>{
   const result=await post('canvas',{id:cid,action:'images'});
   if(body.isConnected&&chat?.id===cid)compare(result.images.map(f=>({...f,label:f.name+' · '+f.message.slice(0,8)})),true)
  }));
  else body.append(btn('Current branch only',()=>compare()));
  if(files.length<2){body.append(small('Choose a chat with at least two images or include other branches.'));return}
  const options=files.map((f,i)=>[i,(i+1)+' · '+f.label]);
  const a=select(options,files.length-2),b=select(options,files.length-1);
  const first=el('img'),last=el('img'),split=el('input'),divider=el('div','canvas-divider');
  const pair=box('canvas-compare',first,last,divider);
  split.type='range';split.min='0';split.max='100';split.value='50';split.setAttribute('aria-label','Image divider');
  const move=()=>{last.style.clipPath='inset(0 0 0 '+split.value+'%)';divider.style.left=split.value+'%'};
  const refresh=()=>{
   for(const [node,choice] of [[first,a],[last,b]]){
    const file=files[+choice.value];node.src=fileURL(file,'attachment',true);node.alt=file.name
   }
   move()
  };
  a.onchange=b.onchange=refresh;split.oninput=move;
  const open=pick=>()=>previewImage(chatFile(files[+pick.value]));
  const use=pick=>()=>{
   if(addFile(chatFile(files[+pick.value]))){closeInfo(false);draft.focus()}
  };
  body.append(field('Left',a),field('Right',b),pair,split,
   line(btn('Use left in chat',use(a)),btn('Use right in chat',use(b))),
   line(btn('Open left',open(a)),btn('Open right',open(b)),btn('Swap',()=>{[a.value,b.value]=[b.value,a.value];refresh()})));
  refresh()
 }

 // The same one-use review mechanism as desktop commands, anchored to the active chat.
 async function authorize(view,request){
  if(manualReview||job||permissionReview||modal.open)throw Error('Finish the current task before reviewing another action.');
  const guard=manualReview={},branch=detailCounter;
  const data={...request,id:view.cid,inlineReview:true};
  const current=()=>manualReview===guard&&active===view&&branch===detailCounter&&chat?.id===view.cid&&!modal.open&&!job;
  let closed=false;
  try{
   const first=await post('canvas',data);
   if(!current())return;
   if(!first.permission)return first;
   const prompt=first.permission,expires=prompt.expires*1000;
   if(!prompt.token||!Number.isFinite(expires)||expires<=Date.now())throw Error('Review expired.');
   closed=panelCoversChat();
   if(closed)closeInfo(false);
   const allow=await new Promise(resolve=>{
    const card=permissionCard(prompt,finish);
    const timer=setTimeout(()=>finish(null),Math.min(120000,expires-Date.now()));
    function finish(ok){
     if(!guard.finish)return;
     const valid=card.node.isConnected&&current()&&expires>Date.now();
     clearTimeout(timer);guard.finish=null;card.node.remove();
     resolve(valid?ok:null)
    }
    guard.finish=finish;
    $('approvals').append(card.node);updateSend();
    card.node.querySelector('button').focus({preventScroll:true});
    card.node.scrollIntoView({block:'nearest'})
   });
   if(allow===null||!current())return;
   const result=await post('canvas',{...data,permissionToken:prompt.token,allow});
   if(result.permission||result.denied)return;
   return result
  }finally{
   if(closed&&current())openInfo('resources');
   if(manualReview===guard){manualReview=null;updateSend()}
  }
 }
 const roots=new Map();
 function workspace(proposal=''){
  const view=openView('Code workspace'),{body,cid}=view;
  const path=input(roots.get(cid)||'','Absolute repository path'),status=small(''),changes=box('canvas-changes');
  const output=el('pre','canvas-result'),script=input('','Test or shell command',2);
  const name=input('','New branch name'),patch=input(proposal,'Paste a unified Git diff',7);
  script.className=patch.className='canvas-source';script.spellcheck=patch.spellcheck=false;
  status.setAttribute('role','status');output.hidden=true;
  const report=text=>{output.hidden=!text;output.textContent=text};
  const explorer=box('canvas-explorer'),branches=box('canvas-branches'),testList=box('canvas-line');
  const terminal=box('canvas-terminal'),watch=btn('Watch changes',()=>toggleWatch());
  watch.hidden=true;
  let stopTerminal,watchTimer,lastChanges;
  function reset(){
   stopTerminal?.();stopTerminal=null;
   clearInterval(watchTimer);watchTimer=null;watch.hidden=true;watch.textContent='Watch changes';
   for(const node of [explorer,branches,testList,terminal,changes])node.replaceChildren();
   lastChanges=null;report('');status.textContent=''
  }
  path.oninput=reset;view.dispose=reset;
  function toggleWatch(){
   if(watchTimer){clearInterval(watchTimer);watchTimer=null;watch.textContent='Watch changes';return}
   watch.textContent='Stop watching';
   const root=path.value.trim();
   let checking=false;
   watchTimer=setInterval(async()=>{
    if(!body.isConnected||active!==view||chat?.id!==cid||root!==path.value.trim())return toggleWatch();
    if(checking||pending||manualReview||job||changes.contains(document.activeElement)||changes.querySelector('details[open]'))return;
    checking=true;
    try{
     const result=await post('canvas',{id:cid,action:'changes',path:root,watch:true,inlineReview:true});
     if(!watchTimer||active!==view||root!==path.value.trim()||pending)return;
     if(result.mode!=='full')throw Error('Live refresh stopped. Check desktop permissions.');
     if(!changes.querySelector('details[open]'))showChanges(result)
    }catch(e){if(watchTimer)toggleWatch();status.textContent=e.message}
    finally{checking=false}
   },3500)
  }
  function showTree(info){
   explorer.replaceChildren(line(btn('Repository root',()=>run('tree',{relative:'.'})),btn('Parent',()=>run('tree',{relative:info.parent}))));
   const list=box('canvas-files');
   for(const entry of info.entries){
    list.append(btn((entry.directory?'▸ ':'')+entry.name,()=>run(entry.directory?'tree':'file',{relative:entry.path})))
   }
   explorer.append(list)
  }
  function showFile(info){
   const code=input(info.content,'File content',14),comparison=box('canvas-file-diff');
   code.className='canvas-source code';code.spellcheck=false;code.oninput=()=>comparison.replaceChildren();
   explorer.replaceChildren(line(btn('Back to files',()=>run('tree',{relative:info.path.split('/').slice(0,-1).join('/')||'.'})),small(info.path)),code,
    line(btn('Compare with disk',()=>run('fileDiff',{relative:info.path,content:code.value})),
     btn('Save in Canvas',async()=>{
      await post('canvas',{id:cid,action:'save',title:info.name.slice(0,120),format:'code',content:code.value});
      status.textContent='Saved a copy in Canvas'
     })),comparison)
  }
  function showComparison(info){
   const out=explorer.querySelector('.canvas-file-diff');
   if(out){
    out.replaceChildren(diffView(info.patch));
    if(info.patch)out.append(btn('Review and apply',()=>run('apply',{patch:info.patch}),'primary'))
   }
  }
  function showTerminal(root,key){
   const log=el('pre','canvas-result'),command=input('','Enter a command'),history=[];
   let index=0,ended=false,timer;
   const send=data=>post('canvas',{id:cid,action:'terminal',inlineReview:true,path:root,session:key,...data});
   const stop=stopTerminal=()=>{
    if(ended)return;
    ended=true;clearTimeout(timer);send({close:true}).catch(()=>{});
    command.disabled=true;log.append(document.createTextNode('\n[terminal closed]'))
   };
   let queue=Promise.resolve();
   function tick(text=''){
    queue=queue.then(async()=>{
     if(ended)return;
     if(!body.isConnected||active!==view||chat?.id!==cid||path.value.trim()!==root)return stop();
     clearTimeout(timer);
     const result=await send({text});
     if(result.output&&!ended){
      log.textContent=(log.textContent+result.output).slice(-65536);
      log.scrollTop=log.scrollHeight
     }
     if(result.ended)stop();
     if(!ended)timer=setTimeout(()=>tick(),400)
    }).catch(e=>{status.textContent=e.message;stop()})
   }
   function enter(){
    if(ended)return;
    if(command.value){history.push(command.value);index=history.length}
    tick(command.value+'\n');command.value='';command.focus()
   }
   command.onkeydown=e=>{
    if(e.isComposing)return;
    if(e.key==='Enter'){e.preventDefault();enter()}
    else if(e.key==='ArrowUp'||e.key==='ArrowDown'){
     e.preventDefault();index=Math.min(history.length,Math.max(0,index+(e.key==='ArrowUp'?-1:1)));command.value=history[index]||''
    }else if(e.ctrlKey&&e.key==='c'&&command.selectionStart===command.selectionEnd){e.preventDefault();tick('\x03')}
   };
   terminal.replaceChildren(infoHeading('Terminal'),small('Local shell · full access · plain text. Avoid typing passwords here.'),log,
    line(command,btn('Send',enter),btn('Ctrl+C',()=>tick('\x03')),btn('Close terminal',stop)));
   command.focus();tick()
  }
  async function openPlan(){
   const planTitle='Implementation plan';
   const list=await post('canvas',{id:cid,action:'list'});
   const previous=list.documents.find(d=>d.title===planTitle&&d.format==='markdown');
   let saved=previous?await post('canvas',{id:cid,action:'read',doc:previous.doc,rev:previous.rev}):null;
   const text=input(saved?.content||'','Goals, changes, tests and remaining checks',6),state=small('Saved in this chat as a Canvas document.');
   let timer,saving=false;
   const store=async()=>{
    clearTimeout(timer);
    if(saving||saved?.content===text.value)return;
    saving=true;
    try{
     saved=await post('canvas',{id:cid,action:'save',title:planTitle,format:'markdown',content:text.value,doc:saved?.doc,rev:saved?.rev});
     if(saved.content===text.value)state.textContent='Saved · v'+saved.rev;
     else text.oninput()
    }finally{saving=false}
   };
   text.oninput=()=>{clearTimeout(timer);state.textContent='Saving…';timer=setTimeout(guard(store),850)};
   plan.replaceChildren(el('summary','','Implementation plan'),text,line(btn('Save plan',store),state));plan.open=true;text.focus()
  }
  const plan=el('details');plan.append(el('summary','','Implementation plan'),btn('Open saved plan',openPlan));
  function feedback(diff){
   const note=input('','Leave feedback on this change…',2);
   const actions=line(btn('Add to prompt',async e=>{
    if(!note.value.trim())throw Error('Write a comment first.');
    if(chat?.id!==cid||voicePending||recorder)throw Error('Finish the current task first.');
    if(mediaSelected()||!canAttach(1))return;
    const comment=note.value.trim(),key=composerKey,button=e.currentTarget;
    const filename='change-'+(files.length+1)+'.txt';
    const text='Review '+filename+' locally. Do not search the web.\n'+comment;
    if(text.length+draft.value.length>15998)throw Error('Shorten this comment first.');
    // Keep code outside the search prompt, even if the draft already requests research.
    button.disabled=note.disabled=true;
    const previous=files.length;
    try{
     await upload([new File([diff],filename,{type:'text/plain'})]);
    }finally{button.disabled=note.disabled=false}
    if(key!==composerKey||files.length<=previous||chat?.id!==cid)return;
    DraftControls.replace((draft.value?draft.value+'\n\n':'')+text);
    window.Workspace?.changed?.();
    if(panelCoversChat())closeInfo(false);
    draft.focus();note.value=''
   }));
   const group=el('details','canvas-feedback');
   group.append(el('summary','','Comment on this change'),note,actions);
   return group
  }
  function showChanges(result){
   const signature=JSON.stringify(result);
   if(lastChanges===signature&&changes.childElementCount)return;
   lastChanges=signature;
   watch.hidden=result.mode!=='full';
   branches.replaceChildren();testList.replaceChildren();
   for(const cmd of result.tests||[]){
    testList.append(btn(cmd,()=>{script.value=cmd;return run('run',{command:cmd})}))
   }
   if(!testList.childElementCount)testList.append(small('No root test commands detected.'));
   if(result.branches){
    const branch=select(result.branches.map(n=>[n,n]),result.branches[0]||''),target=input('','New branch name');
    if(result.branches.length)branches.append(line(branch,btn('Switch',()=>run('switch',{name:branch.value})),
     btn('Delete merged',()=>run('deleteBranch',{name:branch.value}),'danger')));
    branches.append(line(target,btn('Create branch',()=>run('branch',{name:target.value})),btn('Rename current',()=>run('rename',{name:target.value}))))
   }
   changes.replaceChildren(el('pre','canvas-result',result.status),infoHeading('Worktrees'),el('pre','canvas-result',result.trees));
   if(/^\?\? /m.test(result.status))changes.append(small('Preview covers up to 64 untracked paths. Hidden, binary and large new files remain in Git status.'));
   for(const staged of [false,true]){
    const items=result[staged?'staged':'unstaged'];
    if(!items.length)continue;
    changes.append(infoHeading(staged?'Staged':'Unstaged',items.length));
    for(const {patch,editable,new:untracked} of items){
     const item=box('canvas-hunk',diffView(patch),feedback(patch));
     if(editable)item.append(staged?line(btn('Unstage',()=>run('unstage',{patch}))):
      line(btn('Stage',()=>run('stage',{patch})),untracked?small('Untracked file'):btn('Discard change',()=>run('discard',{patch}),'danger')));
     else item.append(small('Review this file in your terminal.'));
     changes.append(item)
    }
   }
  }
  let pending=false;
  async function run(action,data={}){
   if(pending||active!==view||chat?.id!==cid)return;
   pending=true;
   const root=path.value.trim(),inputs=[...body.querySelectorAll('button,input,textarea')];
   for(const item of inputs)item.disabled=true;
   status.textContent='Waiting for '+(action==='run'?'command':'Git')+'…';
   try{
    const result=await authorize(view,{action,path:root,...data});
    if(!result){status.textContent='Action cancelled.';return}
    if(active!==view||chat?.id!==cid)return;
    roots.set(cid,root);
    status.textContent='Completed';
    if(action==='changes')showChanges(result);
    else if(action==='tree')showTree(result);
    else if(action==='file')showFile(result);
    else if(action==='fileDiff')showComparison(result);
    else if(action==='terminal')showTerminal(root,result.session);
    else{
     changes.replaceChildren();
     if(['branch','switch','rename','deleteBranch','worktree'].includes(action))reset();
     if(action==='apply')explorer.querySelector('.canvas-file-diff')?.replaceChildren();
     if(action==='worktree'){
      path.value=result.path;roots.set(cid,result.path);name.value='';
      report('Switched to '+result.path);
     }else if(action==='run'){
      status.textContent=result.output.startsWith('Exit 0\n')?'Command passed':'Command did not pass';
      report('$ '+data.command+'\n'+result.output)
     }
     else{
      if(action==='apply')patch.value='';
      report('Repository updated. Refresh changes to review the current diff.')
     }
    }
   }catch(e){status.textContent=e.message}
   finally{for(const item of inputs)item.disabled=false;pending=false}
  }
  const tree=el('details'),apply=el('details');
  tree.append(el('summary','','Create an isolated worktree'),small('A new branch starts at HEAD. This panel switches to its checkout.'),name,
   btn('Create and switch',()=>run('worktree',{name:name.value})));
  apply.open=!!proposal;
  apply.append(el('summary','','Apply a patch'),patch,btn('Review patch',()=>run('apply',{patch:patch.value})));
  const manage=el('details');manage.append(el('summary','','Local branches'),branches);
  branches.append(small('Refresh changes to load local branches.'));
  body.append(field('Local Git repository',path),line(btn('Refresh changes',()=>run('changes'),'primary'),watch,status),
    line(btn('Browse files',()=>run('tree',{relative:'.'})),btn('Open terminal',()=>{stopTerminal?.();return run('terminal')})),
    terminal,explorer,plan,manage,
    field('Run in this repository',script),line(btn('Run command',()=>run('run',{command:script.value}))),
    testList,output,tree,apply,changes);
  path.focus()
 }
 function forget(id){
  savedDrafts.delete(id);roots.delete(id);if(active?.cid===id)active=null
 }
 window.LocalCanvas={actions,resources,forget}
})();
