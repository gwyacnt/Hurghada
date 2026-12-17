"""Offline desktop and phone media composer smoke test. Uses only the local UI assets."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SCENARIO = r"""
const check=(condition,description)=>{if(!condition)throw Error(description)};
const find=(scope,label)=>[...scope.querySelectorAll('button')].find(b=>b.textContent.trim().startsWith(label));
const noImageModes=(scope,where)=>check(![...scope.querySelectorAll('button')].some(b=>
 [b.textContent,b.title,b.getAttribute('aria-label')].some(v=>/\b(?:edit|animate) image\b/i.test(v||''))),where+' has no per-image mode controls');
const within=node=>check(node.scrollWidth<=node.clientWidth+2,node.id+' overflow '+node.scrollWidth+'/'+node.clientWidth);
async function exercise(){
 const desktop=innerWidth>850;
 check(innerWidth===window.testWidth,'unexpected viewport width '+innerWidth);
 S={desktop,preferences:{mode:'general',tools:true,web:'on'},projects:[],modes:{general:'Chat'}};
 engine={video:true,picture:true,editImage:true,voice:true,ready:false,pictureModel:'Test image model'};
 const source={id:'src',name:'source.png',mime:'image/png',available:true,chat:'demo',prompt:'A landscape'};
 const clip={id:'clip',name:'demo.mp4',mime:'video/mp4',available:true,chat:'demo',videoShape:'portrait',prompt:'Pan up'};
 const original={id:'prompt',role:'user',content:'Pan up',attachments:[source],trace:{video:true,sourceImage:true,videoShape:'portrait'}};
 const reply={id:'reply',role:'assistant',content:'Video ready',attachments:[clip],trace:{video:true,videoShape:'portrait',mediaNotes:['Sampled frames <b>only</b>']},parent_id:'prompt'};
 let sent=[],stop=0,poll=false,uploads=0;
 post=async(k,data)=>{
  if(k==='desktop')return {mode:'off'};
  if(k==='screenshot'){
   const canvas=el('canvas');canvas.width=360;canvas.height=200;
   return {id:'shot',kind:'upload',name:'screen.png',mime:'image/png',size:1200,preview:canvas.toDataURL('image/jpeg').split(',')[1]}
  }
  if(k==='creations')return {items:data.offset?[clip]:[source],more:!data.offset};
  if(k==='upload'){uploads++;return {...source,kind:'upload'}}
  if(k==='send'){sent.push(data);return {job:'job',chat:'demo',user:'prompt',video:data.video,picture:data.picture}}
  if(k==='detail')return {id:'demo',title:'Demo',leaf:data.leaf,current_id:data.leaf,leaves:[],messages:data.leaf==='prompt'?[original]:[original,reply]};
  if(k==='job')return {done:!poll||!!stop,stage:'Rendering',chat:'demo',user:'prompt',reply:'reply',text:''};
  if(k==='stop'){stop++;return {}}
  if(k==='state')return {stats:{}};
  throw Error('Unexpected request '+k)
 };
 sidebar=async()=>{};
 await fresh(false);
 $('add').click();
 const capture=find(content,'Take screenshot');check(!!capture===desktop,'desktop-only screenshot');
 if(desktop){
  capture.click();await wait(15);
  check(!sent.length&&files[0]?.id==='shot'&&files[0]?.kind==='upload','screenshot only attached');
  check(!('preview' in files[0])&&localPreviews.get(files[0])?.type==='image/jpeg','thumbnail kept out of file data');
  const thumb=document.querySelector('#attachments .draft-thumbnail');
  for(let n=0;n<40&&!thumb.src;n++)await wait(10);
  await thumb.decode();check(thumb.naturalWidth===360,'screenshot thumbnail in the draft');
  const urlBefore=fileURL;
  fileURL=(a,k,img)=>a.id==='shot'&&img?thumb.src:urlBefore(a,k,img);
  thumb.click();const editor=content.querySelector('.edit-surface');
  const photo=editor.querySelector('img');for(let n=0;n<40&&!photo.src;n++)await wait(10);
  await photo.decode();check(photo.naturalHeight===200,'screenshot full preview');
  fileURL=urlBefore;
  find(content,'Image').click();find(content,'Select area').click();
  editor.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',shiftKey:true}));
  find(content,'Use selection').click();
  check(activeArea()&&files[0].id==='shot'&&!sent.length,'screenshot selection before sending');
  $('attachments').querySelector('.area-clear').click();
  check(find($('attachments'),'Select area'),'direct draft area action');
  $('attachments').querySelector('.media-chip button').click();
  $('attachments').querySelector('[aria-label="Remove"]').click();
  $('add').click()
 }
 find(content,'Create video').click();
 check(videoShape==='landscape'&&$('composerOptions').hidden&&$('progress').hidden,'video independent of chat model');
 $('videoShape').value='portrait';$('videoShape').dispatchEvent(new Event('change'));
 draft.value='Pan up';fit();
 await upload([{name:'file.txt',type:'text/plain'}]);
 check(!uploads&&!files.length,'blocked non-image upload');
 await upload([new File(['test'],'source.png',{type:'image/png'})]);
 check(uploads===1&&files.length===1&&$('send').title==='Create video','reference accepted');
 await upload([source]);
 check(uploads===1&&files.length===1,'blocked second reference');
 check(!picture&&videoShape==='portrait','upload preserves layout');
 noImageModes(document,'reference in creation mode');
 within($('attachments'));within($('composer'));
 switchDraft('other');check(!videoShape&&!files.length,'isolation');switchDraft('new:');
 check(videoShape==='portrait'&&draft.value==='Pan up'&&files.length===1,'draft restored');
 poll=true;
 draft.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}));
 await wait(60);
 check(sent.length===1&&sent[0].video&&!sent[0].picture&&sent[0].videoShape==='portrait','video payload');
 check(sent[0].files.length===1&&sent[0].files[0].kind==='upload'&&!sent[0].files[0].name&&!sent[0].tools&&sent[0].web==='off'&&!sent[0].sources,'minimal reference payload');
 check(document.querySelector('.media-progress progress')&&!$('send').disabled,'running progress');
 draft.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
 check(stop===1,'stop shortcut');
 for(let i=0;i<30&&job;i++)await wait(50);
 check(!job,'job stopped');
 noImageModes($('messages'),'inline images');
 check($('messages').querySelector('.image-actions [aria-label="Add to draft"]'),'inline attachment reuse');
 const player=document.querySelector('#messages video');
 check(player?.controls&&player.playsInline&&!player.autoplay&&player.getAttribute('src').endsWith('&video=1')&&player.getAttribute('poster').endsWith('&poster=1'),'player');
 check(!document.querySelector('.video-actions a').getAttribute('href').includes('video='),'separate download');
 within($('messages'));
 check(document.querySelector('.media-note').textContent.includes('<b>only</b>')&&!document.querySelector('.media-note b'),'plain media caveats');
 find($('messages'),'Reuse prompt').click();
 check(draft.value===original.content&&files[0]?.kind==='attachment'&&videoShape==='portrait','reuse prompt and original source');
 imageMode();check(picture&&!videoShape&&$('pictureShape').value==='auto','edit defaults to match input');
 draft.value='Untouched unsent edit';
 await send('prompt');
 check(sent.at(-1).video&&!sent.at(-1).picture&&sent.at(-1).text===''&&!sent.at(-1).files.length&&!sent.at(-1).tools&&sent.at(-1).web==='off','retry isolated');
 check(draft.value==='Untouched unsent edit'&&picture,'retry kept draft');
 $('creations').click();await wait(20);within(content);
 find(content,'Show more').click();await wait(20);
 check(content.querySelectorAll('.creation-thumb').length===2,'gallery pagination');
 noImageModes(content,'gallery');
 check(content.querySelector('.creation-tile [aria-label="Add to draft"]'),'gallery supports adding an image to a draft');
 check([...content.querySelectorAll('.creation-thumb img')].every(img=>img.loading==='eager'),'initial previews load immediately');
 content.querySelectorAll('.creation-thumb')[1].click();check(content.querySelector('video'),'clip preview');
 find(content,'Gallery').click();content.querySelector('.creation-thumb').click();
 noImageModes(content,'preview');
 find(content,'Image').click();
 check(find(content,'Done')&&find(content,'Use point').hidden,'preview without a selection');
 find(content,'Select area').click();
 const map=content.querySelector('.edit-surface');map.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}));
 find(content,'Use point').click();
 check(draft.value.includes('55% from the left')&&draft.value.includes('Untouched unsent edit')&&picture,'editable point');
 $('pictureShape').value='landscape';$('pictureShape').dispatchEvent(new Event('change'));
 await send();
 check(sent.at(-1).picture&&!sent.at(-1).video&&sent.at(-1).pictureShape==='landscape'&&sent.at(-1).files[0].id==='src','edit request');
 const reference=chatFile(source);
 draft.value='Change the hat to red.';fit();
 // Exercise the same full-window viewer with a wide image and a portrait.
 const one={...reference,name:'Blue',id:'horizontal'};
 const two={...reference,name:'Red',id:'vertical'};
 const oldURL=fileURL;
 fileURL=(a,k,img)=>img?'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="'+(a===one?800:400)+'" height="'+(a===one?400:800)+'"><rect fill="gray" width="100%" height="100%"/></svg>'):oldURL(a,k,img);
 const keydown=key=>modal.dispatchEvent(new KeyboardEvent('keydown',{key,bubbles:true,cancelable:true}));
 const waitPreview=async()=>{
  const img=content.querySelector('.edit-surface img');await img.decode();
  for(let n=0;n<40&&!img.clientWidth;n++)await wait(10);
  return img
 };
 previewImage(one,{items:[one,two]});
 const landscape=await waitPreview(),stage=content.querySelector('.image-stage');
 const previewSize=landscape.getBoundingClientRect();
 const contained=(a,b)=>a.left>=b.left-1&&a.top>=b.top-1&&a.right<=b.right+1&&a.bottom<=b.bottom+1;
 check(modal.open&&modal.classList.contains('viewer')&&modal.clientWidth===innerWidth,'viewer spans the app window');
 check(landscape.clientWidth>innerWidth*.8&&contained(previewSize,stage.getBoundingClientRect()),'fit respects landscape aspect');
 check(content.querySelector('.viewer-save').getAttribute('href')===oldURL(one,one.kind),'viewer download points at original file');
 const level=content.querySelector('[aria-controls="viewerZoom"]'),surfaceEl=landscape.parentElement;
 level.click();check(!$('viewerZoom').hidden&&contained($('viewerZoom').getBoundingClientRect(),modal.getBoundingClientRect()),'zoom menu fits');
 find($('viewerZoom'),'Actual size').click();
 check(landscape.clientWidth===800&&level.textContent==='100%'&&$('viewerZoom').hidden,'view actual pixels');
 check(window.ImageViewer.zoom('+')&&landscape.clientWidth===1000,'desktop zoom shortcut');
 keydown('0');check(level.textContent==='Fit','reset to fit');
 const gesture=(id,kind,x,y,type='mouse')=>surfaceEl.dispatchEvent(new PointerEvent('pointer'+kind,{
  bubbles:true,pointerType:type,button:0,pointerId:id,isPrimary:id===1,clientX:x,clientY:y
 }));
 const cx=previewSize.left+previewSize.width/2,cy=previewSize.top+previewSize.height/2;
 gesture(1,'down',cx,cy);gesture(1,'up',cx,cy);
 check(landscape.clientWidth>previewSize.width*1.98,'click to inspect');
 const initial=landscape.getBoundingClientRect();
 gesture(1,'down',cx,cy);gesture(1,'move',cx+51,cy);gesture(1,'up',cx+51,cy);
 check(Math.abs(landscape.getBoundingClientRect().left-initial.left-51)<1&&surfaceEl.querySelector('.edit-region').hidden,'mouse drag pans without selecting');
 keydown('0');
 const anchor=previewSize.left+previewSize.width*.7;
 stage.dispatchEvent(new WheelEvent('wheel',{deltaY:-124,clientX:anchor,clientY:cy,bubbles:true,cancelable:true}));
 const after=landscape.getBoundingClientRect();
 check(after.width>previewSize.width&&Math.abs((anchor-after.left)/after.width-.7)<.015,'wheel zoom preserves pointer anchor');
 keydown('0');
 gesture(1,'down',cx-50,cy,'touch');gesture(2,'down',cx+50,cy,'touch');
 gesture(2,'move',cx+115,cy,'touch');gesture(2,'up',cx+115,cy,'touch');gesture(1,'up',cx-50,cy,'touch');
 check(landscape.clientWidth>previewSize.width*1.6&&!activeArea(),'two-finger pinch');
 keydown('0');keydown('ArrowRight');
 const portrait=await waitPreview();
 check(portrait.alt==='Red'&&portrait.clientHeight>portrait.clientWidth&&contained(portrait.getBoundingClientRect(),content.querySelector('.image-stage').getBoundingClientRect()),'gallery follows the visible images and resets fit');
 find(content,'Image').click();check(!$('viewerActions').hidden,'image menu');
 keydown('Escape');check(modal.open&&$('viewerActions').hidden,'escape dismisses the menu first');
 keydown('e');check(!content.querySelector('.viewer-editor').hidden,'keyboard area mode');
 keydown('Escape');check(modal.open&&content.querySelector('.viewer-editor').hidden,'return to inspection');
 keydown('Escape');check(!modal.open&&!window.ImageViewer.zoom('+'),'escape returns zoom to the app');
 fileURL=oldURL;
 previewImage(reference,{select:true});
 const surface=content.querySelector('.edit-surface'),img=surface.querySelector('img');
 img.src='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect fill="gray" width="640" height="360"/></svg>');
 await img.decode();
 for(let n=0;n<40&&!img.clientWidth;n++)await wait(10);
 const pointer=(type,x,y)=>{
  const r=img.getBoundingClientRect();
  check(r.width>100&&r.height>50&&Math.abs(surface.getBoundingClientRect().width-r.width)<2,'selection fits the displayed image');
  surface.dispatchEvent(new PointerEvent('pointer'+type,{bubbles:true,button:0,pointerId:9,isPrimary:true,pointerType:desktop?'mouse':'touch',clientX:r.left+x*r.width,clientY:r.top+y*r.height}))
 };
 const outline=surface.querySelector('.edit-region');
 pointer('down',.3,.3);pointer('move',.9,.7);check(!outline.hidden,'live outline');
 pointer('cancel',.9,.7);check(outline.hidden,'pointer cancellation');
 pointer('down',.2,.3);pointer('up',.2,.3);
 check(!surface.querySelector('.edit-marker').hidden&&outline.hidden,'tap still gives point guidance');
 pointer('down',.5,.4);pointer('move',1.1,.9);pointer('up',1.1,.9);
 check(!outline.hidden&&find(content,'Use selection'),'drag action');
 find(content,'Clear area').click();check(outline.hidden&&find(content,'Use point').hidden&&find(content,'Cancel'),'clear before accepting');
 pointer('down',.85,.75);pointer('move',.25,.1);pointer('up',.25,.1);
 surface.dispatchEvent(new MouseEvent('click',{detail:1,bubbles:true}));
 find(content,'Use selection').click();
 const expected=[.25,.1,.85,.75],near=rect=>rect?.length===4&&rect.every((n,i)=>Math.abs(n-expected[i])<.02);
 check(near(activeArea())&&picture&&$('pictureShape').disabled&&$('pictureShape').value==='auto','normalized reverse drag and locked size');
 check(draft.value==='Change the hat to red.'&&files[0].id===source.id,'clean prompt and reference');
 within($('attachments'));within($('composer'));
 const key=composerKey;switchDraft('temporary');check(!activeArea(),'selection isolated by chat');
 switchDraft(key);check(near(activeArea()),'area restored with draft');
 $('attachments').querySelector('.area-preview').click();
 check(!content.querySelector('.edit-region').hidden,'review selected area');
 keydown('Escape');
 check(modal.open&&content.querySelector('.edit-region').hidden&&near(activeArea()),'cancel hides selection but preserves draft');
 keydown('e');
 check(!content.querySelector('.edit-region').hidden&&near(activeArea()),'reopening edits restores the same outline');
 close();$('attachments').querySelector('.area-clear').click();
 check(!activeArea()&&picture&&hasImage()&&!$('pictureShape').disabled,'clear area keeps ordinary edit');
 find($('attachments'),'Select area').click();
 check(content.querySelector('.edit-region').hidden,'draft preview opens without a stale selection');close();
 const saved={...original,content:draft.value,trace:{picture:true,pictureShape:'auto',sourceImage:true,editRegion:expected}};
 await selectMedia('picture',{original:saved});
 check(near(activeArea()),'edit saved prompt restores selection');
 videoMode();check(!activeArea()&&!editSelection&&videoShape,'switching to animation clears region');
 imageMode();check(!activeArea(),'no restored region on switching back');
 await selectMedia('picture',{original:saved});
 $('attachments').querySelector('[aria-label="Remove"]').click();
 check(!activeArea()&&!editSelection&&picture,'removing source clears region');
 addFile(reference);check(!activeArea(),'reattaching the same file cannot revive a cleared region');
 await selectMedia('picture',{original:saved});
 await send('prompt');
 check(!('editRegion' in sent.at(-1))&&near(activeArea()),'retry never includes unsent selection');
 await send();
 const request=sent.at(-1);
 check(request.picture&&!request.video&&request.pictureShape==='auto'&&near(request.editRegion),'selected edit payload');
 check(request.files.length===1&&request.files[0].id===source.id&&request.text===saved.content&&!request.tools&&request.web==='off','selection bound to original reference only');
 check(!activeArea()&&!editSelection&&!picture,'selection cleared on success');
 $('tools').click();find(content,'Create image').click();check($('pictureShape').value==='square','text image defaults to square');
 $('attachments').querySelector('.media-chip button').click();
 sources=[{title:'Synthetic'}];videoMode();check(!videoShape,'cannot combine with web results');sources='';
 engine.video=false;videoMode();check(!videoShape,'unavailable generator');
 engine.video=true;
 await fresh(false);
 const neutral=where=>{
  check(!videoShape&&!picture&&!renderDraft&&!editSelection&&$('send').title==='Send message',where+' stays in chat');
  noImageModes(document,where);
  check(!$('attachments').querySelector('.media-chip')&&[...$('resume').querySelectorAll('.create-media')].every(b=>b.hidden),'no reference shortcuts');
 };
 await upload([new File(['test'],'photo.png',{type:'image/png'})]);
 neutral('attachment');
 for(const id of ['add','tools']){
  $(id).click();noImageModes(content,id);
  check(!find(content,'Create image')&&!find(content,'Create video'),'no forced actions for an attached image');close()
 }
 draft.value='Change the blue sky to pink';fit();
 await send();
 check(!sent.at(-1).video&&!sent.at(-1).picture&&!sent.at(-1).textOnly&&sent.at(-1).files[0].kind==='upload','edit left to prompt routing');
 draft.value='Make it move for 10 seconds';fit();
 await send();
 check(!sent.at(-1).files.length&&!sent.at(-1).picture&&!sent.at(-1).video&&!sent.at(-1).textOnly&&sent.at(-1).id==='demo','follow-up keeps branch and prompt routing');
 draft.value='Keep this draft';fit();
 $('creations').click();await wait(20);
 content.querySelector('.creation-tile [aria-label="Add to draft"]').click();
 neutral('gallery tile');check(!modal.open&&files.length===1&&files[0].id==='src'&&draft.value==='Keep this draft','reuse with existing text');
 $('attachments').querySelector('[aria-label="Remove"]').click();
 previewImage(chatFile(source));
 find(content,'Image').click();find(content,'Add to draft').click();
 neutral('preview');check(!modal.open&&files[0]?.id==='src'&&files.length===1,'neutral preview reuse');
 $('attachments').querySelector('[aria-label="Remove"]').click();
 $('messages').querySelector('.image-actions [aria-label="Add to draft"]').click();neutral('inline reuse');
 check(files.length===1&&files[0].id==='src','only selected image attached');
 const requests=sent.length;draft.value='Tell me what you see';fit();
 await send();
 check(sent.length===requests+1&&!sent.at(-1).video&&!sent.at(-1).picture&&sent.at(-1).tools&&sent.at(-1).web==='on','normal chat stayed available');
 draft.value='Explain how to animate this.';fit();
 $('add').click();find(content,'Send as chat').click();
 await new Promise(resolve=>setTimeout(resolve,30));
 check(sent.at(-1).textOnly&&!sent.at(-1).picture&&!sent.at(-1).video&&!('editRegion' in sent.at(-1)),'skip auto routing for one turn');
 check(!document.querySelector('path[d="undefined"]'),'valid icons');
 find($('messages'),'Ask about video').click();
 check(files[0]?.id==='clip'&&files[0]?.kind==='attachment','reattach a clip in ordinary chat');
 $('uploads').click=()=>{};$('add').click();find(content,'Attach files').click();
 check(!$('uploads').accept&&$('uploads').multiple,'ordinary file picker allows audio and video');
 $('attachments').querySelector('[aria-label="Remove"]').click();
 const catalog={
  images:[{id:'klein4',name:'FLUX.2 Klein 4B',ready:true,edit:true,maxImages:4},{id:'klein9',name:'FLUX.2 Klein 9B',ready:true,edit:true,maxImages:4},
          {id:'draft',name:'Sketch',ready:true,edit:false},{id:'missing',name:'Offline',ready:false,edit:true}],
  videos:[{id:'sound',name:'Cinema with synchronized sound',ready:true,seconds:[5,10,15,20],sounds:['generated','silent']},
          {id:'motion',name:'Motion',ready:true,seconds:[5],sounds:['silent']},
          {id:'alt',name:'Studio',ready:true,seconds:[5,10,20],sounds:['generated','silent']}],
  normal:{image:'klein4',video:'sound',seconds:10,sound:'generated'},
  unrestricted:{image:'klein9',video:'alt',seconds:20,sound:'silent',promptMode:'review'}
 };
 engine={...engine,ready:true,profiles:{active:'normal',normal:'main',unrestricted:'alternate'},media:catalog};
 S.caps={documents:[],analysis_packages:[],ocr_languages:[]};
 const team={mode:'on',status:'working',agents:[{role:'Reader <img>',status:'complete',tools:['reading'],usage:{input:120,output:25,requests:1}},{role:'Reviewer',status:'working',tools:0}]};
 const originalPost=post;
 let defaultsSaved,working=false;
 post=async(k,data)=>{
  if(k==='status')return engine;
  if(k==='preferences')return {...S.preferences,...data};
  if(k==='media'){defaultsSaved=data;return {...catalog,...data}}
  if(working&&k==='detail')return {id:'demo',title:'Demo',leaf:data.leaf,current_id:data.leaf,leaves:[],messages:[{...original,trace:{},attachments:[]}]};
  if(working&&k==='job')return {done:false,chat:'demo',user:'prompt',text:'',stage:'Checking',team};
  return originalPost(k,data)
 };
 const change=(id,value)=>{const control=$(id);control.value=value;control.dispatchEvent(new Event('change'))};
 updateSend();
 check($('agentLabel').textContent==='Auto agents','automatic agents by default');
 $('agentMode').click();content.querySelector('[data-agents="on"]').click();await wait(15);
 check(S.preferences.agents==='on'&&$('agentLabel').textContent==='Agents on','composer agent preference');
 within($('composerMeta'));within($('composerOptions'));
 await settings('Tools');
 check($('agentSetting').value==='on','shared agent setting');
 change('agentSetting','auto');find(content,'Save defaults').click();await wait(15);
 check(S.preferences.agents==='auto','agent defaults saved');
 videoMode();check(!$('renderOptions').hidden&&$('renderModel').textContent.includes('Cinema')&&$('renderDuration').textContent==='10 s'&&$('renderSound').textContent==='Sound','mode video defaults');
 check($('renderPromptMode').textContent==='Original','no silent rewrite on older installs');
 within($('composerMeta'));within($('renderOptions'));
 $('renderPromptMode').click();
 check($('draftPromptMode').options.length===3&&$('draftPromptMode').value==='original','draft prompt selector');
 change('draftPromptMode','enhanced');
 check($('draftPromptModeHelp').textContent.includes('immediately'),'enhancement notice');
 check($('draftSeconds').options.length===4&&$('draftSound').value==='generated','available clip options');
 change('draftSeconds','20');change('draftSound','silent');change('draftVideo','alt');
 check($('draftSeconds').value==='20'&&$('draftSound').value==='silent','switching compatible engines preserves unsaved choices');
 change('draftVideo','motion');
 check($('draftSeconds').value==='5'&&$('draftSound').value==='silent'&&$('draftSound').disabled,'silent-only model');
 change('draftVideo','sound');check($('draftSeconds').value==='20','restored draft clip length');$('applyRender').click();
 const savedKey=composerKey;switchDraft('different');check($('renderOptions').hidden&&!renderDraft,'independent draft options');
 switchDraft(savedKey);check($('renderDuration').textContent==='20 s'&&$('renderSound').textContent==='Silent','options survive chat switch');
 draft.value='Tilt up';fit();await send();
 let sentClip=sent.at(-1);
 check(sentClip.promptMode==='enhanced','video prompt override survives navigation');
 check(sentClip.videoEngine==='sound'&&sentClip.videoSeconds===20&&sentClip.videoSound==='silent'&&!('imageEngine' in sentClip),'video settings payload');
 check(!renderDraft&&!videoShape,'cleared used clip settings');
 await selectMedia('video',{original:{...original,trace:{...original.trace,videoEngine:'motion',videoSeconds:5,videoSound:'silent'}}});
 check($('renderModel').textContent==='Motion'&&$('renderDuration').textContent==='5 s'&&hasImage(),'restore saved clip and image');
 await send('prompt');check(!('videoEngine' in sent.at(-1))&&!('videoSound' in sent.at(-1))&&renderDraft.video==='motion','retry uses server snapshot');
 check(!('promptMode' in sent.at(-1)),'retry uses saved prompt policy');
 imageMode();$('renderModel').click();
 check($('draftImage').options[2].disabled&&$('draftImage').options[3].disabled,'edit restrictions and missing assets');
 change('draftImage','klein9');change('draftPromptMode','review');$('applyRender').click();
 check($('renderPromptMode').textContent==='Review','image prompt label');
 await send();
 check(sent.at(-1).promptMode==='review','image prompt override');
 check(sent.at(-1).imageEngine==='klein9'&&!('videoEngine' in sent.at(-1))&&!('videoSeconds' in sent.at(-1)),'image-specific settings payload');
 engine.profiles.active='unrestricted';videoMode();
 check($('renderPromptMode').textContent==='Review','other mode prompt default');
 check($('renderModel').textContent==='Studio'&&$('renderDuration').textContent==='20 s'&&$('renderSound').textContent==='Silent','other mode defaults');
 $('attachments').querySelector('.media-chip button').click();
 await settings('Media');within(content);check($('normalImage').value==='klein4'&&$('unrestrictedImage').value==='klein9','distinct image defaults');
 check($('normalPromptMode').value==='original'&&$('unrestrictedPromptMode').value==='review','independent prompt defaults');
 if(innerWidth<=820){
  check(!$('normalImage').offsetWidth&&$('unrestrictedImage').offsetWidth,'mobile defaults open at current mode');
  content.querySelector('.render-tabs [data-mode="normal"]').click();
  check($('normalImage').offsetWidth&&!$('unrestrictedImage').offsetWidth,'switch media settings without switching chat model')
 }
 change('normalVideo','motion');change('unrestrictedSeconds','10');change('unrestrictedSound','generated');
 change('normalPromptMode','review');change('unrestrictedPromptMode','enhanced');
 $('saveMedia').click();await wait(15);
 check(defaultsSaved.normal.promptMode==='review'&&defaultsSaved.unrestricted.promptMode==='enhanced','save distinct prompt defaults');
 check(defaultsSaved.normal.video==='motion'&&defaultsSaved.normal.seconds===5&&defaultsSaved.normal.sound==='silent'&&defaultsSaved.unrestricted.seconds===10&&defaultsSaved.unrestricted.sound==='generated','save engine-compatible defaults');
 engine.media.unrestricted.image='missing';
 imageMode();draft.value='A landscape';fit();
 const beforeOffline=sent.length;await send();
 check(sent.length===beforeOffline&&$('renderModel').textContent==='Choose model','never switch away from missing weights silently');
 await settings('Media');$('saveMedia').click();await wait(15);
 check(defaultsSaved.unrestricted.image==='missing','do not overwrite unavailable model selections');
 $('renderModel').click();change('draftImage','klein9');$('applyRender').click();
 check($('renderModel').textContent==='FLUX.2 Klein 9B','explicitly choose a replacement engine');
 $('attachments').querySelector('.media-chip button').click();
 working=true;draft.value='Explain this';fit();const pending=send();
 for(let n=0;n<50&&!document.querySelector('.agent-report');n++)await wait(10);
 const live=document.querySelector('.agent-report');
 check(live?.textContent.includes('Working')&&live.textContent.includes('120 in')&&!live.querySelector('img'),'live text-only agent report');
 working=false;await pending;
 check(!('promptMode' in sent.at(-1)),'implicit prompt mode comes from the server');
 check(!('videoSeconds' in sent.at(-1))&&!('imageEngine' in sent.at(-1))&&!('videoSound' in sent.at(-1))&&!('videoEngine' in sent.at(-1)),'automatic routing uses server defaults');
 const report=addTurn({...reply,attachments:[],trace:{team:{...team,status:'complete'}}});
 check(report.querySelector('.agent-report summary').textContent.includes('2 agents')&&report.textContent.includes('Reviewer'),'saved agent activity');
 // Exercise only the UI and mocked payloads. These catalog entries contain no model files.
 engine.media.videos.push({id:'wan14',name:'Wan 2.2 A14B',sourceOnly:true,ready:true,seconds:[5],sounds:['silent']});
 const offered=(id,value)=>[...$(id).options].find(o=>o.value===value);
 await settings('Media');
 for(const profile of ['normal','unrestricted']){
  if(!desktop)content.querySelector('.render-tabs [data-mode="'+profile+'"]').click();
  check(!offered(profile+'Video','wan14'),'animation-only model excluded for plain video prompts');
  check(!offered(profile+'SourceImage','draft')&&offered(profile+'SourceImage','missing').disabled,'incompatible or unavailable editors excluded');
  check(!$(profile+'SourceImage').value&&!$(profile+'SourceVideo').value&&
        offered(profile+'SourceImage','').textContent==='Same as image model'&&
        offered(profile+'SourceVideo','').textContent==='Same as video model','old profiles follow main models');
  check(['klein4','klein9'].every(id=>!offered(profile+'SourceImage',id).disabled)&&
        !offered(profile+'SourceVideo','wan14').disabled,'Klein editors and animation choices available for each mode');
  change(profile+'SourceImage',profile==='normal'?'klein9':'klein4');change(profile+'SourceVideo','wan14');
  check($(profile+'SourceVideoHint').textContent.includes('5 seconds long and silent'),'source video limits explained');
  within(content)
 }
 change('unrestrictedImage','klein9');
 change('normalVideo','sound');change('normalSeconds','10');change('normalSound','generated');
 change('unrestrictedSourceImage','');change('unrestrictedSourceVideo','');
 $('saveMedia').click();await wait(15);
 check(Object.values(defaultsSaved).every(profile=>Object.keys(profile).sort().join(',')==='image,promptMode,seconds,sound,sourceImage,sourceVideo,video'),'only writable media options saved');
 await settings('Media');
 check($('normalSourceImage').value==='klein9'&&$('unrestrictedSourceImage').value===''&&
       $('normalSourceVideo').value==='wan14'&&$('unrestrictedSourceVideo').value==='','independent reference settings restored');
 close();
 check(engine.profiles.active==='unrestricted'&&defaultsSaved.normal.sourceImage==='klein9'&&defaultsSaved.normal.sourceVideo==='wan14'&&
       defaultsSaved.unrestricted.sourceImage===''&&defaultsSaved.unrestricted.sourceVideo==='','source choices are independent by mode');
 check(defaultsSaved.normal.image==='klein4'&&defaultsSaved.normal.video==='sound'&&defaultsSaved.normal.seconds===10&&defaultsSaved.normal.sound==='generated','reference constraints do not change regular defaults');
 engine.profiles.active='normal';imageMode();$('renderModel').click();
 check($('draftImage').value==='klein4','plain draft uses the text-to-image choice');close();
 addFile(chatFile(source));check($('renderModel').textContent==='FLUX.2 Klein 9B','reference uses independently selected editor');
 $('renderModel').click();
 check($('draftImage').value==='klein9'&&!offered('draftImage','klein4').disabled,'Klein editors available for a single reference');
 $('applyRender').click();
 $('attachments').querySelector('[aria-label="Remove"]').click();
 check($('renderModel').textContent==='FLUX.2 Klein 4B','removing reference deactivates source override');
 addFile(chatFile(source));draft.value='Add a cloud';fit();await send();
 check(sent.at(-1).imageEngine==='klein9'&&sent.at(-1).promptMode==='review'&&sent.at(-1).files[0].id===source.id,'attached image uses selected editor');
 // Exercise a new optional editor through the same inventory and controls as all other models.
 const omni={id:'omni8',name:'Qwen Image 2.1 · Omni Turbo',sourceOnly:false,ready:false,edit:false,maxImages:4};
 engine.media.images.push(omni);
 const profiles=['normal','unrestricted'];
 const originalDefaults=Object.fromEntries(profiles.map(profile=>[profile,{...engine.media[profile]}]));
 await settings('Media');
 for(const profile of profiles){
  check(offered(profile+'Image',omni.id).disabled&&!offered(profile+'SourceImage',omni.id),'uninstalled editor cannot be selected');
  check($(profile+'Image').value===originalDefaults[profile].image&&$(profile+'SourceImage').value===originalDefaults[profile].sourceImage,
        'optional entry preserves the mode defaults')
 }
 close();omni.ready=omni.edit=true;
 async function saveImageModels(profile,image,editor){
  await settings('Media');
  const other=profile==='normal'?'unrestricted':'normal';
  const otherBefore={...engine.media[other]};
  for(const key of ['Image','SourceImage']){
   const option=offered(profile+key,omni.id);
   check(option&&!option.disabled&&option.textContent===omni.name,'optional model in both selectors for '+profile)
  }
  change(profile+'Image',image);change(profile+'SourceImage',editor);
  check($(profile+'SourceImageHint').textContent.includes('4 reference images'),'reference limit from the selected editor');
  within(content);$('saveMedia').click();await wait(15);
  check(defaultsSaved[profile].image===image&&defaultsSaved[profile].sourceImage===editor,'save selected defaults for '+profile);
  check(Object.keys(otherBefore).every(key=>defaultsSaved[other][key]===otherBefore[key]),'other mode retains its settings');
  check(engine.profiles.active===profile,'save does not switch the active model profile')
 }
 async function exerciseOmni(profile,count,override=false){
  const before=sent.length,refs=Array.from({length:count},(_,i)=>'input-'+(i+1));
  imageMode();
  for(const id of refs)check(addFile(chatFile({...source,id})),'accepted reference '+id);
  $('renderModel').click();
  check(!offered('draftImage',omni.id).disabled,'draft supports '+count+' references');
  if(override)change('draftImage',omni.id);
  else check($('draftImage').value===omni.id,'profile choice applied to draft');
  $('applyRender').click();
  check($('renderModel').textContent===omni.name&&$('renderModel').getAttribute('aria-label').includes(omni.name),'full selected model name available');
  within($('renderOptions'));within($('composer'));
  const input=[profile,source.prompt,count,'✓'].join(' · ');
  draft.value=input;fit();
  if(override){
   omni.ready=false;await send();
   check(sent.length===before&&draft.value===input&&files.length===count,'unavailable draft model preserves prompt and inputs');
   omni.ready=true
  }
  await send();
  const payload=sent.at(-1);
  check(sent.length===before+1&&payload.picture&&!payload.video&&payload.imageEngine===omni.id&&
        payload.expectedProfile===profile&&payload.promptMode===originalDefaults[profile].promptMode,'selected editor and mode only');
  check(payload.text===input&&payload.files.map(f=>f.id).join(',')===refs.join(',')&&
        !('editRegion' in payload)&&!('videoEngine' in payload),'unchanged prompt and ordered references');
  check(!renderDraft&&!picture&&!files.length,'submitted image options cleared')
 }
 for(const profile of profiles){
  engine.profiles.active=profile;
  const prior=originalDefaults[profile];
  await saveImageModels(profile,omni.id,'');
  await exerciseOmni(profile,0);await exerciseOmni(profile,1);
  await saveImageModels(profile,prior.image,omni.id);
  await exerciseOmni(profile,profile==='normal'?2:3);
  await saveImageModels(profile,prior.image,prior.sourceImage);
  await exerciseOmni(profile,4,true);
  check(Object.keys(prior).every(key=>engine.media[profile][key]===prior[key]),'draft override leaves settings intact')
 }
 engine.profiles.active='normal';
 // Queue several synthetic picker/paste/drop batches while the first is blocked.
 const intake=post,received=[],pendingNames=()=>files.map(f=>f.id).join(',');
 const exampleFile=id=>new File(['offline'],id+'.png',{type:'image/png'});
 const numbers=scope=>[...scope.querySelectorAll('.photo-number')].map(t=>t.textContent).join(',');
 let unblock;
 post=async(k,data,name)=>{
  if(k!=='upload')return intake(k,data,name);
  received.push(name);
  if(name==='first.png')await new Promise(r=>unblock=r);
  if(name==='failure.png')throw Error('Synthetic upload failure');
  return {id:name.split('.')[0],name,mime:data.type,kind:'upload'}
 };
 imageMode();$('add').click();find(content,'Attach reference images').click();
 check($('uploads').multiple&&$('uploads').accept.includes('image/'),'multi-photo file picker');
 const firstBatch=$('uploads').onchange({target:{files:[exampleFile('first'),exampleFile('second')]}});
 draft.onpaste({clipboardData:{files:[exampleFile('third')]},preventDefault(){}});
 const drop=new Event('drop',{bubbles:true,cancelable:true});
 Object.defineProperty(drop,'dataTransfer',{value:{types:['Files'],files:[exampleFile('fourth')]}});
 document.body.dispatchEvent(drop);
 await upload([exampleFile('rejected')]);
 check(drop.defaultPrevented&&uploadsInFlight===4&&$('send').disabled&&received.length===1&&$('hint').textContent.includes('4 files'),'all pending slots reserved');
 unblock();await firstBatch;await uploadTail;
 check(received.length===4&&!uploadsInFlight&&pendingNames()==='first,second,third,fourth','overlapping batches retain order');
 check(numbers($('attachments'))==='1,2,3,4'&&!find($('attachments'),'Select area')&&$('pictureShape').value==='auto','numbered whole-image edit');
 check($('renderModel').textContent==='FLUX.2 Klein 9B'&&engine.media.normal.sourceImage==='klein9','multi-image draft preserves selected editor');
 $('renderModel').click();
 check(['klein4','klein9','omni8'].every(id=>!offered('draftImage',id).disabled),'all installed editors accept four references');
 change('draftImage','klein4');$('applyRender').click();
 check(engine.media.normal.sourceImage==='klein9','multi-image override is draft-only');
 within($('attachments'));within($('composer'));
 check(!addFile(chatFile(source))&&files.length===4,'attachment reuse respects photo cap');
 videoMode();check(picture&&!videoShape&&files.length===4,'cannot turn several inputs into a video');
 const removePhoto=index=>$('attachments').querySelectorAll('[aria-label="Remove"]')[index].click();
 removePhoto(1);removePhoto(2);
 check(pendingNames()==='first,third'&&numbers($('attachments'))==='1,2','removed references renumbered');
 draft.value='Synthetic two-image edit';fit();await send();
 check(sent.at(-1).files.map(f=>f.id).join(',')==='first,third'&&sent.at(-1).imageEngine==='klein4'&&!('editRegion' in sent.at(-1)),'ordered image edit honors draft model');
 const twoPhotos={...original,content:'Synthetic reference set',trace:{picture:true,sourceImage:true,sourceImageCount:2,imageEngine:'klein9'},
                  attachments:[{...source,id:'b'}, {...source,id:'a'}]};
 const numberedTurn=addTurn(twoPhotos);
 check(numbers(numberedTurn)==='1,2'&&numberedTurn.querySelectorAll('.user-thumbnails .image-card').length===2,'ordered saved reference thumbnails');
 find(numberedTurn,'Edit prompt').click();
 check(pendingNames()==='b,a'&&$('renderModel').textContent==='FLUX.2 Klein 9B','edit prompt keeps both references and renderer');
 await send();
 const previousMessages=chat.messages;chat.messages=[twoPhotos];
 const imageReply=addTurn({...reply,trace:{picture:true},attachments:[source]});
 const lookup=addTurn({...reply,trace:{photoLookup:true},attachments:[source],html:'<p>Test photo · <a href="https://example.invalid/">Source</a></p>'});
 check(lookup.querySelectorAll('.image-card').length===1&&lookup.querySelector('.image-card + .body a')?.rel.includes('noreferrer')&&
       lookup.querySelector('.photo-caption')&&!find(lookup,'Reuse prompt'),'lookup places one photo above linked caption');
 check(imageReply.querySelector('.image-card + .body')&&!imageReply.querySelector('.photo-caption'),'generated image appears above its summary');
 find(imageReply,'Reuse prompt').click();
 check(pendingNames()==='b,a'&&draft.value===twoPhotos.content,'image result reuses ordered references');
 await send();
 const refinement={...original,content:'Refine the result',attachments:[],trace:{
  workflowPlan:{steps:['edit']},historyIds:['src','a'],sourceImageCount:2}};
 chat.messages=[twoPhotos,{...reply,attachments:[source]},refinement];
 await selectMedia('picture',{original:refinement});
 check(pendingNames()==='src,a'&&draft.value===refinement.content&&!picture,'reuse finds implicit sources in order');
 chat.messages=previousMessages;
 await send();
 await selectMedia('picture',{original:{...twoPhotos,attachments:[source]}});
 check(!picture&&!files.length,'incomplete sets cannot be partially reused');
 await selectMedia('picture',{original:{...saved,trace:{...saved.trace,imageEngine:'klein9'}}});
 await upload([exampleFile('extra')]);
 check(files.length===1&&near(activeArea())&&!addFile({...reference,id:'extra'}),'selected-area edits remain single-image');
 await send();
 const mixed=[exampleFile('x'),new File(['offline'],'document.txt',{type:'text/plain'}),...['y','z','p','q','r','s'].map(exampleFile)];
 await upload(mixed);await upload([exampleFile('ninth')]);
 check(!picture&&!videoShape&&files.length===8&&numbers($('attachments'))==='1,2,3,4,5,6,7','normal chat supports eight mixed files');
 draft.value='Synthetic mixed input';await send();
 check(sent.at(-1).files.length===8&&!('imageEngine' in sent.at(-1)),'mixed chat stays implicit');
 await upload([exampleFile('failure'),exampleFile('after')]).catch(()=>{});
 check(!files.length&&!uploadsInFlight&&!received.includes('after.png'),'failed upload releases remaining slots');
 post=intake;
 videoMode();$('renderModel').click();check(!offered('draftVideo','wan14'),'plain draft excludes reference video model');close();
 $('add').click();find(content,'Attach a reference image').click();check(!$('uploads').multiple,'video picker limits input to one image');
 addFile(chatFile(source));check($('renderModel').textContent==='Wan 2.2 A14B'&&$('renderDuration').textContent==='5 s'&&$('renderSound').textContent==='Silent','animation respects source-only limits');
 $('renderModel').click();
 check($('draftVideo').value==='wan14'&&$('draftSeconds').disabled&&$('draftSound').disabled,'source video locks duration and sound');
 change('draftVideo','sound');check(!$('draftSound').disabled&&!$('draftSeconds').disabled,'a compatible source model can use other choices');
 change('draftVideo','wan14');$('applyRender').click();
 $('attachments').querySelector('[aria-label="Remove"]').click();
 check($('renderModel').textContent.includes('Cinema')&&$('renderDuration').textContent==='10 s'&&$('renderSound').textContent==='Sound','regular video settings restored without reference');
 addFile(chatFile(source));draft.value='Move the cloud';fit();await send();
 check(sent.at(-1).videoEngine==='wan14'&&sent.at(-1).videoSeconds===5&&sent.at(-1).videoSound==='silent','reference uses capped animation settings');
 draft.value='Continue from that image';fit();await send();
 check(!('imageEngine' in sent.at(-1))&&!('videoEngine' in sent.at(-1))&&!sent.at(-1).files.length,'implicit prior-image requests stay server-routed');
 engine.profiles.active='unrestricted';imageMode();addFile(chatFile(source));
 check($('renderModel').textContent==='FLUX.2 Klein 9B','blank source preference follows standard image model');
 videoMode();check($('renderModel').textContent==='Studio','blank source video preference follows regular model');
 $('attachments').querySelector('[aria-label="Remove"]').click();$('attachments').querySelector('.media-chip button').click();
 engine.media.videos.push({id:'fastwan',name:'Earlier video',ready:true,seconds:[5],sounds:['silent']});
 const exported={id:'copy',name:'copy.pdf',mime:'application/pdf',available:true};
 await selectMedia('video',{original:{...original,attachments:[exported,source]}});
 check($('renderPromptMode').textContent==='Original','legacy prompts never acquire automatic enhancement');
 const savedPolicy=engine.media.unrestricted.promptMode;
 engine.media.unrestricted.promptMode='review';
 check(restoredRender({...original.trace,promptMode:'enhanced'}).promptMode==='review','reusing an older prompt respects review');
 engine.media.unrestricted.promptMode=savedPolicy;
 check($('renderModel').textContent==='Earlier video'&&$('renderDuration').textContent==='5 s'&&$('renderSound').textContent==='Silent','legacy video settings');
 check(files.length===1&&files[0].id===source.id,'exported document ignored on reuse');
 await send();
 check(sent.at(-1).videoEngine==='fastwan'&&sent.at(-1).videoSeconds===5&&sent.at(-1).videoSound==='silent','legacy video settings sent');
 await selectMedia('picture',{original:{...saved,attachments:[source,exported]}});
 check($('renderModel').textContent==='FLUX.2 Klein 4B'&&near(activeArea()),'legacy image selection and renderer');
 await send();check(sent.at(-1).imageEngine==='klein4','legacy image settings sent');
 await selectMedia('video',{original:{...original,attachments:[exported]}});
 check(!videoShape&&!files.length,'export cannot substitute for an absent image');
 await selectMedia('video',{original:{...original,attachments:[source,{...source,id:'other'}]}});
 check(!videoShape&&!files.length,'cannot guess between two possible source images');
 await selectMedia('video',{original:{...original,attachments:[exported],trace:{video:true}}});
 check(videoShape&&!files.length,'exported bare prompt stays text-only');
 const branch=composerKey;
 addFile({...source,kind:'upload',id:'consumed'});
 const sending=send();
 switchDraft('other-branch');draft.value='Separate unsent draft';
 await sending;
 check(draft.value==='Separate unsent draft','a late response does not touch the new draft');
 switchDraft(branch);
 check(!draft.value&&!files.length&&!videoShape&&!renderDraft,'submitted draft is cleared after navigating away');
 draft.value='First message';addFile({...source,kind:'upload',id:'used'});
 const second=send();
 draft.value='Edited while waiting';addFile({...source,kind:'upload',id:'later'});
 switchDraft('other-branch');await second;switchDraft(branch);
 check(draft.value==='Edited while waiting'&&files.length===1&&files[0].id==='later','clear consumed uploads but preserve edits before acknowledgment');
 const beforeFailure=post;
 post=async(k,data)=>{if(k==='send')throw Error('Rejected');return beforeFailure(k,data)};
 const rejected=send().catch(e=>e.message);switchDraft('other-branch');
 check(await rejected==='Rejected','synthetic rejection');
 switchDraft(branch);post=beforeFailure;
 check(draft.value==='Edited while waiting'&&files[0]?.id==='later','failed requests preserve inactive drafts');
 // Simulate reconnecting to an active job and a second client changing its review.
 const reviewPost=post,approvals=[];
 let reviewState,finishApproval,cancelled=0,reviewPolls=0;
 const proposal={token:'current',original:'Pan up <tag>',proposed:'Pan up slowly <b>across</b>'};
 post=async(k,data)=>{
  if(k==='job'){reviewPolls++;return {...reviewState}}
  if(k===(desktop?'approve-media':'approve_media')){
   approvals.push(data);
   if(approvals.length===1)throw Error('Approval failed <b>temporarily</b>');
   if(approvals.length===2)return new Promise(resolve=>finishApproval=resolve);
   return {ok:true}
  }
  if(k==='stop'){cancelled++;reviewState.done=true;return {}}
  return reviewPost(k,data)
 };
 async function until(fn,label){
  for(let n=0;n<150&&!fn();n++)await wait(15);
  check(fn(),label)
 }
 async function resumeReview(promptReview){
  reviewState={id:'review-job',chat:'demo',user:'prompt',picture:true,done:false,promptReview,text:''};
  job=reviewState.id;await openChat('demo','prompt');mediaJob=jobType(reviewState);
  const pending=follow(job);
  await until(()=>$('reviewPrompt'),'active review restored');
  return {pending}
 }
 const resumed=await resumeReview(proposal);
 const editor=$('reviewPrompt'),pane=editor.closest('.prompt-review'),generate=find(pane,'Generate');
 check(editor.value===proposal.proposed&&pane.querySelector('.review-original p').textContent===proposal.original&&
       !pane.querySelector('tag,b')&&pane.textContent.includes('15 minutes'),'review includes original and safe editable proposal');
 check($('approvals').contains(pane)&&pane.getBoundingClientRect().bottom<=$('composer').getBoundingClientRect().top+1,'approval above composer');
 within(pane);within(pane.querySelector('.review-actions'));within($('messages'));
 editor.value='   ';editor.dispatchEvent(new Event('input'));check(generate.disabled,'blank approval rejected');
 editor.value='x'.repeat(16001);editor.dispatchEvent(new Event('input'));check(generate.disabled,'prompt length limit');
 editor.value='The edited prompt';editor.dispatchEvent(new Event('input'));
 const lastPoll=reviewPolls;
 await until(()=>reviewPolls>lastPoll,'review repolled');
 check($('reviewPrompt')===editor&&editor.value==='The edited prompt','polling preserves edits');
 await fresh(false);
 check(!$('returnToReview').hidden&&!$('reviewPrompt'),'review hidden outside corresponding chat');
 generate.click();check(!approvals.length,'detached review cannot be accepted');
 $('returnToReview').click();
 await until(()=>$('reviewPrompt')===editor,'review returns after navigation');
 check(editor.value==='The edited prompt'&&$('returnToReview').hidden,'review unaffected by changing chats');
 generate.click();await wait(20);
 check(!generate.disabled&&$('reviewPromptError').textContent.includes('<b>')&&!pane.querySelector('b'),'recoverable approval error');
 generate.click();generate.click();
 check(approvals.length===2&&approvals[1].id===job&&approvals[1].token==='current'&&approvals[1].text===editor.value&&editor.readOnly,'one approval for two clicks');
 const nextReview={...proposal,token:'next',proposed:proposal.original,warning:'Unavailable <b>offline</b>'};
 reviewState.promptReview=nextReview;
 await until(()=>$('reviewPrompt')&&$('reviewPrompt')!==editor,'replacement challenge');
 finishApproval({ok:true});await wait(20);
 const next=$('reviewPrompt').closest('.prompt-review');
 check(next.querySelector('.review-warning').textContent===nextReview.warning&&!next.querySelector('b'),'warning rendered as plain text');
 $('reviewPrompt').value='Do not approve this version';find(next,'Use original').click();await wait(20);
 check(approvals.length===3&&approvals[2].token==='next'&&approvals[2].text===proposal.original&&!$('reviewPrompt'),'original shortcut approves original text');
 const acceptedPoll=reviewPolls;
 await until(()=>reviewPolls>acceptedPoll,'polled after approval');
 check(!$('reviewPrompt')&&document.querySelector('.media-progress')&&approvals.length===3,'old poll does not bring back approval');
 reviewState.done=true;await resumed.pending;
 const freshReview=await resumeReview(proposal);
 const abandon=find($('approvals').querySelector('.prompt-review'),'Cancel');abandon.click();abandon.click();
 await freshReview.pending;
 check(cancelled===1&&approvals.length===3&&!job&&!$('reviewPrompt'),'cancel without generating');
 for(const promptMode of ['enhanced','review']){
  const used=addTurn({...reply,attachments:[],trace:{promptMode,renderPrompt:proposal.proposed}});
  const details=used.querySelector('.render-prompt');
  check(details.querySelector('p').textContent===proposal.proposed&&!details.querySelector('b')&&find(details,'Copy prompt'),'inspectable literal sent prompt')
 }
 check(!addTurn({...original,trace:{promptMode:'review',renderPrompt:'private'}}).querySelector('.render-prompt'),'original chat message untouched');
 return 'PASS'
}
exercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""

