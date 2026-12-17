"""Offline WebKit checks for the chat sidebars. Uses fictional conversations only."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).parent
FIXTURE=r"""
const check=(condition,message)=>{if(!condition)throw Error(message)};
const clone=value=>JSON.parse(JSON.stringify(value));
const rowOf=id=>[...$('list').querySelectorAll('[data-id]')].find(row=>row.dataset.id===id);
let focused=false,declaredRead=[],deletes=[],rev=1,titles=[{id:'empty',title:'Title without messages'}];
document.hasFocus=()=>focused;
const sampleState={preferences:{web:'on',mode:'general',theme:'dark',agents:'auto',tools:true},projects:[{id:'p',name:'Home network',chats:4}],desktop:true,stats:{}};
const rows=[
 {id:'a',title:'Network notes',pinned:1},
 {id:'b',title:'Weekend itinerary',running:'run'},
 {id:'c',title:'Reading list',unread:true,unreadReply:'answer'},
 {id:'d',title:'How does local search work?'},
 {id:'e',title:'Compare two text editors'},
 {id:'f',title:'A long conversation name with a very long last word for clipping'},
 {id:'g',title:'Old draft',archived:1}
].map(item=>({source:'local',updated:1640995200,...item}));
const demoActivity=[{label:'Reading context',at:0.1},{label:'Searching the web',at:1.9},{label:'Reading public pages',at:3.1},{label:'Thinking',at:6.4},{label:'Writing',at:10.1},{label:'Saving reply',at:14.1}];
const demoTrace={seconds:14.23,usage:{input:1290,output:271,reasoning:105},tools:[],activity:demoActivity,model:'Local AI',web:{rounds:1,pagesRead:3}};
const demoTurns=[
 {id:'m1',role:'user',content:'What is stored on the computer?',created:1640995200},
 {id:'m2',role:'assistant',content:'Your chat history and attachments stay on this computer.',created:1640995210,trace:{model:'Local AI'}},
 {id:'ask',role:'user',content:'And what happens when I ask for a web search?',created:1640995260},
 {id:'answer',role:'assistant',created:1640995274,parent_id:'ask',trace:demoTrace,content:'The app finds pages relevant to your request and checks them before it replies.',html:'<p>The app finds pages relevant to your request and checks them before it replies. <a href="https://example.org/research">Read more</a></p>'}
];
post=async(key,d={})=>{
 if(key==='list')return clone({revision:String(rev),chats:rows.filter(r=>!d.q||r.title.includes(d.q)),missing:titles});
 if(key==='state')return clone(sampleState);
 if(key==='status')return engine;
 if(key==='desktop')return {mode:'ask'};
 if(key==='sidebar'){
  const watched=rows.find(r=>r.id===d.watch);
  return {revision:String(rev),exists:!!watched,title:watched?.title}
 }
 if(key==='detail')return clone({...rows.find(o=>o.id===d.id),leaf:d.leaf||'answer',current_id:'answer',leaves:[{id:'answer'}],messages:demoTurns,conversation_files:[{id:'file',name:'notes.md',mime:'text/markdown',available:true,size:512}]});
 if(key==='preferences'){Object.assign(sampleState.preferences,d);return clone(sampleState.preferences)}
 if(key==='edit'){
  const item=rows.find(o=>o.id===d.id);
  Object.assign(item,d);if('project' in d)item.project_id=d.project||null;
  rev++;return {ok:true}
 }
 if(key==='delete_chat'){check(d.confirm===true,'missing confirmation');deletes.push(d.id);rows.splice(rows.findIndex(x=>x.id===d.id),1);rev++;return {ok:true}}
 if(key==='remove_title'){check(d.confirm===true&&d.id==='empty','title-only request');titles=[];rev++;return {ok:true}}
 if(key==='mark_read'){
  declaredRead.push(d);const item=rows.find(x=>x.id===d.id);
  if(d.reply!==item.unreadReply)return {marked:false};
  item.unread=false;item.unreadReply=null;rev++;return {marked:true}
 }
 throw Error('Unexpected request '+key)
};
async function setupSample(){
 await state();engine={name:'Qwen4 35B · High',ready:true,voice:true,profiles:{active:'normal'}};
 window.ChatStats?.install(post,()=>chat);
 await fresh(false);await sidebar();await refresh();await openChat('d');await wait(80)
}
"""
SCENARIO=r"""
async function exerciseWorkflow(){
 const api=post,base={chat:'a',user:'task'},now=Date.now()/1000;
 const plan={id:'one',label:'Plan the request',model:'Local assistant',started:now-70,status:'running'};
 const image={id:'two',label:'Edit two images',model:'Image editor',started:now-62,status:'running'};
 const clip={id:'three',label:'Make a clip',model:'Video renderer',status:'pending'};
 const steps=[{...plan,status:'done',seconds:8},image,clip];
 const wf=steps=>({compound:true,steps});
 const prompt={id:'task',role:'user',content:'Combine the pictures and animate the result',created:1640995400};
 const still={id:'output1',mime:'image/png',name:'Still.png',available:true};
 const video={id:'output2',mime:'video/mp4',name:'Clip.mp4',available:true};
 prompt.trace={picture:true,video:true,workflowPlan:{steps:['edit','animate']}};
 demoTurns.push(prompt);
 job='work';await openChat('a','task');openInfo('activity');
 let count=0,card;
 post=async(key,d)=>{
  if(key!=='job')return api(key,d);
  if(count++===0)return {...base,stage:'Planning',workflow:wf([plan])};
  if(count===2){
   card=$('messages').querySelector('.workflow-card');
   check(card&&!card.open&&card.offsetHeight&&!sampleState.preferences.showThinking,'live steps independent of thinking setting');
   check(card.querySelector('.workflow-title').textContent==='Planning','initial planning progress');
   return {...base,picture:true,stage:'Rendering · step 3 of 8',workflow:wf(steps)}
  }
  if(count===3){
   check(card.isConnected&&!card.open&&card.querySelectorAll('li').length===3,'keep disclosure when plan expands');
   check(card.textContent.includes('Image editor')&&card.textContent.includes('step 3 of 8'),'current model and progress');
   check(card.textContent.includes('1m ')&&card.textContent.includes('8s'),'live and completed times');
   check($('panelLog')?.querySelectorAll('.workflow-step').length===3,'live activity panel');
   card.querySelector('summary').click();
   return {...base,video:true,stage:'Encoding',workflow:wf([steps[0],{...image,status:'done',seconds:62},
    {...clip,status:'running',started:now,detail:'<b>Preview</b> '+('longword'.repeat(10))}])}
  }
  check(card.open&&card.querySelector('[data-status="running"]').textContent.includes('Encoding'),'image to video transition');
  check(!card.querySelector('b')&&card.textContent.includes('<b>Preview</b>'),'model text stays inert');
  check(card.scrollWidth<=card.clientWidth+1&&$('panelLog').scrollWidth<=$('panelLog').clientWidth+1,'long step fits both views');
  check($('send').classList.contains('stop')&&!$('send').disabled&&mediaJob==='video','stop control follows transition');
  const trace={workflow:wf(steps.map(s=>({...s,status:'done',seconds:20}))),picture:true,video:true,seconds:60};
  demoTurns.push({id:'complete',parent_id:'task',role:'assistant',content:'The still and clip are ready.',trace,attachments:[still,video]});
  return {...base,done:true,reply:'complete'}
 };
 await follow('work');post=api;
 const result=$('messages').querySelector('[data-id="complete"]');
 const saved=result.querySelector('.workflow-card');
 check(!$('messages').querySelector('[data-id="task"]').textContent.includes('Edit prompt'),'no single-render edit for compound prompt');
 check(saved&&!saved.open&&saved.querySelector('summary').textContent==='Worked for 1m 00s','saved summary');
 check(result.querySelector('.video-card')&&result.querySelector('.image-card')&&!result.textContent.includes('Reuse prompt'),'independent workflow outputs');
 check($('panelLog')?.querySelectorAll('.workflow-step').length===3,'saved steps available in activity panel');
 closeInfo();
 saved.querySelector('summary').click();
 check(saved.open&&saved.querySelectorAll('[data-status="done"]').length===3,'review saved steps');
 const failure={id:'partial',parent_id:'task',role:'assistant',content:'The photo is ready. The clip failed.',attachments:[still],
   trace:{workflow:wf([steps[0],{...image,status:'failed',detail:'Could not finish'}, {...clip,status:'skipped'}])}};
 demoTurns.push(failure);await openChat('a','partial');
 const partial=$('messages').querySelector('[data-id="partial"]');
 check(partial.querySelector('.workflow-card').open&&partial.textContent.includes('Failed at step 2')&&partial.textContent.includes('Skipped'),'failed and skipped steps');
 check(partial.querySelector('.image-card'),'partial result still available');
 const again=[...partial.querySelectorAll('button')].find(b=>b.textContent==='Try again');
 let retry;
 post=async(k,d)=>{
  if(k==='send'){retry=d;return {...base,job:'retry'}}
  if(k==='job')return {...base,done:true,reply:'complete'};
  return api(k,d)
 };
 draft.value='A different draft';fit();await again.onclick();post=api;
 check(retry.autoModel===true,'automatic selection sent');
 check(retry.retry==='task'&&retry.files.length===0&&!retry.text&&draft.value==='A different draft','retry targets original turn only');
 check(!retry.video&&!retry.picture,'retry runs the plan instead of forcing one renderer');
 prompt.trace={picture:true,workflowPlan:{steps:['edit']}};
 demoTurns.push({...failure,id:'single',content:'Done',trace:{picture:true,workflow:{compound:false,steps:[{...image,status:'done',seconds:2}]}}});
 await openChat('a','single');
 check($('messages').querySelector('[data-id="single"]').textContent.includes('Reuse prompt'),'reuse preserved for single image result');
 demoTurns.push({id:'invalid',role:'assistant',content:'Unexecuted tool request.',parent_id:'task',created:1640995480,invalidToolReply:true});
 await openChat('a','invalid');
 const restore=[...$('messages').querySelectorAll('[data-id="invalid"] button')].find(x=>x.textContent==='Review original request');
 draft.value='Keep this draft';restore.click();check(draft.value==='Keep this draft','old action cannot overwrite draft');
 draft.value='';restore.click();check(draft.value===prompt.content&&!job,'recovery restores plain text without execution')
}
async function exerciseApprovals(){
 const api=post,base={chat:'a',user:'task'},now=Date.now()/1000;
 const prompt={token:'action',title:'Review action',description:'Read the project',command:'read <tag> '+('long'.repeat(60)),allowLabel:'Allow once',expires:now+120};
 const decisions=[];let i=0;
 job='test';await openChat('a','task');
 post=async(k,d)=>{
  if(k==='permission'){decisions.push(d);return {ok:true}}
  if(k!=='job')return api(k,d);
  if(i++===0)return {...base,permission:prompt};
  if(i===2){
   const card=$('approvals').querySelector('.permission-card');
   check(card.isConnected&&!card.querySelector('tag')&&card.querySelector('pre').textContent===prompt.command,'exact inert command');
   check(card.scrollWidth<=card.clientWidth+1&&card.getBoundingClientRect().bottom<=$('composer').getBoundingClientRect().top+1,'permission fits over composer');
   const accept=card.querySelector('.primary');
   accept.click();accept.click();await wait(20);
   check(decisions.length===1&&decisions[0].token==='action'&&decisions[0].allow&&decisions[0].id==='test','approve exact job only once');
   return {...base,command:prompt.command}
  }
  if(i===3){
   check(!$('approvals').childNodes.length&&$('messages').querySelector('.live-command')?.textContent===prompt.command,'current command displayed');
   return {...base,permission:{...prompt,token:'next'}}
  }
  const deny=$('approvals').querySelector('.permission-actions button');
  deny.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true,cancelable:true}));
  await wait(10);check(decisions.length===2&&!decisions[1].allow&&decisions[1].token==='next','Escape denies exact review');
  return {...base,done:true,reply:'complete'}
 };
 await follow('test');
 check(!$('approvals').childNodes.length&&!$('messages').textContent.includes(prompt.command),'command removed on completion');
 draft.value='Unsent text';fit();
 const inputs=[],access=[];
 let full=false;
 post=async(k,d)=>{
  if(k==='python'){
   inputs.push(d);
   return d.permissionToken?{output:'OK'}:{permission:{...prompt,command:d.code}}
  }
  if(k==='desktop'){
   if(!d.mode)return {mode:full?'full':'ask',defaultMode:'ask'};
   access.push(d);
   if(!d.permissionToken)return {permission:{...prompt,token:'full',title:'Full access',allowLabel:'Enable Full access'}};
   full=true;return {mode:'full'}
  }
  return api(k,d)
 };
 await pythonPanel();const code=content.querySelector('textarea'),run=content.querySelector('button.primary');
 code.value='print(1)';
 const pending=run.onclick();await wait(25);
 const action=$('approvals').querySelector('.permission-card');
 check(inputs.length===1&&inputs[0].inlineReview&&!modal.open&&action?.querySelector('pre').textContent===code.value,'Python review appears in chat');
 check(action.getBoundingClientRect().bottom<=$('composer').getBoundingClientRect().top+1&&$('send').disabled,'review above composer');
 check(document.activeElement===action.querySelector('button'),'deny focused initially');
 await send();check(!job&&draft.value==='Unsent text','pending review guards drafts');
 let blocked=false;
 try{await reviewedAction('python',{code:'print(2)'},run)}catch{blocked=true}
 check(blocked&&inputs.length===1,'only one manual action at a time');
 const approve=action.querySelector('.primary');approve.click();approve.click();
 await pending;
 check(inputs.length===2&&inputs[1].permissionToken==='action'&&inputs[1].allow&&inputs[1].code==='print(1)','same action confirmed once');
 check(modal.open&&content.querySelector('textarea')===code&&code.value==='print(1)'&&content.querySelector('pre').textContent==='OK','Python editor and result restored');
 await settings('Desktop');
 const fullOption=content.querySelector('input[value="full"]');
 fullOption.checked=true;
 const cancelled=$('desktopApply').onclick();await wait(25);
 const fullApproval=$('approvals').querySelector('.primary');
 check(!modal.open&&fullApproval?.textContent==='Enable Full access','Full access above composer');
 document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',cancelable:true}));
 await cancelled;fullApproval.click();
 check(modal.open&&access.length===1&&!fullOption.checked&&!full,'Escape restores current access and retires approval');
 fullOption.checked=true;
 const approved=$('desktopApply').onclick();await wait(25);
 $('approvals').querySelector('.primary').click();await approved;
 check(!modal.open&&full&&access.length===3&&access[2].permissionToken==='full'&&access[2].mode==='full'&&access[2].allow,'exact Full access action confirmed');
 check(draft.value==='Unsent text'&&!$('send').disabled,'draft and send restored');
 full=false;await pythonPanel();
 const abandoned=content.querySelector('button.primary').onclick();await wait(25);
 const stale=$('approvals').querySelector('.primary');
 await fresh(false);stale.click();await abandoned;
 check(!modal.open&&!$('approvals').childNodes.length&&inputs.length===3&&!manualReview,'navigation invalidates pending review');
 await openChat('a','complete');
 check(draft.value==='Unsent text','draft survives navigation during review');
 post=api
}

