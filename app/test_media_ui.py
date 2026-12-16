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
  thumb.click();const editor=content.querySelector('.edit-surface');
  const photo=editor.querySelector('img');for(let n=0;n<40&&!photo.src;n++)await wait(10);
  await photo.decode();check(photo.naturalHeight===200,'screenshot full preview');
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
 check(find(content,'Done')&&find(content,'Use point').hidden,'preview without a selection');
 const map=content.querySelector('.edit-surface');map.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight'}));
 find(content,'Use point').click();
 check(draft.value.includes('55% from the left')&&draft.value.includes('Untouched unsent edit')&&picture,'editable point');
 $('pictureShape').value='landscape';$('pictureShape').dispatchEvent(new Event('change'));
 await send();
 check(sent.at(-1).picture&&!sent.at(-1).video&&sent.at(-1).pictureShape==='landscape'&&sent.at(-1).files[0].id==='src','edit request');
 const reference=chatFile(source);
 draft.value='Change the hat to red.';fit();
 previewImage(reference);
 const surface=content.querySelector('.edit-surface'),img=surface.querySelector('img');
 img.src='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360"><rect fill="gray" width="640" height="360"/></svg>');
 await img.decode();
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
 find(content,'Clear area').click();check(outline.hidden&&find(content,'Use point').hidden&&!find(content,'Add to draft').hidden,'clear before accepting');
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
 find(content,'Add to draft').click();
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
  images:[{id:'one',name:'Canvas One',ready:true,edit:true},{id:'two',name:'Canvas Two',ready:true,edit:true},
          {id:'draft',name:'Sketch',ready:true,edit:false},{id:'missing',name:'Offline',ready:false,edit:true}],
  videos:[{id:'sound',name:'Cinema with synchronized sound',ready:true,seconds:[5,10,15,20],sounds:['generated','silent']},
          {id:'motion',name:'Motion',ready:true,seconds:[5],sounds:['silent']},
          {id:'alt',name:'Studio',ready:true,seconds:[5,10,20],sounds:['generated','silent']}],
  normal:{image:'one',video:'sound',seconds:10,sound:'generated'},
  unrestricted:{image:'two',video:'alt',seconds:20,sound:'silent',promptMode:'review'}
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
 change('draftImage','two');change('draftPromptMode','review');$('applyRender').click();
 check($('renderPromptMode').textContent==='Review','image prompt label');
 await send();
 check(sent.at(-1).promptMode==='review','image prompt override');
 check(sent.at(-1).imageEngine==='two'&&!('videoEngine' in sent.at(-1))&&!('videoSeconds' in sent.at(-1)),'image-specific settings payload');
 engine.profiles.active='unrestricted';videoMode();
 check($('renderPromptMode').textContent==='Review','other mode prompt default');
 check($('renderModel').textContent==='Studio'&&$('renderDuration').textContent==='20 s'&&$('renderSound').textContent==='Silent','other mode defaults');
 $('attachments').querySelector('.media-chip button').click();
 await settings('Media');within(content);check($('normalImage').value==='one'&&$('unrestrictedImage').value==='two','distinct image defaults');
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
 $('renderModel').click();change('draftImage','two');$('applyRender').click();
 check($('renderModel').textContent==='Canvas Two','explicitly choose a replacement engine');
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
 engine.media.images.push({id:'klein4',name:'Earlier image',ready:true,edit:true});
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
 check($('renderModel').textContent==='Earlier image'&&near(activeArea()),'legacy image selection and renderer');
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
  if(k==='approve-media'){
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
 const abandon=find($('messages').querySelector('.prompt-review'),'Cancel');abandon.click();abandon.click();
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
        script=(ROOT/'ui.js').read_text().split('\nboot().catch')[0]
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