class TestMediaUI(unittest.TestCase):
    def test_composer(self):
        try:
            import gi
            gi.require_version('Gtk','3.0')
            gi.require_version('WebKit2','4.1')
            from gi.repository import GLib, Gtk, WebKit2
        except (ImportError, ValueError):
            self.skipTest("GTK and WebKitGTK are required")
        if not Gtk.init_check()[0]:
            self.skipTest("A graphical session is required")
        page=(ROOT/'index.html').read_text()
        page=re.sub(r'<link [^>]+>|<script [^>]+></script>','',page)
        policy="<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:\">"
        page=page.replace('<head>','<head>'+policy+'<style>'+(ROOT/'ui.css').read_text()+'</style>')
        script='\n'.join((ROOT/name).read_text() for name in ('viewer.js','composer.js'))+'\n'
        script+=(ROOT/'ui.js').read_text().split('\nboot().catch')[0]
        page=page.replace('</body>','<script>'+script+'\n'+SCENARIO+'</script></body>')
        for width in (340,1120):
            with self.subTest(width=width):
                win=Gtk.OffscreenWindow()
                win.set_default_size(width,820)
                web=WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
                web.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
                win.add(web)
                win.show_all()
                loop=GLib.MainLoop()
                result=[]
                def done(view,res,*_):
                    value=view.evaluate_javascript_finish(res).to_string()
                    if value:
                        result.append(value)
                        loop.quit()
                def poll():
                    web.evaluate_javascript("window.result||''",-1,None,None,None,done,None)
                    return True
                web.load_html(page.replace('<script>',f'<script>window.testWidth={width};'),None)
                timer=GLib.timeout_add(100,poll)
                timeout=GLib.timeout_add_seconds(24,lambda:(loop.quit(),True)[1])
                try:
                    loop.run()
                    self.assertEqual(result,['PASS'])
                finally:
                    GLib.source_remove(timer)
                    GLib.source_remove(timeout)
                    win.destroy()

if __name__=='__main__':
    unittest.main()