async function exerciseComposer(){
 const press=(key,opts={},node=draft)=>!node.dispatchEvent(new KeyboardEvent('keydown',{key,...opts,bubbles:true,cancelable:true}));
 const ctrl={ctrlKey:true},redo={ctrlKey:true,shiftKey:true};
 function edit(text,type='insertText'){
  draft.dispatchEvent(new InputEvent('beforeinput',{inputType:type,bubbles:true}));
  draft.setRangeText(text,draft.selectionStart,draft.selectionEnd,'end');
  draft.dispatchEvent(new InputEvent('input',{inputType:type,bubbles:true}))
 }
 const output=chat.messages.at(-1),suggest='Show an example using a short search query.';
 output.trace.suggestion=suggest;updateSend();
 check($('draftSuggestion').offsetHeight&&draft.value===''&&$('send').disabled,'prediction is separate from draft');
 check($('composer').offsetHeight<=56&&$('composer').scrollWidth<=$('composer').clientWidth+1,'prediction fits');
 check(!press('Enter',{isComposing:true})&&!press('Tab',{isComposing:true})&&!draft.value,'IME untouched');
 check(!press('Tab',{shiftKey:true}), 'back tab untouched');
 await settings('Composer');
 $('showPredictions').click();await wait(10);
 check(!sampleState.preferences.predictions&&!$('draftSuggestion').offsetHeight,'disable predictions');
 $('showPredictions').click();await wait(10);close();draft.focus();
 check(press('Tab')&&draft.value===suggest&&!job&&!$('draftSuggestion').offsetHeight,'accept prediction without sending');
 check(press('z',ctrl)&&!draft.value&&!$('draftSuggestion').offsetHeight,'undo leaves a clear composer');
 check(press('Z',redo)&&draft.value===suggest,'redo prediction');
 press('z',ctrl);
 edit('Keep this\ndraft.');
 draft.setSelectionRange(2,2);
 check(!press('ArrowUp')&&draft.value.includes('Keep'),'preserve multiline movement');
 draft.setSelectionRange(0,4);check(!press('ArrowUp'),'preserve selection');
 draft.setSelectionRange(0,0);check(!press('ArrowUp',{shiftKey:true}),'preserve extend-selection');
 check(press('ArrowUp')&&draft.value===demoTurns[2].content,'recall previous prompt from start');
 draft.setSelectionRange(0,0);
 check(press('ArrowUp')&&draft.value===demoTurns[0].content,'recall older prompt');
 check(press('ArrowDown')&&draft.value===demoTurns[2].content,'newer prompt');
 check(press('ArrowDown')&&draft.value==='Keep this\ndraft.'&&draft.selectionStart===0,'restore unsubmitted text and cursor');
 draft.setSelectionRange(5,9);
 let pasted=false;
 draft.onpaste({clipboardData:{files:[],getData:()=> 'that'},preventDefault(){pasted=true}});
 check(pasted,'replace selection once on paste');
 check(draft.value==='Keep that\ndraft.','paste at selection');
 check(press('z',ctrl)&&draft.value==='Keep this\ndraft.'&&draft.selectionStart===5&&draft.selectionEnd===9,'undo paste and restore selection');
 check(press('y',ctrl)&&draft.value==='Keep that\ndraft.','redo paste');
 const evt=new Event('paste',{bubbles:true,cancelable:true});
 Object.defineProperty(evt,'clipboardData',{value:{files:[],getData:()=>'\ntext'}});
 document.body.dispatchEvent(evt);
 check(evt.defaultPrevented&&draft.value==='Keep that\ntext\ndraft.','paste to composer when no input focused');
 press('z',ctrl);
 DraftControls.replace('Dictated text');press('z',ctrl);
 check(draft.value==='Keep that\ndraft.','undo application edits');
 const originalKey=composerKey;
 switchDraft('test:empty');
 check(press('z',ctrl)&&draft.value==='','undo cannot leak another chat’s prompt');
 switchDraft(originalKey);
 check(draft.value==='Keep that\ndraft.','branch restores saved draft');
 DraftControls.replace('');edit('/home/photos/test.png');
 check($('draftCommands').hidden,'absolute path left literal');
 DraftControls.replace('');edit('/com');
 check($('draftCommands').offsetHeight&&press('Tab')&&draft.value==='/composer','complete slash command');
 check(press('Enter')&&modal.open&&$('showPredictions')&&!draft.value,'run local command without sending to model');
 close();draft.focus();
 check(press('/',ctrl)&&modal.open&&content.textContent.includes('Shift+Enter'),'keyboard reference');
 close();draft.focus();
 check(press('k',ctrl)&&modal.open,'command palette');
 const query=content.querySelector('input');query.value='focus composer';query.dispatchEvent(new Event('input'));
 check(press('Enter',{},query)&&!modal.open&&document.activeElement===draft,'palette keyboard action');
 check(press('f',ctrl)&&modal.open&&content.textContent.includes('What is stored'),'find within chat');
 close();draft.focus();
 const originalSend=send,events=[];send=(...args)=>events.push(args);
 try{
  DraftControls.replace('A question');
  check(!press('Enter',{shiftKey:true})&&!events.length,'newline remains native');
  press('Enter',{isComposing:true});press('Enter',{repeat:true});
  press('Enter');press('Enter',ctrl);
  check(events.length===2&&!events[0][2]&&events[1][2],'send once, Ctrl+Enter text override')
 }finally{send=originalSend}
 const previousId=output.id;
 output.id='phone-message';S.desktop=false;restoreDraft();fit();
 const softSpace=new InputEvent('beforeinput',{data:' ',inputType:'insertText',cancelable:true,bubbles:true});
 draft.dispatchEvent(softSpace);
 check(softSpace.defaultPrevented&&draft.value===suggest&&!job,'soft keyboard accepts with Space only');
 S.desktop=true;output.id='another-message';restoreDraft();fit();
 check(press('Escape')&&!draft.value&&!$('draftSuggestion').offsetHeight,'dismiss prediction');
 output.id=previousId;delete output.trace.suggestion;restoreDraft();fit();draft.focus();await wait(30)
}

