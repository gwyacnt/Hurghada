/* Image inspection is separate from edit selection. The former never changes a draft. */
window.ImageViewer=(()=>{
 'use strict';
 let current=null;
 const clamp=(n,lo,hi)=>Math.max(lo,Math.min(hi,n));
 const same=(a,b)=>a.id===b.id&&a.kind===b.kind;
 function dispose(){
  const old=current;
  if(!old)return;
  current=null;
  old.disconnect();
  modal.classList.remove('viewer')
 }
 function zoom(key){
  if(!current||!modal.open)return false;
  current.zoom(key);
  return true
 }
 function chatImages(){
  if(!chat)return [];
  return [...(chat.conversation_files||[]),...(chat.messages||[]).flatMap(m=>m.attachments||[])]
   .filter(a=>a.available&&isImage(a)).map(chatFile)
 }
 function open(source,options={}){
  const list=(options.items||chatImages()).filter(a=>isImage(a)&&
   (a.kind!=='upload'||S.desktop||localPreviews.has(a)));
  const index=list.findIndex(a=>same(a,source));
  const img=el('img'),surface=button('',null,'edit-surface'),stage=box('image-stage',surface);
  img.alt=source.name||'Image';img.draggable=false;
  surface.append(img);
  const title=button('Image',null,'viewer-pill','gallery'),level=el('span','','Fit');
  title.append(icon('down'));
  const fit=button('',null,'viewer-pill');
  fit.append(level,icon('down'));
  fit.title='Zoom';
  const exit=action('x','Close image preview (Esc)',close);
  const top=box('viewer-controls',title,fit);
  if(source.kind!=='upload'||S.desktop){
   const download=el('a','viewer-save');
   download.href=fileURL(source,source.kind);download.title='Download image';
   download.setAttribute('aria-label',download.title);download.append(icon('saveImage'));
   top.append(download)
  }
  top.append(exit);
  const info=el('div','viewer-info',source.name||'Image'),meta=small('Loading…');
  const imageMenu=box('viewer-menu',info,meta),zoomMenu=box('viewer-menu zoom-menu');
  const label=el('span','viewer-status');
  label.setAttribute('role','status');
  const root=box('viewer-root',stage,top,imageMenu,zoomMenu,label);
  root.tabIndex=-1;
  let popup=null,trigger=null;
  function hideMenu(restore=false){
   if(!popup)return;
   popup.hidden=true;trigger.setAttribute('aria-expanded','false');
   if(restore&&!editing)trigger.focus();
   popup=trigger=null
  }
  function connectMenu(toggle,panel,id){
   panel.id=id;panel.hidden=true;
   toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-controls',id);
   toggle.onclick=()=>{
    const same=popup===panel;
    hideMenu();
    if(same)return;
    panel.hidden=false;popup=panel;trigger=toggle;
    toggle.setAttribute('aria-expanded','true');
    panel.querySelector('button:not(:disabled)')?.focus({preventScroll:true})
   };
   panel.onclick=e=>{if(e.target.closest('button')&&popup===panel)hideMenu(modal.open&&root.isConnected)}
  }
  connectMenu(title,imageMenu,'viewerActions');
  connectMenu(fit,zoomMenu,'viewerZoom');
  root.addEventListener('pointerdown',e=>{
   if(popup&&!popup.contains(e.target)&&!top.contains(e.target)){
    hideMenu(true);e.stopPropagation()
   }
  },true);
  root.addEventListener('click',e=>{if(e.target===root&&!editing)close()});
  function go(step){
   const next=list[index+step];
   if(index<0||!next||editing||pointers.size)return;
   if(options.navigate)options.navigate(next);
   else open(next,{items:list})
  }
  const browse=index>=0&&list.length>1;
  if(browse){
   const prev=action('arrow','Previous image',()=>go(-1)),next=action('arrow','Next image',()=>go(1));
   prev.classList.add('viewer-prev');next.classList.add('viewer-next');
   prev.disabled=index===0;next.disabled=index===list.length-1;
   root.append(box('viewer-sides',prev,next));
   const position=el('span','',String(index+1)+' / '+list.length);
   const item=box('viewer-index',action('arrow','Previous image',()=>go(-1)),position,action('arrow','Next image',()=>go(1)));
   item.firstChild.disabled=prev.disabled;item.lastChild.disabled=next.disabled;
   imageMenu.append(item)
  }
  if(options.back)imageMenu.append(button('Gallery',options.back,'','files'));
  const attached=files.some(a=>same(a,source));
  imageMenu.append(attached?button('Done',()=>{close();draft.focus()},'','check'):
   button('Add to draft',()=>attachFromPreview(source),'','plus'));
  const selectArea=button('Select area',()=>setEditing(true),'','region');
  imageMenu.append(selectArea,...(options.extra||[]));
  const presets=new Map();
  function choice(text,shortcut,run){
   const b=button(text,run);
   if(shortcut)b.append(el('kbd','',shortcut));
   zoomMenu.append(b);
   return b
  }
  const plus=choice('Zoom in','+',()=>keyZoom('+'));
  const minus=choice('Zoom out','−',()=>keyZoom('-'));
  for(const n of [0,.5,1,1.5,2,3,4]){
   presets.set(n,choice(n===0?'Fit':n===1?'Actual size · 100%':n*100+'%',n===0?'0':n===1?'1':'',()=>change(n)))
  }

  // Positions, panning bounds and gesture anchors are all in viewport CSS pixels.
  let factor=0,fitted=1,scale=1,x=0,y=0,editing=false,loaded=false;
  const pointers=new Map();
  const maxScale=()=>Math.max(8,fitted*4),minScale=()=>Math.min(.1,fitted);
  function layout(){
   if(!loaded||!stage.clientWidth||!stage.clientHeight)return;
   const w=stage.clientWidth,h=stage.clientHeight,iw=img.naturalWidth,ih=img.naturalHeight;
   fitted=Math.min(w/iw,h/ih);
   if(factor)factor=clamp(factor,minScale(),maxScale());
   scale=factor||fitted;
   const width=iw*scale,height=ih*scale;
   const limitX=Math.max(0,(width-w)/2),limitY=Math.max(0,(height-h)/2);
   x=clamp(x,-limitX,limitX);y=clamp(y,-limitY,limitY);
   Object.assign(surface.style,{width:width+'px',height:height+'px',
    transform:'translate3d('+((w-width)/2+x)+'px,'+((h-height)/2+y)+'px,0)'});
   const percent=Number((scale*100).toFixed(1))+'%';
   level.textContent=factor?percent:'Fit';
   fit.setAttribute('aria-label','Zoom · '+(factor?'':'Fit · ')+percent);
   label.textContent=(browse?'Image '+(index+1)+' of '+list.length+'. ':'')+img.alt+' · '+percent;
   root.classList.toggle('magnified',!!factor);
   stage.classList.toggle('pan',limitX>0||limitY>0);
   plus.disabled=scale>=maxScale();minus.disabled=scale<=minScale();
   for(const [key,b] of presets)b.setAttribute('aria-pressed',String(factor===key))
  }
  function change(target,anchor=null){
   if(!loaded)return;
   factor=target?clamp(target,minScale(),maxScale()):0;
   if(!factor)x=y=0;
   else{
    const rect=stage.getBoundingClientRect();
    const u=anchor?anchor.x-rect.left-rect.width/2:0;
    const v=anchor?anchor.y-rect.top-rect.height/2:0;
    x=u+(x-u)*factor/scale;y=v+(y-v)*factor/scale
   }
   layout()
  }
  function keyZoom(key){
   if(key==='0'||key==='f')change(0);
   else if(key==='1')change(1);
   else change(scale*(key==='-' ? .8 : 1.25))
  }
  stage.addEventListener('wheel',e=>{
   e.preventDefault();
   if(popup||!e.deltaY||pointers.size)return;
   const delta=e.deltaY*(e.deltaMode===1?16:e.deltaMode===2?stage.clientHeight:1);
   change(scale*Math.exp(clamp(-delta*(e.ctrlKey ? .008 : .0025),-.7,.7)),{x:e.clientX,y:e.clientY})
  },{passive:false});

  // Keep selection coordinates relative to the displayed photo, even when enlarged.
  const selection=makeSelection(source,surface,img,()=>editing);
  const last=button('Cancel',()=>setEditing(false));
  selection.bar.append(last);
  const editor=box('viewer-editor',selection.hint,selection.bar);
  root.append(editor);
  function setEditing(on){
   editing=on;editor.hidden=!on;root.classList.toggle('selecting',on);
   selectArea.hidden=on;
   surface.setAttribute('aria-label',on?
    'Tap to mark a point or drag to select an area. Move with arrow keys. Use Shift and arrows to select or resize.':
    'Zoom image. Use plus and minus to zoom, 0 to fit, 1 for actual size. Press E to select an area.');
   selection.reset(on);
   (on?surface:root).focus({preventScroll:true});
   layout()
  }
  let gesture=null,tap=null;
  const point=e=>({x:e.clientX,y:e.clientY});
  function pair(){
   const [a,b]=pointers.values();
   return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,distance:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y))}
  }
  function toggle(at){change(factor?0:Math.max(1,2*scale),at)}
  stage.onpointerdown=e=>{
   if(editing||e.button!==0||pointers.size>=2)return;
   pointers.set(e.pointerId,point(e));
   try{stage.setPointerCapture(e.pointerId)}catch{}
   if(pointers.size===2){
    gesture={pair:pair(),moved:true};tap=null
   }else{
    gesture={start:point(e),image:surface.contains(e.target),x,y};
    if(gesture.image)stage.classList.add('dragging')
   }
  };
  stage.onpointermove=e=>{
   if(!pointers.has(e.pointerId))return;
   pointers.set(e.pointerId,point(e));
   if(pointers.size===2){
    const from=gesture.pair,to=pair();
    x+=to.x-from.x;y+=to.y-from.y;
    change(scale*to.distance/from.distance,to);gesture.pair=to;
   }else if(gesture.start){
    const dx=e.clientX-gesture.start.x,dy=e.clientY-gesture.start.y;
    if(Math.hypot(dx,dy)>4)gesture.moved=true;
    if(gesture.moved){x=gesture.x+dx;y=gesture.y+dy;layout()}
   }
  };
  function finish(e){
   if(!pointers.delete(e.pointerId))return;
   stage.classList.remove('dragging');
   if(pointers.size){
    gesture={start:pointers.values().next().value,x,y,moved:true,pinch:true};
    return
   }
   const g=gesture;gesture=null;
   if(e.type!=='pointerup'||g.pinch)return;
   const at=point(e),dx=at.x-g.start.x,dy=at.y-g.start.y;
   if(g.moved||Math.hypot(dx,dy)>4){
    if(!factor&&e.pointerType==='touch'&&Math.abs(dx)>55&&Math.abs(dx)>Math.abs(dy)*1.5)go(dx<0?1:-1);
    return
   }
   if(!g.image){close();return}
   if(e.pointerType==='touch'){
    if(!tap||e.timeStamp-tap.time>340||Math.hypot(at.x-tap.x,at.y-tap.y)>28){
     tap={...at,time:e.timeStamp};return
    }
    tap=null
   }
   toggle(at)
  }
  stage.onpointerup=stage.onpointercancel=stage.onlostpointercapture=finish;
  surface.onclick=e=>{
   if(!e.detail&&!e.pointerType){
    if(editing)selection.confirm();else toggle(null)
   }
  };
  function keys(e){
   if(e.isComposing||e.altKey||!modal.open)return;
   const key=e.key.toLowerCase();
   if(key==='escape'){
    if(popup)hideMenu(true);
    else if(editing)setEditing(false);
    else close()
   }else if(popup&&['arrowdown','arrowup','home','end'].includes(key)){
    const all=[...popup.querySelectorAll('button:not([hidden]):not(:disabled)')],n=all.indexOf(document.activeElement);
    all[key==='home'?0:key==='end'?all.length-1:(n+(key==='arrowup'?-1:1)+all.length)%all.length]?.focus()
   }else if(['+','=','-','0','1','f'].includes(key)&&!(key==='f'&&(e.ctrlKey||e.metaKey)))keyZoom(key);
   else if(editing||e.ctrlKey||e.metaKey||popup)return;
   else if(key==='e')setEditing(true);
   else if(['pageup','pagedown'].includes(key))go(key==='pageup'?-1:1);
   else if(['arrowleft','arrowright','arrowup','arrowdown'].includes(key)){
    const step=['arrowleft','arrowup'].includes(key)?1:-1;
    if(!factor&&key!=='arrowup'&&key!=='arrowdown')go(-step);
    else{
     if(key==='arrowleft'||key==='arrowright')x+=step*64;else y+=step*64;
     layout()
    }
   }else return;
   e.preventDefault();e.stopPropagation()
  }
  dialog('Image preview',root);
  modal.classList.add('viewer');
  const resize=new ResizeObserver(layout);
  current={zoom:keyZoom,disconnect(){
   resize.disconnect();modal.removeEventListener('keydown',keys,true);
   img.onload=img.onerror=null;root.remove()
  }};
  resize.observe(stage);modal.addEventListener('keydown',keys,true);
  img.onload=()=>{
   if(!img.naturalWidth||!img.naturalHeight)return;
   loaded=true;meta.textContent=img.naturalWidth+' × '+img.naturalHeight;
   root.classList.remove('image-error');layout()
  };
  img.onerror=()=>{
   meta.textContent='Unable to open image';
   root.classList.add('image-error');label.textContent='Unable to open image'
  };
  setEditing(!!options.select||!!activeArea(source));
  // Screenshot chips may use a small JPEG. Inspect the original pixels here.
  if(source.kind==='upload'&&S.desktop)img.src=fileURL(source,source.kind,true);
  else loadPreview(source,img)
 }
 function makeSelection(source,surface,img,isEditing){
  const marker=el('span','edit-marker'),regionBox=el('span','edit-region');
  surface.append(marker,regionBox);
  let x=50,y=50,guidance='',region=null,drag=null;
  const hint=small('');hint.setAttribute('role','status');
  const useSelection=button('Use selection',()=>selectMedia('picture',{source,guidance,region}),'primary','region');
  const clear=button('Clear point',()=>{region=null;guidance='';paint();surface.focus()});
  function outline(rect){
   regionBox.hidden=!rect;
   if(!rect)return;
   const [l,t,r,b]=rect;
   Object.assign(regionBox.style,{left:l*100+'%',top:t*100+'%',width:(r-l)*100+'%',height:(b-t)*100+'%'})
  }
  function paint(){
   outline(region);
   marker.hidden=!guidance;clear.hidden=!region&&!guidance;
   clear.textContent=region?'Clear area':'Clear point';
   useSelection.hidden=!(region||guidance);
   useSelection.lastChild.textContent=region?'Use selection':'Use point';
   hint.textContent=region?'Only the outlined area will change. Drag again to redraw it.':guidance?guidance+' This point guides the edit. Drag to limit changes to an area.':'Drag a rectangle to edit only that area. Tap a point to guide a whole-image edit.'
  }
  function mark(left,top){
   const percent=n=>Math.max(0,Math.min(100,Math.round(n)));
   x=percent(left);y=percent(top);region=null;
   marker.style.left=x+'%';marker.style.top=y+'%';
   const area=(y<34?'upper ':y>66?'lower ':'')+(x<34?'left':x>66?'right':'center');
   guidance='Focus the edit on the '+area+' ('+x+'% from the left, '+y+'% from the top).';
   paint()
  }
  const clamp=n=>Math.max(0,Math.min(1,n));
  function dragRect(e){
   const {startX,startY,bounds}=drag;
   const left=clamp((e.clientX-bounds.left)/bounds.width),top=clamp((e.clientY-bounds.top)/bounds.height);
   return [Math.min(startX,left),Math.min(startY,top),Math.max(startX,left),Math.max(startY,top)]
  }
  surface.onpointerdown=e=>{
   if(!isEditing()||drag||e.button!==0||!e.isPrimary)return;
   const bounds=img.getBoundingClientRect();
   if(!bounds.width||!bounds.height)return;
   drag={id:e.pointerId,bounds,startX:clamp((e.clientX-bounds.left)/bounds.width),startY:clamp((e.clientY-bounds.top)/bounds.height)};
   try{surface.setPointerCapture(e.pointerId)}catch{}
  };
  surface.onpointermove=e=>{
   if(e.pointerId!==drag?.id)return;
   const rect=dragRect(e);
   if(validArea(rect)){marker.hidden=true;outline(rect)}
  };
  surface.onpointerup=e=>{
   if(e.pointerId!==drag?.id)return;
   const rect=dragRect(e),{bounds,startX,startY}=drag;drag=null;
   const width=(rect[2]-rect[0])*bounds.width,height=(rect[3]-rect[1])*bounds.height;
   if(Math.max(width,height)<5)mark(100*startX,100*startY);
   else if(validArea(rect)){
    guidance='';region=rect;paint()
   }else{
    paint();hint.textContent='Drag diagonally to select an area.'
   }
  };
  surface.onpointercancel=surface.onlostpointercapture=e=>{
   if(e.pointerId===drag?.id){drag=null;paint()}
  };
  surface.onkeydown=e=>{
   const step={ArrowLeft:[-5,0],ArrowRight:[5,0],ArrowUp:[0,-5],ArrowDown:[0,5]}[e.key];
   if(!isEditing()||!step||drag)return;
   e.preventDefault();
   if(!region&&!e.shiftKey){mark(x+step[0],y+step[1]);return}
   const dx=step[0]/100,dy=step[1]/100;
   const [l,t,r,b]=region||[clamp(x/100-.15),clamp(y/100-.15),clamp(x/100+.15),clamp(y/100+.15)];
   if(e.shiftKey)region=[l,t,Math.min(1,Math.max(l+.02,r+dx)),Math.min(1,Math.max(t+.02,b+dy))];
   else{
    const moveX=Math.max(-l,Math.min(dx,1-r)),moveY=Math.max(-t,Math.min(dy,1-b));
    region=[l+moveX,t+moveY,r+moveX,b+moveY]
   }
   guidance='';paint()
  };
  return {hint,confirm:()=>{if(!region)mark(x,y)},bar:box('line preview-actions',useSelection,clear),reset(on){
   drag=null;region=on?activeArea(source):null;guidance='';paint()
  }}
 }
 return {open,dispose,zoom}
 })();