async function exercise(){
 await setupSample();await exerciseComposer();
 check($('modelName').textContent==='Auto'&&$('composer').contains($('model')),'automatic model in composer');
 check($('composer').offsetHeight<=56&&$('draft').offsetWidth>110,'single-line pill composer');
 check(!$('composerOptions').offsetHeight&&!$('messages').querySelector('.meta'),'quiet default view');
 $('add').click();
 check(content.contains($('micSettings'))&&content.contains($('desktopFlag'))&&content.contains($('profileMode'))&&content.contains($('tools')),'plus menu groups the controls');
 check(modal.scrollWidth<=modal.clientWidth+1&&modal.getBoundingClientRect().right<=innerWidth+1,'plus menu fits');
 close();await wait(30);
 check($('footnote').textContent===''&&!$('footnote').offsetHeight,'general composer footnote');
 const originalPost=post;
 engine.selected='fixture';post=async(k,d)=>k==='models'?[{id:'fixture',name:'Sample model'}]:originalPost(k,d);
 await modelPanel();
 content.querySelector('.model-list button').click();
 check(!autoModel&&$('modelName').textContent===engine.name,'manual model selected');
 await wait(25);await modelPanel();content.querySelector('button').click();
 check(autoModel&&$('modelName').textContent==='Auto','restore automatic selection');
 post=originalPost;await wait(25);
 check(getComputedStyle(document.querySelector('main>header')).backgroundColor==='rgb(24, 24, 24)','dark header');
 setTheme('light');check(document.querySelector('meta[name=theme-color]').content==='#ffffff','light chrome');setTheme('dark');
 check($('pinnedItems').contains(rowOf('a'))&&document.querySelectorAll('button[data-id="a"]').length===1,'pin has one row');
 check(rowOf('b').querySelector('.running')&&rowOf('c').querySelector('.new-message'),'running and unread affordances');
 // Naming can finish during a response, even while the user is moving the chat.
 document.body.dataset.ready='true';
 const active=rows.find(r=>r.id==='d'),label=$('title').querySelector('.ellipsis'),turn=$('messages').firstElementChild;
 draft.value='Unsent question';fit();
 $('title').querySelector('button').click();
 const titleField=content.querySelector('input'),initial=titleField.value;
 content.querySelector('select').value='p';
 active.title='Local search explained';active.running='naming';rev++;
 await sidebar();
 check(chat.title===active.title&&label.textContent===active.title&&rowOf('d').textContent===active.title,'new title in sidebar and header');
 check(rowOf('d').querySelector('.running')&&turn===$('messages').firstElementChild&&draft.value==='Unsent question','title preserves stream and draft');
 check(modal.open&&titleField.value===initial,'title refresh preserves the open edit dialog');
 content.querySelector('button.primary').click();await wait(30);
 check(active.project_id==='p'&&active.title==='Local search explained','moving chat keeps generated title');
 $('query').value='Weekend';await sidebar();
 $('title').querySelector('button').click();content.querySelector('input').value='My own title';
 active.title='New title on another device';rev++;
 await syncSidebar();
 check(!rowOf('d')&&chat.title===active.title&&label.textContent===active.title,'filtered chat follows its watched title');
 check(content.querySelector('input').value==='My own title','manual rename in progress is untouched');
 content.querySelector('button.primary').click();await wait(30);
 check(active.title==='My own title'&&label.textContent===active.title,'manual rename wins');
 active.running=null;rev++;$('query').value='';draft.value='';fit();await sidebar();
 if(narrow())$('expand').click();
 rowOf('d').nextElementSibling.click();
 check(!$('chatMenu').hidden&&$('chatMenu').querySelectorAll('[role=menuitem]').length===4,'row actions');
 $('chatMenu').firstElementChild.click();await wait(30);
 check($('pinnedItems').contains(rowOf('d'))&&chat.pinned,'pin from row');
 $('pinFold').click();check($('pinnedItems').hidden,'collapse pinned');$('pinFold').click();
 rowOf('d').nextElementSibling.click();$('chatMenu').firstElementChild.click();await wait(30);
 check($('chats').contains(rowOf('d'))&&!chat.pinned,'unpin');
 await openChat('c');await wait(80);
 check(!declaredRead.length,'background reply should be unread');
 focused=true;await markVisibleRead();
 check(declaredRead.length===1&&declaredRead[0].reply==='answer'&&!rowOf('c').querySelector('.new-message'),'reading a visible reply');
 $('openInfo').click();
 check($('resourcesTab').getAttribute('aria-selected')==='true'&&$('infoBody').textContent.includes('Outputs')&&$('infoBody').textContent.includes('Sources'),'outputs and sources by default');
 $('overviewTab').click();
 check(!$('chatInfo').hidden&&$('infoBody').querySelectorAll('.outline-row').length===2,'overview');
 check($('chatInfo').getBoundingClientRect().right<=innerWidth+1&&$('infoBody').scrollWidth<=$('infoBody').clientWidth+1,'drawer fits');
 check(panelCoversChat()===(innerWidth<=1100),'overlay breakpoint');
 $('resourcesTab').click();
 check($('infoBody').querySelectorAll('.resource-link').length===2,'one file and one link');
 $('activityTab').click();
 check($('panelLog').querySelectorAll('li').length===6&&$('panelLog').textContent.includes('105 reasoning tokens'),'saved activity');
 const entry=$('messages').querySelector('.thinking-details');
 check(!entry.offsetHeight,'hidden by default');$('thinkingToggle').click();await wait(30);
 check(entry.open&&entry.offsetHeight>0&&sampleState.preferences.showThinking,'toggle thinking on');
 $('thinkingToggle').click();await wait(30);
 check(!entry.offsetHeight&&!sampleState.preferences.showThinking,'toggle thinking off');
 // Simulate a full stream transition while the previous reply is selected.
 demoTurns.push({id:'m5',role:'user',content:'Any extra detail?',created:1640995300});
 await openChat('c','m5');openInfo('activity','answer');
 const original=post;
 let observed=false;
 post=async(key,d)=>{
  if(key!=='job')return original(key,d);
  if(!observed){observed=true;return {chat:'c',user:'m5',stage:'Writing',activity:demoActivity.slice(0,3)}}
  check($('activityReply')?.value===''&&$('panelLog')?.querySelectorAll('li').length===3,'live instead of old reply');
  demoTurns.push({id:'m6',role:'assistant',content:'Here you go.',created:1640995310,parent_id:'m5',trace:{...demoTrace,activity:demoActivity.slice(0,4)}});
  return {chat:'c',user:'m5',done:true,reply:'m6'}
 };
 await follow('fixture');post=original;
 check($('activityReply')?.value==='m6'&&$('panelLog').querySelectorAll('li').length===4,'newly completed activity');
 $('closeInfo').click();check($('chatInfo').hidden&&!document.querySelector('main').inert,'close and focus');
 $('messages').querySelector('button[aria-label="View response activity"]').click();
 check(!$('chatInfo').hidden&&$('activityTab').getAttribute('aria-selected')==='true','per reply activity');
 document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));check($('chatInfo').hidden,'escape');
 draft.value='Do not lose this draft';fit();if(narrow())$('expand').click();
 rowOf('e').nextElementSibling.click();$('chatMenu').lastElementChild.click();
 check(modal.open&&content.textContent.includes('Compare two text editors')&&content.textContent.includes('images, videos, previews')&&!deletes.length,'delete names chat and its media');
 modal.querySelector('.delete-cancel').click();await wait(20);check(!deletes.length,'cancelled');
 rowOf('e').nextElementSibling.click();$('chatMenu').lastElementChild.click();$('confirmDelete').click();await wait(35);
 check(deletes[0]==='e'&&!rowOf('e')&&draft.value==='Do not lose this draft','delete only requested chat');
 confirmDelete(rows.find(r=>r.id==='b'));check(!modal.open&&deletes.length===1,'block running chat deletion');
 hideNav();$('openInfo').click();$('overviewTab').click();$('infoBody').querySelector('.info-delete').click();$('confirmDelete').click();await wait(40);
 check(!chat&&!rowOf('c')&&!drafts.has('chat:c:answer')&&deletes[1]==='c','delete active chat');
 await openChat('f');draft.value='My other device deleted this conversation';fit();
 rows.splice(rows.findIndex(r=>r.id==='f'),1);rev++;document.body.dataset.ready='true';
 await syncSidebar();
 check(!chat&&!rowOf('f')&&draft.value==='My other device deleted this conversation','remote deletion keeps a draft');
 missing(titles[0]);$('removeTitle').click();
 check(modal.open&&content.textContent.includes('Title without messages'),'confirm title only');
 $('confirmDelete').click();await wait(30);
 check(!titles.length&&!isMissing&&deletes.length===2,'remove only missing title');
 await exerciseWorkflow();
 await exerciseApprovals();
 check(document.body.scrollWidth<=innerWidth+1,'no page overflow');
 return 'PASS'
}
exercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""

def page(script):
    html=(ROOT/'index.html').read_text()
    html=re.sub(r'<link [^>]+>|<script [^>]+></script>','',html)
    policy="<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:\">"
    css=(ROOT/'ui.css').read_text()+(ROOT/'stats.css').read_text()
    html=html.replace('<head>','<head>'+policy+'<style>'+css+'</style>')
    code='\n'.join((ROOT/name).read_text() for name in ('stats.js','viewer.js','composer.js','ui.js')).split('\nboot().catch')[0]
    return html.replace('</body>','<script>'+code+'\n'+FIXTURE+script+'</script></body>')


class ChatControls(unittest.TestCase):
    def test_sidebar(self):
        try:
            import gi
            gi.require_version('Gtk','3.0')
            gi.require_version('WebKit2','4.1')
            from gi.repository import GLib, Gtk, WebKit2
        except (ImportError,ValueError):
            self.skipTest('WebKitGTK is required')
        if not Gtk.init_check()[0]:
            self.skipTest('A graphical session is required')
        for width in (340,820,1120,1440):
            with self.subTest(width=width):
                win=Gtk.OffscreenWindow()
                win.set_default_size(width,820)
                web=WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
                web.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
                win.add(web)
                win.show_all()
                loop=GLib.MainLoop()
                result=[]
                # WebKit can deliver several pending polls during the same GTK iteration.
                def done(view,res,*_,result=result,loop=loop):
                    value=view.evaluate_javascript_finish(res).to_string()
                    if value and not result:
                        result.append(value)
                        loop.quit()
                def poll():
                    web.evaluate_javascript("window.result||''",-1,None,None,None,done,None)
                    return True
                web.load_html(page(SCENARIO),None)
                timer=GLib.timeout_add(100,poll)
                timeout=GLib.timeout_add_seconds(18,lambda:(loop.quit(),True)[1])
                try:
                    loop.run()
                    self.assertEqual(result,['PASS'])
                finally:
                    GLib.source_remove(timer)
                    GLib.source_remove(timeout)
                    win.destroy()

if __name__=='__main__':
    unittest.main()
