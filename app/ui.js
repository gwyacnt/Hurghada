'use strict';
const $=id=>document.getElementById(id);
const paths={
 gallery:'M4.6 8.6 13 7.2a2.7 2.7 0 0 1 3.1 2.2l1.2 8a2.7 2.7 0 0 1-2.2 3.1l-8.5 1.4a2.7 2.7 0 0 1-3.1-2.2l-1.2-8a2.7 2.7 0 0 1 2.3-3.1zM3.3 18l3.5-4.6 3.8 2.8 2-2.6 4.5 3.2M12.5 11h0.02M7.5 5.4 8 4a2.6 2.6 0 0 1 2.9-1.8l8.8 1.5a2.6 2.6 0 0 1 2.1 3l-1.2 7.8a2.5 2.5 0 0 1-1 1.6',
 saveImage:'M12 3v12m-5-5 5 5 5-5M4 20h16',
 more:'M5 12h.01M12 12h.01M19 12h.01',
 panelRight:'M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zM15 4v16',
 outline:'M4 6h.01M8 6h12M4 12h.01M8 12h12M4 18h.01M8 18h9',
 activity:'M2 12h5l3-8 4 16 3-8h5',
 bars:'M5 19v-7m7 7V5m7 14V9',
 external:'M7 17 17 7M7 7h10v10',
 trash:'M3 6h18M9 6V3h6v3m-10 0 1 13a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2l1-13M10 10v7m4-7v7',
 timer:'M10 2h4M12 5a8 8 0 1 1-8 8 8 8 0 0 1 8-8M12 9v4l3 2M18 7l2-2',
 mute:'M3 9h4l5-5v16l-5-5H3zM16 9l6 6M22 9l-6 6',
 agents:'M10 6a3 3 0 1 1-6 0 3 3 0 1 1 6 0M2 19v-2a5 5 0 0 1 10 0v2M14 4a3 3 0 1 1 0 5M16 12a5 5 0 0 1 5 5v2',
 region:'M9 4h6M9 20h6M4 9v6M20 9v6M2 2h4v4H2zM18 2h4v4h-4zM2 18h4v4H2zM18 18h4v4h-4z',
 screen:'M3 8V4h4m10 0h4v4m0 8v4h-4M7 20H3v-4M7 8h10v8H7z',
 video:'M4 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2zM16 10l6-4v12l-6-4',
 shield:'M12 3 4 6v5c0 5 4 8.5 8 10 4-1.5 8-5 8-10V6zM8.5 11.5l2.5 2.4 4.5-5',
 unlock:'M7 10V7a5 5 0 0 1 9.7-1.7M5 10h14v11H5zM12 14v3',
 check:'M5 12l4 4L19 6',
 panel:'M3 4h18v16H3zM9 4v16',write:'M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8M17 3l4 4-10 10-5 1 1-5zM15 5l4 4',
 files:'M3 7l4 13M10 4v16M15 4h5v16h-5z',search:'M20 20l-5-5M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0',down:'M6 9l6 6 6-6',plus:'M5 12h14M12 5v14',archive:'M3 4h18v4H3zM5 8v12h14V8M10 12h4',
 settings:'M9 4l1-2h4l1 2 2 1 2-1 2 3-1 2 1 3-1 3 1 2-2 3-2-1-2 1-1 2h-4l-1-2-2-1-2 1-2-3 1-2-1-3 1-3-1-2 2-3 2 1zM15.5 12a3.5 3.5 0 1 0-7 0 3.5 3.5 0 0 0 7 0',
 sliders:'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0M18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0zM5 11v1a7 7 0 0 0 14 0v-1M12 19v3',up:'M12 20V4m-7 7 7-7 7 7',x:'M5 5l14 14M19 5 5 19',
 folder:'M2.5 6a2 2 0 0 1 2-2H10l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2.5 2.5 0 0 1-2.5-2.5z',
 file:'M6 3h8l5 5v13H5V3zM13 3v6h6M8 13h8M8 17h6',copy:'M9 8h11v13H9zM5 16H3V3h12v2',download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',volume:'M3 9h4l5-5v16l-5-5H3zM16 8a6 6 0 0 1 0 8M19 5a10 10 0 0 1 0 14',
 stop:'M6 6h12v12H6z',image:'M3 4h18v16H3zM3 17l6-6 5 5 3-3 4 4M17 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0',globe:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M3 12h18M12 3Q4 12 12 21Q20 12 12 3',code:'M7 6l-6 6 6 6m10-12 6 6-6 6M14 4l-4 16',retry:'M4 10a8.5 8.5 0 1 1 0 5M4 4v6h6',pin:'M7 3h10l-2 3 1 6 3 3H5l3-3 1-6zM12 15v7',branch:'M6 3v14m0-4c0-6 12 0 12-6M8 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0M20 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0',arrow:'M3 12h17m-7-7 7 7-7 7'
};
function icon(k){const wrap=document.createElement('i');wrap.setAttribute('aria-hidden','true');wrap.innerHTML='<svg viewBox="0 0 24 24"><path d="'+paths[k]+'"/></svg>';return wrap}
function setIcon(n,k){n.replaceChildren(icon(k))}
document.querySelectorAll('[data-icon]').forEach(n=>setIcon(n,n.dataset.icon));
function el(tag,cl='',txt=''){let n=document.createElement(tag);if(cl)n.className=cl;if(txt!==null)n.textContent=txt;return n}
function box(cl,...kids){let a=el('div',cl);a.append(...kids);return a}
function p(t){return el('p','',t)}
function button(text,fn,cl='',k=''){const b=el('button',cl);b.type='button';if(k)b.append(icon(k));if(text)b.append(document.createTextNode(text));b.onclick=fn;return b}
function action(k,title,fn){let n=button('',fn,'icon',k);n.title=title;n.setAttribute('aria-label',title);return n}
function input(value='',placeholder='',rows=0){const n=el(rows?'textarea':'input');n.value=value;n.placeholder=placeholder;if(rows)n.rows=rows;return n}
function field(name,n){let l=el('label','field',name);l.append(n);return l}
function select(items,value){let s=el('select');for(const [v,t] of items){let o=el('option','',t);o.value=v;s.append(o)}s.value=value;return s}
function small(t){return el('small','',t)}
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const date=(v,full=false)=>v?new Date(v*1000).toLocaleString(undefined,full?{dateStyle:'medium',timeStyle:'short'}:{dateStyle:'medium'}):'';
const size=b=>b>1048576?(b/1048576).toFixed(1)+' MiB':b>1024?Math.round(b/1024)+' KiB':(b||0)+' B';
const fmt=n=>n.toLocaleString();
let autoModel=true,permissionReview=null,manualReview=null;
let profileLoading=false,refreshSequence=0;
const mediaShapes=[['landscape','Landscape'],['portrait','Portrait'],['square','Square']];
const shapeOf=trace=>mediaShapes.find(([key])=>key===trace?.videoShape)?.[0]||'landscape';
let videoShape='',pictureShape='',mediaJob='',stoppingJob=false;
let editSelection=null;
let renderDraft=null,mediaReview=null;
// User turns store the plan. Saved assistant turns store the execution trace.
const compoundWorkflow=trace=>!!trace?.workflow?.compound||trace?.workflowPlan?.steps?.length>1;
const jobType=info=>info?.workflowPlan&&compoundWorkflow(info)?'':info?.video?'video':info?.picture?'image':'';
const imageShape=()=>pictureShape&&pictureShape!=='auto'?pictureShape:hasImage()?'auto':'square';
const mediaReady=()=>!!mediaJob||!!videoShape&&hasRenderer('video',hasImage())||picture&&hasRenderer('picture',hasImage());
let S={},engine={},chat=null,project='',results={},files=[],sources='',picture=false,job='',currentAudio=null,recorder=null,toastTimer,queryCounter=0,detailCounter=0,mode='general',tools=true,isMissing=false;
const content=$('content'),modal=$('modal'),view=$('viewport'),draft=$('draft');
function notify(t){clearTimeout(toastTimer);if(modal.open){content.querySelector('.err')?.remove();let e=el('div','err',t);content.prepend(e);content.scrollTop=0;return}$('toast').textContent=t;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,5400)}
window.addEventListener('unhandledrejection',e=>{notify(e.reason?.message||'Could not finish that request.');e.preventDefault()});
async function post(k,data={},name){const raw=data instanceof Blob||data instanceof ArrayBuffer;let r=await fetch('/api/'+k,{method:'POST',keepalive:k==='workspace'&&data.action==='save'&&JSON.stringify(data).length<12000,headers:{'X-Local-AI':'desktop','Content-Type':raw?'application/octet-stream':'application/json',...(name?{'X-Name':encodeURIComponent(name)}:{})},body:raw?data:JSON.stringify(data)});if(!r.ok){let msg;try{msg=(await r.json()).error}catch{}throw Object.assign(Error(msg||'Hurghada could not finish this action.'),{httpStatus:r.status})}return k==='speech'?r.blob():r.json()}
function putOptionsBack(){
 window.ImageViewer?.dispose();
 if($('moreOptions').parentNode!==$('optionDock'))$('optionDock').append($('moreOptions'));
 modal.classList.remove('popover');
 modal.style.removeProperty('top');modal.style.removeProperty('left');
}
function popover(anchor,title,...nodes){
 dialog(title,...nodes);
 modal.classList.add('popover');
 const rect=anchor.getBoundingClientRect();
 const left=anchor===$('add')?rect.left-8:rect.right-modal.offsetWidth;
 modal.style.left=Math.max(8,Math.min(innerWidth-modal.offsetWidth-8,left))+'px';
 modal.style.top=Math.max(8,rect.top-modal.offsetHeight-12)+'px'
}
function dialog(title,...nodes){manualReview?.finish?.(null);putOptionsBack();stopInputTest();if(recorder)recorder(true);$('modalHeading').textContent=title;$('tabs').replaceChildren();content.replaceChildren(...nodes);if(!modal.open)modal.showModal();content.scrollTop=0}
function close(){modal.close()}
$('close').onclick=close;
modal.addEventListener('close',()=>{if(!modal.open)putOptionsBack();for(const player of content.querySelectorAll('video'))player.pause()});
modal.addEventListener('click',e=>{if(e.target===modal){let r=modal.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)close()}});
function narrow(){return matchMedia('(max-width:850px)').matches}
function hideNav(){document.body.classList.remove('open');closeChatMenu();scheduleRead()}
$('expand').onclick=()=>{if(panelCoversChat())closeInfo(false);document.body.classList.remove('collapsed');if(narrow())document.body.classList.add('open')};
$('shade').onclick=hideNav;
$('collapse').onclick=()=>{hideNav();if(!narrow())document.body.classList.add('collapsed')};
$('fold').onclick=()=>{$('projects').hidden=!$('projects').hidden;$('fold').setAttribute('aria-expanded',!$('projects').hidden)};
const accessLabels={off:'Isolated',ask:'Review commands',full:'Full access'};
// Only opaque native approvals are held with unsent drafts. Never send a mode as authority.
const pendingAccess=new Map();
function desktopTarget(){
 return chat?.id?{id:chat.id}:{draft:true,project:project||null,desktopDraft:pendingAccess.get(composerKey)||''}
}
let accessVersion=0;
function updateDesktopFlag(){
 const flag=$('desktopFlag');
 if(!flag)return;
 flag.classList.toggle('paused',!tools);
 flag.title=[flag.textContent,flag.dataset.scope,tools?'':'Tools off','Change desktop access'].filter(Boolean).join(' · ');
 flag.setAttribute('aria-label',flag.title)
}
async function desktopStatus(){
 const version=++accessVersion,key=composerKey;
 if(!S.desktop||isMissing){$('desktopFlag')?.remove();return}
 let flag=$('desktopFlag');
 if(!flag){
  flag=button('Desktop access',()=>settings('Desktop'),'','shield');
  flag.id='desktopFlag';flag.setAttribute('aria-haspopup','dialog');$('composerOptions').prepend(flag)
 }
 try{
  const access=await post('desktop',desktopTarget());
  if(version!==accessVersion||key!==composerKey||!flag.isConnected)return;
  flag.dataset.mode=access.mode;
  flag.dataset.scope=access.override?'This chat':'Desktop default';
  flag.replaceChildren(icon(access.mode==='full'?'unlock':'shield'),document.createTextNode(accessLabels[access.mode]||'Desktop access'),icon('down'));
  updateDesktopFlag()
 }catch{
  if(version!==accessVersion||!flag.isConnected)return;
  flag.replaceChildren(icon('shield'),document.createTextNode('Check access'),icon('down'));
  flag.removeAttribute('data-mode');flag.removeAttribute('data-scope');updateDesktopFlag()
 }
}
function activeProject(){return S.projects?.find(p=>p.id===project)}
function row(label,fn,selected=false,k='',count=''){let n=button('',fn,'item'+(selected?' selected':''),k);n.append(el('span','',label));if(count!=='')n.append(small(count));n.title=label;return n}
async function state(){S=await post('state');setTheme(S.preferences.theme);mode=S.preferences.mode;tools=S.preferences.tools;renderProjects()}
function renderProjects(){$('projects').replaceChildren(...S.projects.map(o=>row(o.name,()=>scope(project===o.id?'':o.id),o.id===project,'folder',o.chats||'')))}
async function scope(id){project=id;$('query').value='';renderProjects();await fresh(false);await sidebar()}
function subhead(t){return el('div','heading',t)}
function setTheme(theme){
 const light=theme==='light';
 document.documentElement.dataset.theme=light?'light':'dark';
 const color=light?'#ffffff':'#181818';
 const meta=document.querySelector('meta[name=theme-color]');
 if(meta&&meta.content!==color)meta.content=color
}
let chatMenuAnchor=null,sidebarPolling=false,reading='',readFrame=0;
function closeChatMenu(restore=false){
 if(!chatMenuAnchor)return;
 const anchor=chatMenuAnchor;chatMenuAnchor=null;
 anchor.setAttribute('aria-expanded','false');
 $('chatMenu').hidden=true;$('chatMenu').replaceChildren();
 if(restore&&anchor.isConnected)anchor.focus({preventScroll:true})
}
async function setPin(item){
 const pinned=!item.pinned;
 const changes={id:item.id,pinned};
 if(pinned&&item.archived)changes.archived=false;
 await post('edit',changes);
 if(chat?.id===item.id)Object.assign(chat,changes);
 await sidebar();repaintPanel();
 if(pinned&&!$('pinnedGroup').hidden){$('pinnedItems').hidden=false;$('pinFold').setAttribute('aria-expanded','true');$('list').scrollTop=0}
 notify(pinned?'Chat pinned':'Chat unpinned')
}
function chatMenu(anchor,item){
 const showing=anchor===chatMenuAnchor;
 closeChatMenu();if(showing)return;
 chatMenuAnchor=anchor;
 const menu=$('chatMenu');
 const option=(label,k,fn)=>{
  const b=button(label,()=>{closeChatMenu(true);return fn()},'row',k);
  b.setAttribute('role','menuitem');menu.append(b)
 };
 option(item.pinned?'Unpin chat':item.archived?'Restore and pin':'Pin chat','pin',()=>setPin(item));
 option('Rename or move','write',()=>editChat(item));
 option(item.archived?'Restore chat':'Archive chat','archive',async()=>{
  await post('edit',{id:item.id,archived:!item.archived});
  if(chat?.id===item.id)chat.archived=!item.archived;
  await sidebar();repaintPanel()
 });
 option('Delete chat','trash',()=>confirmDelete(item));
 menu.lastElementChild.classList.add('danger-text');
 anchor.setAttribute('aria-expanded','true');
 menu.hidden=false;
 const rect=anchor.getBoundingClientRect();
 menu.style.left=Math.max(8,Math.min(innerWidth-menu.offsetWidth-8,rect.right-12))+'px';
 menu.style.top=Math.max(8,rect.bottom+menu.offsetHeight+12>innerHeight?rect.top-menu.offsetHeight-4:rect.bottom+4)+'px';
 menu.firstElementChild.focus({preventScroll:true})
}
$('chatMenu').addEventListener('keydown',e=>{
 if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
 e.preventDefault();const children=[...$('chatMenu').children],i=children.indexOf(document.activeElement);
 children[e.key==='Home'?0:e.key==='End'?children.length-1:(i+(e.key==='ArrowDown'?1:-1)+children.length)%children.length].focus()
});
for(const event of ['pointerdown','focusin'])document.addEventListener(event,e=>{
 if(chatMenuAnchor&&!$('chatMenu').contains(e.target)&&!chatMenuAnchor.contains(e.target))closeChatMenu()
});
$('list').addEventListener('scroll',()=>closeChatMenu(),{passive:true});
$('pinFold').onclick=()=>{
 $('pinnedItems').hidden=!$('pinnedItems').hidden;
 $('pinFold').setAttribute('aria-expanded',String(!$('pinnedItems').hidden))
};
function markSelected(){
 for(const n of document.querySelectorAll('#list .chat-entry')){
  const active=n.dataset.chat===chat?.id;
  n.classList.toggle('is-current',active);
  const b=n.querySelector('[data-id]');b.classList.toggle('selected',active);
  if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')
 }
}
function statusDot(b,item){
 const busy=item.running||item.scheduled;
 const status=busy?'In progress':item.unread?'New reply':'';
 b.querySelector('.chat-status')?.remove();
 b.classList.toggle('unread',!!item.unread);
 b.setAttribute('aria-label',item.title+(status?', '+status:''));
 b.title=[item.title,status,item.source,date(item.updated)].filter(Boolean).join(' · ');
 if(!status)return;
 const badge=el('span','chat-status '+(busy?'running':'new-message'));
 badge.title=status;badge.setAttribute('aria-hidden','true');b.append(badge)
}
function chatEntry(a){
 const chooseHit=()=>{
  if(a.matches?.length>1){
   dialog(a.title,...a.matches.map(hit=>button(hit.snippet,()=>{close();openChat(a.id,hit.matchLeaf,false,hit.matchId)},'row')));
  }else openChat(a.id,a.matchLeaf||a.unreadReply||null,false,a.matchId)
 };
 const b=row(a.title+(a.matches?.length>1?' · '+a.matches.length+' matches':''),chooseHit,a.id===chat?.id,a.archived?'archive':'');
 if(a.snippet)b.title=a.snippet;
 b.dataset.id=a.id;b.classList.add('chat-link');statusDot(b,a);
 const more=action('more','Chat options for '+a.title,()=>chatMenu(more,a));
 more.classList.add('chat-more');more.setAttribute('aria-haspopup','menu');more.setAttribute('aria-controls','chatMenu');more.setAttribute('aria-expanded','false');
 const wrap=box('chat-entry',b,more);wrap.dataset.chat=a.id;
 wrap.oncontextmenu=e=>{e.preventDefault();chatMenu(more,a)};
 return wrap
}
function updateChatTitle(title){
 // Keep the active branch, streamed response, draft and any open dialog intact.
 if(typeof title!=='string'||title===chat.title)return;
 chat.title=title;
 const node=$('title').querySelector('.ellipsis');if(node)node.textContent=title
}
async function sidebar(){
 const token=++queryCounter,q=$('query').value;
 const r=await post('list',{project,q});if(token!==queryCounter)return;
 closeChatMenu();results=r;
 $('archiveLabel').textContent='Chat history';$('clear').hidden=!q&&!project;$('listLabel').textContent=q?'Chat results':project?'Project chats':'Recent chats';
 const frag=document.createDocumentFragment(),pins=document.createDocumentFragment();
 let archived=false;
 for(const a of r.chats){
  if(a.pinned&&!a.archived){pins.append(chatEntry(a));continue}
  if(a.archived&&!archived){frag.append(subhead('Archived'));archived=true}
  frag.append(chatEntry(a))
 }
 $('pinnedGroup').hidden=!pins.childNodes.length;
 $('pinnedItems').replaceChildren(pins);
 if(!r.chats.length)frag.append(el('div','blank',q?'No matching conversations.':project?'Start a chat in this project.':'Your chats will appear here.'));
 if(r.missing.length){frag.append(subhead('Titles only · '+fmt(r.missing.length)));let visible=q||project?r.missing.slice(0,100):r.missing.slice(0,4);for(let a of visible){let b=row(a.title,()=>missing(a),false,'archive');b.classList.add('archive');frag.append(b)}if(visible.length<r.missing.length)frag.append(button('View all titles',()=>historyPanel(true),'row click'))}
 $('chats').replaceChildren(frag);markSelected();
 const current=chat&&r.chats.find(a=>a.id===chat.id);
 if(current){
  updateChatTitle(current.title);
  const flagsChanged=chat.pinned!==current.pinned||chat.archived!==current.archived;
  Object.assign(chat,{pinned:current.pinned,archived:current.archived,unread:current.unread,unreadReply:current.unreadReply,running:current.running,scheduled:current.scheduled});
  if(flagsChanged)repaintPanel();
  scheduleRead()
 }
}
function scheduleRead(){
 if(!chat?.unreadReply||readFrame)return;
 readFrame=requestAnimationFrame(()=>{readFrame=0;markVisibleRead().catch(()=>{})})
}
async function markVisibleRead(){
 const id=chat?.id,reply=chat?.unreadReply;
 if(!id||!reply||reading===reply||document.hidden||!document.hasFocus()||modal.open||
     document.body.classList.contains('open')||panelCoversChat())return;
 const turn=[...$('messages').querySelectorAll('article.assistant')].find(n=>n.dataset.id===reply);
 if(!turn)return;
 const rect=turn.getBoundingClientRect(),bounds=view.getBoundingClientRect();
 if(!rect.height||rect.bottom<=bounds.top||rect.top>=bounds.bottom)return;
 reading=reply;
 try{
  const result=await post('mark_read',{id,reply});
  if(!result.marked)return;
  if(chat?.id===id&&chat.unreadReply===reply)Object.assign(chat,{unread:false,unreadReply:null});
  const item=results.chats?.find(o=>o.id===id);
  if(item?.unreadReply===reply){
   Object.assign(item,{unread:false,unreadReply:null});
   const b=[...$('list').querySelectorAll('button[data-id]')].find(b=>b.dataset.id===id);
   if(b)statusDot(b,item)
  }
 }finally{if(reading===reply)reading=''}
}
async function syncSidebar(){
 if(sidebarPolling||document.hidden||chatMenuAnchor||document.body.dataset.ready!=='true')return;
 sidebarPolling=true;
 try{
  const watched=chat?.id;
  const snapshot=await post('sidebar',{watch:watched});
  if(watched&&chat?.id===watched&&snapshot.exists===false&&!modal.open&&!chatMenuAnchor){
   // A paired device deleted this conversation. Keep unsent text in a separate draft.
   const pending=draftSnapshot();
   const keep=!!(pending.text||pending.files.length||pending.sources);
   restoreDraft();await fresh(false);
   for(const key of drafts.keys())if(key.startsWith('chat:'+watched+':'))drafts.delete(key);
   if(keep){
    switchDraft('recovered:'+watched);restoreDraft(pending);fit();chips();
    notify('Chat deleted on another device. Your unsent draft is here.')
   }else notify('Chat deleted on another device.');
   await state()
  }
  if(snapshot.revision!==results.revision&&!chatMenuAnchor)await sidebar();
  // A filter can hide the open chat. Never apply a stale poll to a newer list.
  if(watched&&chat?.id===watched&&snapshot.revision===results.revision)updateChatTitle(snapshot.title);
  await window.LocalTasks?.observe(snapshot,watched);
  scheduleRead()
 }catch{/* An offline sidebar will retry without interrupting a draft. */}
 finally{sidebarPolling=false}
}
let debounce;
$('query').oninput=()=>{clearTimeout(debounce);debounce=setTimeout(sidebar,160)};
$('clear').onclick=()=>scope('');
function editProject(o){let name=input(o?.name||'','Project name'),rules=input(o?.instructions||'','How should Hurghada help in this project?',5);rules.maxLength=4000;dialog(o?'Project settings':'New project',field('Name',name),field('Project instructions',rules),button('Save project',async()=>{let v=await post('project',{id:o?.id,name:name.value,instructions:rules.value});close();await state();await scope(v.id)},'primary'));name.focus()}
$('addProject').onclick=()=>editProject();
function editChat(item=chat){
 if(!item?.id)item=chat;
 if(!item)return;
 const title=input(item.title),pr=select([['','No project'],...S.projects.map(x=>[x.id,x.name])],item.project_id||'');
 const id=item.id,originalTitle=title.value,originalProject=pr.value;
 async function edit(x){
  await post('edit',{id,...x});close();
  if(chat?.id===id){
   if('title' in x)updateChatTitle(x.title);
   if('project' in x)chat.project_id=x.project;
   if('archived' in x)chat.archived=x.archived;
   repaintPanel()
  }
  await state();await sidebar()
 }
 function save(){
  // The model or another device may have named the chat while this dialog was open.
  const changes={};
  if(title.value!==originalTitle)changes.title=title.value.trim();
  if(pr.value!==originalProject)changes.project=pr.value;
  return Object.keys(changes).length?edit(changes):close()
 }
 const pin=button(item.pinned?'Unpin chat':item.archived?'Restore and pin':'Pin chat',async()=>{close();await setPin(item)},'','pin');
 const remove=button('Delete chat',()=>confirmDelete(item),'danger-text','trash');
 dialog('Chat details',field('Title',title),field('Project',pr),small('Source · '+item.source+'   /   '+date(item.created||item.updated,true)),
  box('line',button('Save changes',save,'primary'),pin,
   button(item.archived?'Restore':'Archive',()=>edit({archived:!item.archived}),'','archive'),remove));
 title.focus();title.select()
}
function confirmDelete(item,titleOnly=false){
 const id=item.id;
 if(item.running||item.scheduled||liveTurn?.chat===id){notify('Stop the response or wait for it to finish before deleting this chat.');return}
 const cancel=button('Cancel',close,'delete-cancel');
 const confirm=button(titleOnly?'Remove':'Delete',async()=>{
  confirm.disabled=true;
  try{
   const result=await post(titleOnly?'remove_title':'delete_chat',{id,confirm:true});
   const current=titleOnly?composerKey==='catalog:'+id:chat?.id===id;
   if(current){
    restoreDraft();drafts.delete(composerKey);
    await fresh(false)
   }
   if(!titleOnly)window.LocalCanvas?.forget(id);
   if(!titleOnly)for(const key of drafts.keys())if(key.startsWith('chat:'+id+':'))drafts.delete(key);
   close();await state();await sidebar();repaintPanel();
   if(result.cleanupPending)dialog('Chat deleted',el('p','','Some files could not be removed yet. Hurghada will retry when the service restarts.'),button('OK',close,'primary'));
   else notify(titleOnly?'Title removed':'Chat deleted')
  }finally{confirm.disabled=false}
 },'delete-confirm');
 confirm.id='confirmDelete';
 const title=el('strong','delete-name',item.title);
 const message=el('p','delete-note');
 if(titleOnly)message.append('Remove ',title,' from this list? There are no messages stored for this title. The original archive will be kept.');
 else message.append('This will permanently delete ',title,' and all its branches from Hurghada. This includes its images, videos, previews and other files. Files still used by another chat or the library are kept. This can’t be undone.');
 if(!titleOnly&&item.source!=='local')message.append(' The original archive is kept. Reimporting it can restore the original messages, but local replies will be lost.');
 dialog(titleOnly?'Remove title?':'Delete chat?',message,box('line delete-actions',cancel,confirm));cancel.focus()
}
let infoTab='resources',activityId='',liveTurn=null,activityKey='',panelChat='';
const drawerMedia=matchMedia('(max-width:1100px)');
function panelCoversChat(){return !$('chatInfo').hidden&&drawerMedia.matches}
function syncInfoLayout(){
 const overlay=panelCoversChat(),opened=!$('chatInfo').hidden;
 $('infoShade').hidden=!overlay;
 document.querySelector('main').inert=overlay;$('sidebar').inert=overlay;
 if(overlay){$('chatInfo').setAttribute('role','dialog');$('chatInfo').setAttribute('aria-modal','true')}
 else{$('chatInfo').removeAttribute('role');$('chatInfo').removeAttribute('aria-modal')}
 const title=(opened?'Close':'Open')+' chat sidebar';
 $('openInfo').setAttribute('aria-expanded',String(opened));
 $('openInfo').title=title;$('openInfo').setAttribute('aria-label',title);
 document.body.classList.toggle('has-info',opened);
 requestAnimationFrame(()=>{fit();scheduleRead()})
}
function closeInfo(restore=true){
 if($('chatInfo').hidden)return;
 $('chatInfo').hidden=true;syncInfoLayout();
 if(restore)$('openInfo').focus({preventScroll:true})
}
function openInfo(tab=infoTab,id=''){
 hideNav();closeChatMenu();infoTab=tab;activityId=id;
 $('chatInfo').hidden=false;syncInfoLayout();repaintPanel(true);
 $(tab+'Tab').focus({preventScroll:true})
}
function resetPanel(){
 if(panelChat!==(chat?.id||'')){
  panelChat=chat?.id||'';activityId='';activityKey='';
  if(panelCoversChat())closeInfo(false)
 }
 repaintPanel(true)
}
$('openInfo').onclick=()=>$('chatInfo').hidden?openInfo():closeInfo();
$('closeInfo').onclick=$('infoShade').onclick=()=>closeInfo();
drawerMedia.addEventListener('change',syncInfoLayout);
const infoTabs=['overview','resources','activity'];
for(const [i,key] of infoTabs.entries()){
 const node=$(key+'Tab');
 node.onclick=()=>openInfo(key);
 node.onkeydown=e=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
  e.preventDefault();
  const next=e.key==='Home'?0:e.key==='End'?2:(i+(e.key==='ArrowRight'?1:-1)+3)%3;
  openInfo(infoTabs[next])
 }
}
function goToTurn(id){
 const target=[...$('messages').querySelectorAll('article.turn')].find(t=>t.dataset.id===id);
 if(!target)return;
 if(panelCoversChat())closeInfo(false);
 target.tabIndex=-1;target.focus({preventScroll:true});
 target.scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth'});
 target.classList.remove('located');requestAnimationFrame(()=>target.classList.add('located'))
}
function compactText(text,max=145){return String(text||'').trim().replace(/\s+/g,' ').slice(0,max)}
function infoHeading(title,count){
 const h=el('h3','info-title',title);
 if(count!==undefined)h.append(small(fmt(count)));
 return h
}
function panelRow(label,k,fn){
 const b=button('',fn,'info-row',k);
 b.append(el('span','',label));return b
}
function panelEmpty(k,heading,note){
 return box('info-empty',icon(k),el('strong','',heading),small(note))
}
function overviewPanel(root){
 if(chat){
  const current=chat;
  const title=el('div','info-chat-title',current.title);title.dir='auto';
  const actions=box('info-commands',
    panelRow(current.pinned?'Unpin chat':current.archived?'Restore and pin':'Pin chat','pin',()=>setPin(current)),
    panelRow('Rename or move','write',()=>editChat(current)));
  root.append(title,actions)
 }else{
  root.append(el('div','info-chat-title',activeProject()?.name||'New chat'),
   panelRow('Model settings','sliders',()=>settings('Model')),
   panelRow('Media settings','image',()=>settings('Media')))
 }
 if($('statsButton'))root.append(panelRow('Chat statistics','bars',()=>{if(panelCoversChat())closeInfo(false);$('statsButton').click()}));
 if(!chat){root.append(panelEmpty('outline','Conversation outline','Your messages will appear here as you chat.'));return}
 const questions=chat.messages.filter(m=>m.role==='user');
 root.append(infoHeading('Conversation outline',questions.length));
 const outline=el('div','chat-outline');
 for(const [i,m] of questions.entries()){
  const label=compactText(m.content)||m.attachments?.[0]?.name||'Message '+(i+1);
  const b=button('',()=>goToTurn(m.id),'outline-row');
  b.append(small(String(i+1)),el('span','',label));b.title=label;outline.append(b)
 }
 if(!questions.length)outline.append(small('No messages on this branch.'));
 root.append(outline);
 const remove=panelRow('Delete chat','trash',()=>confirmDelete(chat));remove.classList.add('danger-text','info-delete');root.append(remove)
}
function resourcesPanel(root){
 window.LocalCanvas?.resources(root);
 // Keep generated files separate from the user's inputs, on the selected branch.
 const card=box('resource-card');
 const section=(title,buttonTitle,fn)=>{
  const heading=infoHeading(title);
  heading.append(action('plus',buttonTitle,fn));
  const group=box('resource-group',heading);card.append(group);return group
 };
 function list(group,assets){
  for(const a of assets){
   const image=isImage(a),video=a.mime==='video/mp4',name=el('span','resource-name',a.name);
   const item=el(a.available?'a':'div','resource-link');
   if(a.available){
    item.href=fileURL(a,'attachment');item.title='Save '+a.name;
    if(image){
     item.title='View '+a.name;
     item.onclick=e=>{if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey){e.preventDefault();previewImage(chatFile(a))}};
     const preview=el('img');preview.alt='';preview.loading='lazy';preview.src=fileURL(a,'',true);
     item.append(preview)
    }
   }
   if(!item.childNodes.length)item.append(icon(video?'video':image?'image':'file'));
   item.append(name,small(a.available?image?'Image':video?'Video':size(a.size||0):'Unavailable'));group.append(item)
  }
 }
 const outputs=section('Outputs','Create an image or video',()=>{closeInfo(false);$('add').click()});
 const sources=section('Sources','Attach files',()=>{closeInfo(false);mediaChoices()[0].click()});
 list(sources,chat?.conversation_files||[]);
 for(const m of chat?.messages||[])list(m.role==='assistant'?outputs:sources,m.attachments||[]);
 const seen=new Set();
 for(const a of $('messages').querySelectorAll('.body a[href],.ref-link[href]')){
  try{
   const url=new URL(a.href);
   if(!['http:','https:'].includes(url.protocol)||url.username||url.password||seen.has(url.href))continue;
   seen.add(url.href);
   const name=compactText(a.querySelector('.ref-name')?.textContent||a.textContent);
   const host=url.hostname.replace(/^www\./,''),link=el('a','resource-link');
   link.href=url.href;link.rel='noopener noreferrer';link.title=url.href;
   link.append(icon('globe'),el('span','resource-name',!name||/^\[?\d+\]?$/.test(name)?host:name),icon('external'));
   sources.append(link)
  }catch{}
 }
 if(outputs.childElementCount===1)outputs.append(small('Created files will appear here'));
 if(sources.childElementCount===1)sources.append(small('Attach files or add links'));
 root.append(card)
}
function elapsedText(value){
 const t=Math.max(0,Math.floor(value||0));
 return t<60?t+'s':Math.floor(t/60)+'m '+String(t%60).padStart(2,'0')+'s'
}
// Workflow progress is public execution state. Keep it visible independently
// of the optional activity log, and never inject model or tool HTML here.
function workflowSteps(trace){
 const steps=trace?.workflow?.steps;
 return Array.isArray(steps)?steps.filter(s=>s&&typeof s.label==='string'&&s.label.trim()):[]
}
function workflowFailure(steps){return steps.find(s=>s.status==='failed'||s.status==='cancelled')}
function workflowList(steps,stage=''){
 const list=el('ol','workflow-list');
 list.setAttribute('aria-label','Task progress');
 for(const s of steps){
  const state=['running','done','failed','skipped','cancelled'].includes(s.status)?s.status:'pending';
  const li=el('li','workflow-step'),marker=el('span','workflow-mark'),text=box('workflow-text');
  li.dataset.status=state;
  marker.setAttribute('role','img');
  marker.setAttribute('aria-label',({running:'In progress',done:'Completed',failed:'Failed',skipped:'Skipped',cancelled:'Stopped',pending:'Waiting'})[state]);
  if(state==='done'||state==='failed'||state==='cancelled')marker.append(icon(state==='done'?'check':'x'));
  const name=el('span','',s.label);name.dir='auto';text.append(name);
  const note=[s.model,s.detail,state==='running'&&stage!=='Working'?stage:''].filter(v=>typeof v==='string'&&v.trim()&&v!==s.label);
  if(note.length)text.append(small([...new Set(note)].join(' · ')));
  const elapsed=state==='running'&&Number.isFinite(s.started)&&s.started>0?Date.now()/1000-s.started:s.seconds;
  const time=small(['failed','cancelled','skipped'].includes(state)?marker.getAttribute('aria-label'):
   Number.isFinite(elapsed)&&state!=='pending'?elapsedText(elapsed):'');
  li.append(marker,text,time);list.append(li)
 }
 return list
}
function workflowCard(trace,live=false,card=null){
 const steps=workflowSteps(trace);
 if(!steps.length){card?.remove();return null}
 const failed=workflowFailure(steps),active=steps.find(s=>s.status==='running');
 if(!card){
  card=el('details','workflow-card');
  const summary=el('summary'),label=el('span','workflow-title');
  label.setAttribute('role','status');
  summary.append(icon('outline'),label,small(''),icon('down'));
  card.append(summary);card.open=!!failed||live&&!!S.preferences?.showThinking;
  card.classList.toggle('live',live)
 }
 const stopping=live&&stoppingJob;
 const done=steps.filter(s=>s.status==='done').length;
 const status=stopping?'Stopping…':live?(trace.stage!=='Working'&&trace.stage)||active?.label||'Working…':
  failed?(failed.status==='failed'?'Failed':'Stopped')+' at step '+(steps.indexOf(failed)+1):
  Number.isFinite(trace.seconds)?'Worked for '+elapsedText(trace.seconds):
  done===steps.length?done+(done===1?' step completed':' steps completed'):done+' of '+steps.length+' steps completed';
 const title=card.querySelector('.workflow-title');
 if(title.textContent!==status)title.textContent=status;
 card.classList.toggle('has-error',!!failed);
 const first=steps.find(s=>Number.isFinite(s.started)&&s.started>0);
 const elapsed=live&&first?Date.now()/1000-first.started:trace.seconds;
 const count=live&&active&&steps.length>1&&!/\d+\s*(?:of|\/)\s*\d+/i.test(status)?(steps.indexOf(active)+1)+' / '+steps.length:'';
 const timing=[count,(live||failed)&&Number.isFinite(elapsed)?elapsedText(elapsed):''].filter(Boolean).join(' · ');
 const meta=card.querySelector('summary small');
 if(meta.textContent!==timing)meta.textContent=timing;
 const stage=live&&!stopping?trace.stage:'';
 const key=JSON.stringify([steps,stage]);
 if(card._stepsKey!==key){
  card._stepsKey=key;
  const list=workflowList(steps,stage),old=card.querySelector('ol');
  if(old)old.replaceWith(list);else card.append(list)
 }else if(active&&Number.isFinite(active.started)&&active.started>0){
  const time=card.querySelector('[data-status="running"]>small'),clock=elapsedText(Date.now()/1000-active.started);
  if(time&&time.textContent!==clock)time.textContent=clock
 }
 return card
}
function timeline(trace,running=false,showWorkflow=false){
 const wrap=el('div','work-log');
 const steps=showWorkflow?workflowSteps(trace):[];
 if(steps.length)wrap.append(workflowList(steps,running?trace.stage:''));
 const entries=Array.isArray(trace.activity)?trace.activity:[];
 if(entries.length){
  const list=el('ol','steps');
  for(const event of entries){
   const li=el('li');
   li.append(el('span','',event.label),small(elapsedText(event.at)));list.append(li)
  }
  if(running)list.classList.add('is-live');
  wrap.append(list)
 }
 const detail=[];
 const u=trace.usage||{},web=trace.web||{};
 if(u.reasoning)detail.push(fmt(u.reasoning)+' reasoning tokens');
 if(web.pagesRead)detail.push(fmt(web.pagesRead)+' pages read');
 if(web.rounds)detail.push(fmt(web.rounds)+' research '+(web.rounds===1?'pass':'passes'));
 if(Array.isArray(trace.team?.agents)&&trace.team.agents.length)detail.push(fmt(trace.team.agents.length)+' agents');
 if(!entries.length&&Array.isArray(trace.tools)&&trace.tools.length)detail.push(trace.tools.map(s=>String(s).replaceAll('_',' ')).join(', '));
 if(detail.length)wrap.append(small(detail.join(' · ')));
 if(!wrap.childNodes.length)wrap.append(small(running?'Waiting for the first update…':'No step history was saved for this reply.'));
 return wrap
}
function hasActivity(trace){return !!(workflowSteps(trace).length||trace?.activity?.length||trace?.usage||trace?.tools?.length||trace?.seconds)}
function thinkingDetails(trace,running=false){
 const details=el('details','thinking-details'),summary=el('summary');
 summary.append(icon('activity'),el('span','',running?'Working…':'Response activity'+(trace.seconds!=null?' · '+elapsedText(trace.seconds):'')),icon('down'));
 details.append(summary,timeline(trace,running));details.open=running;
 return details
}
function liveHere(){return liveTurn&&chat?.id===liveTurn.chat&&chat.leaf===liveTurn.user?liveTurn:null}
function activityPanel(root){
 const live=liveHere(),items=(chat?.messages||[]).filter(m=>m.role==='assistant'&&hasActivity(m.trace));
 if(!live&&!items.length){
  root.append(panelEmpty('activity','No activity yet','Follow progress here while a reply is being prepared.'));return
 }
 const turns=new Map((chat?.messages||[]).map(m=>[m.id,m]));
 const options=items.map((m,i)=>[m.id,compactText(turns.get(m.parent_id)?.content,80)||'Reply '+(i+1)]);
 if(live)options.push(['','In progress']);
 if(!options.some(([id])=>id===activityId))activityId=options.at(-1)[0];
 if(options.length>1){
  const control=select(options.slice().reverse(),activityId);
  control.id='activityReply';control.setAttribute('aria-label','Activity for reply');
  control.onchange=()=>{activityId=control.value;repaintPanel(true);$('activityReply')?.focus()};
  root.append(control)
 }
 const m=turns.get(activityId),tr=m?.trace||live;
 if(!tr)return;
 const label=m?'Response activity':'In progress';
 root.append(infoHeading(label));
 if(m)root.append(el('div','info-model',[tr.model,tr.seconds!=null?elapsedText(tr.seconds):'',date(m.created,true)].filter(Boolean).join(' · ')));
 const log=timeline(tr,!m,true);log.id='panelLog';root.append(log);
 if(m){
  if(Number.isFinite(tr.usage?.input)&&Number.isFinite(tr.usage?.output))root.append(el('div','token-totals',fmt(tr.usage.input)+' tokens in · '+fmt(tr.usage.output)+' out'));
  root.append(panelRow('Jump to reply','arrow',()=>goToTurn(m.id)))
 }
}
function repaintPanel(reset=false){
 $('chatInfo').dataset.tab=infoTab;
 const toggle=$('thinkingToggle');
 toggle.setAttribute('aria-checked',String(!!S.preferences?.showThinking));
 document.body.classList.toggle('show-thinking',!!S.preferences?.showThinking);
 if($('chatInfo').hidden)return;
 for(const key of infoTabs){
  const tab=$(key+'Tab');tab.setAttribute('aria-selected',String(key===infoTab));tab.tabIndex=key===infoTab?0:-1
 }
 const root=$('infoBody'),scroll=root.scrollTop;
 root.setAttribute('aria-labelledby',infoTab+'Tab');
 const frag=document.createDocumentFragment();
 ({overview:overviewPanel,resources:resourcesPanel,activity:activityPanel})[infoTab](frag);
 root.replaceChildren(frag);root.scrollTop=reset?0:scroll
}
function setLiveActivity(j){
 const events=j.activity||[],last=events.at(-1);
 const next=[j.chat,j.user,events.length,last?.at,last?.label,j.usage?.reasoning,j.web?.rounds,j.web?.pagesRead,
  j.workflow&&JSON.stringify([j.workflow.steps,j.stage,Math.floor(Date.now()/1000)])].join('|');
 if(next===activityKey)return;
 const first=!liveTurn;
 activityKey=next;
 liveTurn={chat:j.chat,user:j.user,workflow:j.workflow,stage:j.stage,activity:events,usage:j.usage,web:{rounds:j.web?.rounds,pagesRead:j.web?.pagesRead}};
 if(!liveHere())return;
 if(first){activityId='';if(infoTab==='activity'){repaintPanel(true);return}}
 if(!$('chatInfo').hidden&&infoTab==='activity'&&!activityId){
  const old=$('panelLog');
  if(old){const log=timeline(liveTurn,true,true);log.id='panelLog';old.replaceWith(log)}else repaintPanel()
 }
}
$('thinkingToggle').onclick=async()=>{
 const b=$('thinkingToggle');
 b.disabled=true;
 try{
  await setPrefs({showThinking:!S.preferences?.showThinking});
  repaintPanel();
  const current=$('messages').querySelector('.workflow-card.live');
  if(current)current.open=!!S.preferences.showThinking;
  const live=$('messages').querySelector('.live-thinking');if(live)live.open=!!S.preferences.showThinking;
  if(S.preferences.showThinking&&!live){
   const saved=$('messages').querySelectorAll('.thinking-details');
   if(saved.length)saved[saved.length-1].open=true
  }
 }finally{b.disabled=false}
};
let composerKey='',composerVersion=0,uploadsInFlight=0,voicePending=false,uploadTail=Promise.resolve();
const drafts=new Map();
const localPreviews=new WeakMap();
function draftSnapshot(){
 return {text:draft.value,files:[...files],sources,picture,pictureShape,videoShape,editSelection,renderDraft,mode,tools}
}
function restoreDraft(old){
 editSelection=old?.editSelection||null;
 renderDraft=old?.renderDraft||null;
 draft.value=old?.text||'';files=old?.files||[];sources=old?.sources||'';videoShape=old?.videoShape||'';picture=!videoShape&&!!old?.picture;pictureShape=old?.pictureShape||'';mode=old?.mode||S.preferences.mode;tools=old?.tools??S.preferences.tools;
 DraftControls.reset()
}
function acknowledgeDraft(key,submitted){
 // Routing may finish after a branch change. Only clear the actual submitted draft.
 const current=key===composerKey,pending=current?draftSnapshot():drafts.get(key);
 if(!pending)return;
 const unchanged=['text','sources','picture','pictureShape','videoShape','editSelection','renderDraft'].every(k=>pending[k]===submitted[k])
  &&pending.files.length===submitted.files.length&&pending.files.every((a,i)=>a===submitted.files[i]);
 if(unchanged){
  if(current)restoreDraft({mode,tools});
  else drafts.delete(key)
 }else{
  // Acknowledged uploads have been moved out of the pending table. Keep later edits.
  const consumed=new Set(submitted.files.filter(a=>a.kind==='upload').map(a=>a.id));
  pending.files=pending.files.filter(a=>a.kind!=='upload'||!consumed.has(a.id));
  if(pending.editSelection?.kind==='upload'&&consumed.has(pending.editSelection.id))pending.editSelection=null;
  if(current)restoreDraft(pending)
 }
 window.Workspace?.save(key,current?draftSnapshot():drafts.get(key),true);
 if(current){chips();fit()}
}
function switchDraft(key,carry=false){
 if(!carry&&key!==composerKey)window.VoiceSession?.stop();
 if(composerKey===key){fit();chips();return}
 if(recorder)recorder(true);
 voiceMessage();
 if(composerKey)window.Workspace?.save(composerKey,carry?null:draftSnapshot(),true);
 if(!carry&&composerKey){
  if(draft.value||files.length||sources||picture||videoShape)drafts.set(composerKey,draftSnapshot());
  else drafts.delete(composerKey)
 }
 composerKey=key;composerVersion++;
 if(carry)DraftControls.reset();
 else{
  restoreDraft(drafts.get(key));
  drafts.delete(key)
 }
 fit();chips()
}
function idleLayout(empty,missingTitle=false){
 manualReview?.finish?.(null);
 isMissing=missingTitle;$('desktopFlag')?.remove();$('approvals').replaceChildren();
 document.body.classList.toggle('empty',empty);$('greet').hidden=!empty||missingTitle;$('placeholder').hidden=!missingTitle;$('composer').hidden=missingTitle;$('resume').hidden=!empty||missingTitle;$('composerMeta').hidden=missingTitle;
 $('jump').hidden=true;$('title').replaceChildren();$('scope').replaceChildren();$('messages').replaceChildren();$('resume').replaceChildren();
 if(empty&&!missingTitle){
   let o=activeProject();
   $('greet').querySelector('h1').textContent=o?o.name:'What’s on your mind?';
   if(o)$('scope').append(button(fmt(o.files)+' files',()=>library(true),'','files'),button('Project settings',()=>editProject(o),'','settings'),button('Leave project',()=>scope(''),'','x'));
   $('resume').append(button('Search files',()=>library(!!o),'','files'),button('Research the web',webPanel,'','globe'),button('Analyze data',()=>chooseMode('analysis'),'','code'),button('Create image',imageMode,'create-media','image'),button('Create video',()=>videoMode(),'create-media','video'))
 }
 updateSend();desktopStatus();hideNav();if(empty)resetPanel()
}
async function fresh(clear=true){detailCounter++;chat=null;if(clear){$('query').value='';await sidebar()}switchDraft('new:'+project);idleLayout(true);markSelected();draft.focus()}
function missing(a){$('removeTitle').onclick=()=>confirmDelete(a,true);detailCounter++;chat=null;switchDraft('catalog:'+a.id);idleLayout(true,true);$('title').append(el('span','ellipsis',a.title));$('placeholder').querySelector('h2').textContent=a.title;$('placeholder').querySelector('p').textContent='Only the title was recovered. Import your ChatGPT export to restore the messages before continuing.';markSelected()}
$('new').onclick=$('quickNew').onclick=()=>fresh();$('missing').onclick=()=>$('exportFile').click();
function scrollEnd(){view.scrollTop=view.scrollHeight;$('jump').hidden=true}
view.onscroll=()=>{scheduleRead();$('jump').hidden=view.scrollHeight-view.scrollTop-view.clientHeight<140};$('jump').onclick=scrollEnd;
function fileURL(a,kind='',image=false){return '/file?id='+encodeURIComponent(a.id)+'&kind='+kind+(image?'&image=1':'')}
function dl(a,kind=''){let link=el('a','chip');link.href=fileURL(a,kind);link.title='Save '+a.name;link.append(icon('download'),el('span','',a.name));return link}
function videoCard(a,m){
 const src=fileURL(a,'attachment'),player=el('video','video-player');
 player.controls=true;player.playsInline=true;player.preload='none';
 player.setAttribute('aria-label',a.name||'Video preview');
 const fallback=small('Playback unavailable here. Save the MP4 to watch it in a video player.');
 fallback.hidden=true;
 player.addEventListener('error',()=>{fallback.hidden=false});
 if(m?.trace?.video){player.dataset.shape=shapeOf(m.trace);player.poster=src+'&poster=1'}
 player.src=src+'&video=1';
 const save=dl(a,'attachment');
 save.querySelector('span').textContent='Save MP4';
 const actions=box('line video-actions',save);
 const original=m?.trace?.video&&!compoundWorkflow(m.trace)&&chat?.messages.find(x=>x.id===m.parent_id&&x.role==='user');
 if(original?.content)actions.append(button('Reuse prompt',()=>videoMode(original),'','write'));
 actions.append(button('Ask about video',async()=>{
  if(isMissing)await fresh(false);
  if(addFile(chatFile(a))){close();hideNav();draft.focus()}
 },'','plus'));
 return box('video-card',player,fallback,actions)
}
function photoNumber(index){
 const tag=el('span','photo-number',String(index));
 tag.title='Image '+index;
 tag.setAttribute('aria-label',tag.title);return tag
}
function showFiles(node,assets,m){
 const h=box('filechips');
 const photos=m?.role==='user'?box('user-thumbnails'):null;
 const numbered=photos&&assets.filter(isImage).length>1;
 let photo=0;
 for(let a of assets){
  const index=numbered&&isImage(a)?++photo:0;
  if(!a.available){h.append(el('span','chip warning',(index?'Image '+index+' · ':'')+a.name+' · unavailable'));continue}
  if(a.mime==='video/mp4'){node.append(videoCard(a,m));continue}
  let link=dl(a);if(a.source==='codex-name-match'){link.append(small('Possible match'));link.title='Inferred from the original name and date. Verify before using.'}
  const file=chatFile(a),add=action('plus','Add to draft',()=>{addFile(file);draft.focus()});
  if(['image/png','image/jpeg','image/webp','image/gif'].includes(a.mime)){
   const img=el('img','preview');img.loading='lazy';img.src=fileURL(a,'',true);img.alt=a.name;
   const actions=box('line image-actions',link,add);
   const original=m?.role==='assistant'&&m.trace?.picture&&!m.trace?.photoLookup&&!compoundWorkflow(m.trace)&&chat?.messages.find(x=>x.id===m.parent_id&&x.role==='user');
   if(original?.content)actions.append(button('Reuse prompt',()=>selectMedia('picture',{original}),'','write'));
   const preview=button('',()=>previewImage(file),'open-image');
   preview.append(img);preview.setAttribute('aria-label','View image, select an area or mark an edit location');
   if(index){preview.prepend(photoNumber(index));preview.setAttribute('aria-label','View image '+index+' · '+a.name)}
   link.setAttribute('aria-label',link.title);
   const card=box('image-card',preview,actions);
   if(photos)photos.append(card);
   else{
    // Match the overlay to the displayed photo, including narrow portraits.
    img.addEventListener('load',()=>{
     if(img.naturalHeight)card.style.setProperty('--ratio',String(img.naturalWidth/img.naturalHeight))
    });
    node.append(card)
   }
  }else h.append(link,add)
 }
 if(photos?.childNodes.length)node.append(photos);
 if(h.childNodes.length)node.append(h)
}
async function copyText(s){
 try{await navigator.clipboard.writeText(s)}catch{
  const previous=document.activeElement,t=el('textarea');
  t.value=s;t.style.position='fixed';t.style.opacity='0';(modal.open?modal:document.body).append(t);
  try{t.select();if(!document.execCommand('copy')){notify('Clipboard unavailable');return}}
  finally{t.remove();previous?.focus({preventScroll:true})}
 }
 notify('Copied')
}
async function speech(m,b){
 if(currentAudio){let same=currentAudio.id===m.id;currentAudio.stop();if(same)return}
 const u=URL.createObjectURL(await post('speech',{text:m.content}));let a=new Audio(u);
 function stop(){a.pause();URL.revokeObjectURL(u);setIcon(b,'volume');currentAudio=null}
 currentAudio={id:m.id,stop};a.onended=stop;a.onerror=()=>{stop();notify('Audio playback was unavailable.')};setIcon(b,'stop');await a.play()
}
function docPanel(m){const bar=box('radio-row');for(let ext of ['pdf','docx','xlsx','pptx'])bar.append(button(ext.toUpperCase(),async e=>{e.currentTarget.disabled=true;const a=await post('document',{id:m.id,format:ext});content.append(dl(a));await openChat(chat.id,chat.leaf,true)},''));dialog('Save a copy',p('Export this message. Spreadsheets work best with CSV or tab-separated rows. Slide titles use Markdown headings.'),bar)}
function showDateFilter(panel,web){
 const range=web?.publicationWindow;
 if(!range)return;
 const counts=[];
 if(web.outsideWindow)counts.push(web.outsideWindow+' outside the range');
 if(web.dateUnknown)counts.push(web.dateUnknown+' without a confirmed date');
 panel.append(el('p','','Published '+range.start+' – '+range.end+(counts.length?' · Excluded '+counts.join(' and '):'')));
}
function showReferences(article,items,web){
 const read=items.filter(item=>item.kind==='page').length;
 const panel=box('references');
 const offline=items.every(item=>item.kind==='offline');
 panel.append(el('div','ref-title',offline?'Saved offline references':read?'Sources · '+read+(read===1?' page read':' pages read'):'Search snippets'));
 const links=box('ref-links');
 for(const [index,item] of items.entries()){
  if(!/^https:\/\//i.test(item.url))continue;
  const link=el('a','ref-link');
  link.href=item.url;link.rel='noopener noreferrer';
  const site=new URL(item.url).hostname.replace(/^www\./,'');
  link.append(el('strong','',String(index+1)),el('span','',site),el('span','ref-name',item.title.replace(/^.*? · /,'')));
  link.title=item.title+'\n'+(item.published?'Published '+item.published+'\n':'')+item.text;
  links.append(link)
 }
 panel.append(links);
 const details=el('details','ref-details');
 const summary=el('summary','',offline?'Read saved notes':web?.query?'Search and excerpts':'Review excerpts');
 details.append(summary);
 if(web?.rounds)details.append(el('p','',web.rounds+' research pass'+(web.rounds===1?'':'es')+' · '+(web.queries||[]).length+' searches · '+(web.pagesRead||0)+' pages read'+((web.images_inspected||web.photos)?' · '+(web.images_inspected||web.photos)+' images inspected':'')+(web.incomplete?' · some checks failed':'')));
 showDateFilter(details,web);
 if(web?.critique)details.append(small('A second local pass checked the draft against the request and its evidence.'))
 if(web?.finalCheck)details.append(small(web.finalCheck==='incomplete'?'The last review did not finish. Check these sources.':web.finalCheck==='kept'?'High reasoning rechecked the conclusion.':'High reasoning revised the conclusion after checking the evidence.'));
 if(web?.query)details.append(el('p','',(web.reused?'Saved search · ':'Search · ')+(web.queries||[web.query]).join(' · ')+(web.at?' · '+new Date(web.at).toLocaleString():'')));
 for(const [index,item] of items.entries())details.append(el('p','',String(index+1)+'. '+(item.kind==='page'?'Page excerpt':item.kind==='offline'?'Saved note':'Search snippet')+(item.published?' · Published '+item.published:'')+' · '+item.text));
 details.append(small(offline?'These notes are saved locally. No live search ran. Open the links to check for updates.':'These are saved excerpts. Open each source to see its full context and date.'));
 panel.append(details);article.append(panel)
}
function addTurn(m){
 let isUser=m.role==='user',n=el('article','turn '+(isUser?'user':'assistant'));n.dataset.id=m.id;
 n.setAttribute('aria-label',isUser?'Your message':'Assistant response');
 let body=el('div','body');body.dir='auto';if(m.html&&!isUser){body.innerHTML=m.html;for(let a of body.querySelectorAll('a')){if(!/^https?:\/\//i.test(a.getAttribute('href')||''))a.removeAttribute('href');a.rel='noreferrer noopener'}}else{body.textContent=m.content;body.classList.add('plain')}
 if(m.trace?.addressNotice)n.append(el('div','statusline',m.trace.addressNotice));
 if(m.privilegeNotice)n.append(el('div','statusline warning',m.privilegeNotice));
 if(m.role==='assistant'&&hasActivity(m.trace)){
  const card=workflowCard(m.trace);
  if(card)n.append(card);
  if(!card||m.trace.activity?.length)n.append(thinkingDetails(m.trace))
 }
 if(m.attachments?.length)showFiles(n,m.attachments,m);
 if(!isUser&&m.trace?.photoLookup&&!compoundWorkflow(m.trace))body.classList.add('photo-caption')
 n.append(body);
 if(!isUser&&m.trace?.team){const report=agentReport(m.trace.team);if(report)n.append(report)}
 if(!isUser&&Array.isArray(m.trace?.mediaNotes)){
  for(const note of m.trace.mediaNotes)if(typeof note==='string'&&note.trim())n.append(el('div','statusline media-note',note))
 }
 if(S.desktop&&m.role==='assistant'&&typeof m.trace?.systemInfo==='string'&&m.trace.systemInfo.trim()){
  const readings=el('details','ref-details system-readings');
  readings.append(el('summary','','System readings'),el('pre','code',m.trace.systemInfo));
  n.append(readings)
 }
 for(const [reply,source] of m.trace?.referenceChecks||[])n.append(el('div','statusline warning','Check the reference “'+reply+'”. Your input included “'+source+'”.'));
 if(m.role==='assistant'&&typeof m.trace?.renderPrompt==='string'&&m.trace.renderPrompt.trim()){
  const prompt=m.trace.renderPrompt,details=el('details','ref-details render-prompt');
  const sent=el('p','',prompt);sent.dir='auto';
  const label=m.trace.promptMode==='review'?'Reviewed':promptLabel(m.trace.promptMode);
  details.append(el('summary','',label+' prompt used'),sent,
   button('Copy prompt',()=>copyText(prompt),'','copy'));
  n.append(details)
 }
 const actions=box('actions',action('copy','Copy message',()=>copyText(m.content)),action('volume','Read aloud',e=>speech(m,e.currentTarget)),action('download','Save as a document',()=>docPanel(m)),action('branch','Continue from here',()=>openChat(chat.id,m.id)));
 if(isUser){
  if((m.trace?.video||m.trace?.picture)&&!compoundWorkflow(m.trace))actions.append(button('Edit prompt',()=>selectMedia(m.trace.video?'video':'picture',{original:m}),'','write'));
  actions.append(action('retry',compoundWorkflow(m.trace)?'Run request again':m.trace?.video?'Generate another video':m.trace?.picture?'Generate another image':'Generate another answer',()=>send(m.id)))
 }
 if(m.role==='assistant'&&m.source==='local'&&m.parent_id&&!m.trace?.truncated&&
    !m.trace?.picture&&!m.trace?.video&&!compoundWorkflow(m.trace)&&!workflowFailure(workflowSteps(m.trace))&&
    chat?.messages.some(x=>x.id===m.parent_id&&x.role==='user')){
  actions.append(action('retry','Regenerate',()=>send(m.parent_id)));
 }
 const web=m.trace?.web;
 if(!isUser&&web){
  const messages={
   clarification:'Waiting for a detail before searching.',
   disabled:'Web search is off. No new search ran.',
   reviewed:'The model checked the draft against excerpts from multiple sites.',
   limited:'The model reviewed the draft. Its page citations point to one site.',
   snippets:'Only search snippets were available. Check the original pages.',
   partial:'Some claims remain unverified. Check the cited passages and limitations.',
   unsupported:'The retrieved pages did not establish the answer. Treat it as unverified.',
   unreviewed:'The source check was incomplete. Verify the claims before relying on them.',
   unavailable:'Live search returned no usable evidence. This answer is unverified.',
   skipped:'No safe public query was identified. The request stayed local.',
   local:'Web search paused for this local request.'
  };
  if(messages[web.status])n.append(el('div','statusline web-state',messages[web.status]));
  if(web.rounds&&web.queries?.length&&!m.trace?.sources?.length){
   const log=el('details','ref-details');
   log.append(el('summary','',web.queries.length+' searches · '+(web.pagesRead||0)+' pages read · no supporting sources'));
   showDateFilter(log,web);
   for(const q of web.queries)log.append(el('p','',q));
   n.append(log)
  }
 }
 if(Array.isArray(m.trace?.sources)&&m.trace.sources.length){
  if(!isUser)showReferences(n,m.trace.sources,web);
  else actions.append(button('Attached sources',()=>{let pane=box('stack');showReferences(pane,m.trace.sources);dialog('Sources',pane)},'click','globe'));
 }else if(!isUser&&m.trace?.explanation)actions.append(button('Find sources',webPanel,'click','globe'));
 if(m.trace?.windowed){let badge=el('span','',m.trace.recall?'Recent context + older excerpts':'Recent context only');badge.title='This chat is longer than the model can read in one turn. The full imported history stays available here.';actions.append(badge)}
 if(m.trace?.truncated){
  const recovery=box('cutoff',el('span','warning','Answer interrupted'));
  if(m.parent_id&&m.source==='local'){
   const resume=button('Continue answer',()=>send(null,m.id),'','arrow');
   resume.title='Finish this reply on a new branch. No commands or tools will run.';
   recovery.append(resume,button('New answer',()=>send(m.parent_id),'','retry'))
  }
  n.append(recovery)
 }
 if(m.invalidToolReply&&m.parent_id){
  const original=chat?.messages.find(x=>x.id===m.parent_id&&x.role==='user');
  if(original)actions.append(button('Review original request',()=>{
   if(job||recorder||uploadsInFlight||voicePending||draft.value.trim()||files.length||sources||picture||videoShape){
    notify('Finish or clear your current draft before restoring this request.');return
   }
   DraftControls.replace(original.content);draft.focus();
   if(original.attachments?.length)notify('Check the text and attach the source files again before sending.')
  },'','write'))
 }
 if(m.role==='assistant'&&hasActivity(m.trace)){
  if(m.parent_id&&workflowFailure(workflowSteps(m.trace)))actions.append(button('Try again',()=>send(m.parent_id,null,false,m.id),'','retry'));
  actions.append(action('activity','View response activity',()=>openInfo('activity',m.id)))
 }
 window.LocalCanvas?.actions(actions,m);window.Workspace?.actions(actions,m);
 n.append(actions);window.Workspace?.sources(n,m);return n
}
async function openChat(id,leaf=null,keep=false,match=null){
 const token=++detailCounter;
 let data=await post('detail',{id,leaf});if(token!==detailCounter)return;
 switchDraft('chat:'+id+':'+data.leaf,keep);
 chat=data;idleLayout(false);markSelected();
 let t=button('',editChat);t.append(el('span','ellipsis',chat.title),icon('down'));t.title='Rename, move, pin, archive or delete this chat';$('title').append(t);
 let frag=document.createDocumentFragment();
 if(chat.leaves.length>1||chat.current_id!==chat.leaf){
  let pairs=chat.leaves.map((b,i)=>[b.id,'Branch '+(i+1)+' · '+date(b.created,true)+' · '+b.preview]);if(!pairs.some(x=>x[0]===chat.leaf))pairs.unshift([chat.leaf,'New branch from this message']);
  let s=select(pairs,chat.leaf);s.onchange=()=>openChat(chat.id,s.value);frag.append(box('branches',icon('branch'),s))
 }
 if(chat.conversation_files?.length)frag.append(button('Conversation files',()=>openInfo('resources'),'conversation-files','files'));
 for(let m of chat.messages)frag.append(addTurn(m));
 const last=chat.messages.at(-1);
 if(last?.role==='user'&&!job&&!data.running)frag.append(box('statusline',last.trace?.video?'No video was saved on this branch. ':'This message has no saved answer on this branch. ',button(last.trace?.video?'Create video':'Get an answer',()=>send(chat.leaf),'click')));
 if(chat.coverage&&['recent','partial'].includes(chat.coverage.status)){let note=box('statusline','Recent history only · earlier turns or attachments may be missing. ',button('Import full export',()=>historyPanel(),'click'));frag.prepend(note)}
 $('messages').append(frag);resetPanel();
 const hit=match&&Array.from($('messages').querySelectorAll('article.turn')).find(n=>n.dataset.id===match);
 if(hit){
  hit.classList.add('search-hit');
  requestAnimationFrame(()=>{hit.scrollIntoView({block:'center'});scheduleRead()})
 }else{scrollEnd();requestAnimationFrame(()=>{scrollEnd();scheduleRead()})}
 if(!modal.open&&!panelCoversChat())draft.focus();
 if(data.running&&!job)follow(data.running).catch(()=>{clearJob();sidebar()})
}
function fit(){window.Workspace?.changed();draft.style.height='auto';draft.style.height=Math.min(draft.scrollHeight+2,window.innerHeight*.28)+'px';updateSend()}
function updateSend(){
 let busy=!!job;
 $('mic').disabled=busy||!!manualReview||voicePending||!!recorder;
 $('send').disabled=!!manualReview&&!busy||profileLoading||job==='starting'||stoppingJob||!busy&&(!draft.value.trim()&&(!files.length||picture||!!videoShape)||!!recorder||uploadsInFlight>0||voicePending);
 $('send').classList.toggle('stop',busy);setIcon($('send'),busy?'stop':'up');
 $('send').title=busy?(mediaJob?'Stop '+mediaJob+' generation (Esc)':'Stop response'):videoShape?'Create video':picture?'Create image':'Send message';
 $('send').setAttribute('aria-label',$('send').title);
 const review=permissionReview||mediaReview,waiting=review&&!review.accepted&&!stoppingJob;
 $('returnToReview').hidden=!waiting||chat?.id===review.chat&&chat.leaf===review.user;
 mediaReview?.update();permissionReview?.update();
 $('hint').textContent=stoppingJob?'Stopping…':waiting?'Review prompt':job==='starting'&&!mediaJob?'Preparing message…':busy?(mediaJob?'Creating '+mediaJob+'…':'Generating…'):videoShape||picture?'':!tools?'Tools off':mode!=='general'?S.modes?.[mode]||mode:'';
 if(uploadsInFlight&&!busy)$('hint').textContent='Attaching '+uploadsInFlight+(uploadsInFlight===1?' file…':' files…');
 $('composerOptions').hidden=!!videoShape||picture;
 for(const shortcut of $('resume').querySelectorAll('.create-media'))shortcut.hidden=files.some(isImage);
 $('composerMeta').classList.toggle('media-meta',!!videoShape||picture);
 if(!profileLoading)$('progress').hidden=!engine.name||!!engine.ready||mediaReady();
 updateDesktopFlag();
 const setting=S.preferences?.web||'on';
 $('webLabel').textContent=({auto:'Web auto',on:'Web on',off:'Web off'})[setting];
 $('webMode').classList.toggle('enabled',setting!=='off');
 $('webMode').setAttribute('aria-label',$('webLabel').textContent+' · Change web search');
 $('webMode').disabled=busy||picture||!!videoShape;
 paintProfile();
 paintAgents();paintRender();
 $('footnote').textContent=videoShape?'Local MP4 · Web and tools off':picture?'Local image generation · Web and tools off':'';
 draft.placeholder=videoShape?(files.length?'Describe how the image should move':'Describe the scene and how it moves'):picture?(files.length?'Describe what to change in the image':'Describe an image to create'):'Ask anything'
 if(picture&&files.length>1){
  draft.placeholder='Describe how to edit image 1 using the other images';
  $('footnote').textContent='Image 1 is the main image · '+(files.length===2?'Image 2 is a reference':'Images 2–'+files.length+' are references')
 }
 if(activeArea()){
  draft.placeholder='Describe the change inside the selected area';
  $('footnote').textContent='Only the selected area will change · Original size';
  if(!busy)$('send').title='Edit selected area';
  $('send').setAttribute('aria-label',$('send').title)
 }
 DraftControls.update();window.LocalTasks?.paint()
}
function chatFile(a){return {kind:'attachment',id:a.id,name:a.name,mime:a.mime}}
function isImage(a){return /^image\/(png|jpeg|webp|gif)$/i.test(a.mime||a.type||'')||/\.(png|jpe?g|webp|gif)$/i.test(a.name||'')}
function hasImage(){return files.length>0&&files.every(isImage)}
function validArea(rect){
 return Array.isArray(rect)&&rect.length===4&&rect.every(n=>Number.isFinite(n)&&n>=0&&n<=1)&&rect[0]<rect[2]&&rect[1]<rect[3]
}
function activeArea(source=files[0]){
 if(!editSelection||!picture||videoShape||files.length!==1||!hasImage()||!source)return null;
 const {id,kind,rect}=editSelection;
 return [files[0],source].every(a=>a.id===id&&a.kind===kind)?rect:null
}
function loadPreview(source,img){
 if(source.kind!=='upload'){img.src=fileURL(source,source.kind,true);return}
 const reader=new FileReader();
 reader.onload=()=>{img.src=reader.result};
 reader.onerror=()=>notify('The preview could not be opened.');
 reader.readAsDataURL(localPreviews.get(source))
}
async function attachFromPreview(source){
 if(isMissing)await fresh(false);
 if(addFile(source)){close();hideNav();draft.focus()}
}
function checkCapacity(count,kind,region=false){
 if(region&&count>1){notify('Clear the selected area before adding another image.');return false}
 if(kind==='video'&&count>1){notify('Use one reference image for video.');return false}
 if(kind==='picture'&&count>4){notify('Use up to four images for an edit.');return false}
 if(count>8){notify('Attach up to eight files at once.');return false}
 return true
}
function validMediaFiles(items,kind){
 if(!checkCapacity(items.length,kind))return false;
 if(items.some(a=>!isImage(a))){notify('Attach PNG, JPEG, WebP or GIF images for this request.');return false}
 return true
}
function canAttach(count){
 return checkCapacity(files.length+uploadsInFlight+count,videoShape?'video':picture?'picture':'',!!activeArea())
}
function mediaSelected(){
 if(!picture&&!videoShape)return false;
 notify('Remove the '+(videoShape?'Create video':'Create image')+' chip to return to chat.');return true
}
function addFile(a,uploaded=false){
 if(files.some(f=>f.id===a.id&&f.kind===a.kind))return true;
 if(!uploaded&&uploadsInFlight){notify('Wait for the current upload to finish.');return false}
 if(!uploaded&&!canAttach(1))return false;
 if((picture||videoShape)&&!validMediaFiles([...files,a],videoShape?'video':'picture'))return false;
 if(!checkCapacity(files.length+1,'',!!activeArea()))return false;
 files.push(a);chips();return true
}
function chips(){
 window.Workspace?.changed();
 const area=$('attachments');area.replaceChildren();
 if(!activeArea())editSelection=null;
 function chip(label,k,remove){let n=el('span','chip');n.append(icon(k),el('span','',label),action('x','Remove',()=>{remove();chips()}));area.append(n)}
 const numbered=files.filter(isImage).length>1;
 let photo=0;
 for(let a of files){
  chip(a.name,isImage(a)?'image':'file',()=>files=files.filter(f=>f!==a));
  const current=area.lastChild;
  if(isImage(a)&&(a.kind!=='upload'||S.desktop||localPreviews.has(a))){
   const preview=action('image','Preview image or select an edit area',()=>previewImage(a,{items:files}));
   const blob=localPreviews.get(a);
   if(blob&&(!(blob instanceof File)||blob.size<2*1024*1024)){
    const thumb=el('img','draft-thumbnail');thumb.alt='';loadPreview(a,thumb);
    preview.replaceChildren(thumb)
   }
   current.firstChild.replaceWith(preview)
   if(picture&&files.length===1&&!activeArea())area.append(button('Select area',()=>previewImage(a,{select:true}),'select-area','region'))
  }
  if(numbered&&isImage(a)){
   const index=++photo;
   current.classList.add('numbered-photo');current.prepend(photoNumber(index));
   current.lastChild.title='Remove image '+index+' · '+a.name
  }
 }
 if(sources)chip('Web results','globe',()=>sources='');
 if(picture||videoShape){
  const label=picture?'Create image':'Create video',options=picture&&hasImage()?[['auto','Match input'],...mediaShapes]:mediaShapes;
  const shape=select(options,picture?imageShape():videoShape);shape.id=picture?'pictureShape':'videoShape';
  shape.setAttribute('aria-label',picture?'Image layout':'Video layout');
  shape.onchange=()=>{if(picture)pictureShape=shape.value;else videoShape=shape.value};
  const remove=action('x','Remove '+label,()=>{videoShape='';pictureShape='';picture=false;renderDraft=null;chips();draft.focus()});
  if(activeArea()){
   shape.hidden=true;shape.disabled=true;
   const inspect=button('Selected area',()=>previewImage(files[0],{select:true}),'area-preview','region');
   inspect.title='View or adjust the selected area';
   const clear=button('Clear',()=>{editSelection=null;chips();draft.focus()},'area-clear');
   clear.setAttribute('aria-label','Clear selected area and edit the whole image');
   area.append(box('chip media-chip region-mode',inspect,clear,shape,remove))
  }else area.append(box('chip media-chip',icon(picture?'image':'video'),el('span','',label),shape,remove))
 }
 updateSend()
}
function reserveUploads(count){
 // Reserve every slot before awaiting the first upload. Queuing simultaneous
 // picker, paste and drop batches keeps the reference order deterministic.
 const previous=uploadTail;
 let release,remaining=count;
 uploadTail=new Promise(resolve=>release=resolve);
 uploadsInFlight+=remaining;updateSend();
 return {previous,received(){remaining--;uploadsInFlight--},finish(){uploadsInFlight-=remaining;release();updateSend()}}
}
async function upload(fs){
 if(!fs.length||!canAttach(fs.length))return;
 if((picture||videoShape)&&!validMediaFiles([...files,...fs],videoShape?'video':'picture'))return;
 if(fs.some(file=>file.size>134217728)){notify('Files can be up to 128 MiB.');return}
 const version=composerVersion,batch=reserveUploads(fs.length);
 try{
  await batch.previous;
  for(const file of fs){
   if(version!==composerVersion){notify('The conversation changed. Select the files again to attach them here.');return}
   const item=await post('upload',file,file.name);
   if(version!==composerVersion){notify('The conversation changed. Select the file again to attach it here.');return}
   if(/^image\/(png|jpeg|webp|gif)$/i.test(file.type)&&file.size<=16*1024*1024)localPreviews.set(item,file);
   batch.received();
   if(!addFile(item,true))return
  }
  draft.focus()
 }finally{batch.finish()}
}
$('uploads').onchange=async e=>{let selected=Array.from(e.target.files);e.target.value='';await upload(selected)};
async function takeScreenshot(){
 if(!S.desktop||uploadsInFlight)return;
 if(!canAttach(1))return;
 const version=composerVersion,batch=reserveUploads(1);
 close();$('hint').textContent='Choose a screenshot…';
 try{
  const item=await post('screenshot',{});
  const encoded=item.preview;delete item.preview;
  if(version!==composerVersion){notify('The conversation changed. Take a new screenshot to attach it here.');return}
  if(typeof encoded==='string'&&encoded.startsWith('/9j/')&&encoded.length<=8*1024*1024){
   try{
    const raw=atob(encoded),bytes=new Uint8Array(raw.length);
    for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);
    localPreviews.set(item,new Blob([bytes],{type:'image/jpeg'}))
   }catch{notify('Screenshot attached. The preview could not be decoded.')}
  }
  batch.received();
  if(addFile(item,true))draft.focus()
 }catch(e){notify(e.message||'Could not capture the screen. Paste a screenshot into your draft instead.')}
 finally{batch.finish()}
}
function mediaChoices(){
 const media=!!videoShape||picture;
 const attach=button(picture?'Attach reference images':media?'Attach a reference image':'Attach files',()=>{
  if(!canAttach(1))return;
  const picker=$('uploads');picker.multiple=!videoShape;picker.accept=media?'image/png,image/jpeg,image/webp,image/gif':'';
  close();picker.click()
 },'row','plus');
 if(picture&&!activeArea())attach.append(small((files.length+uploadsInFlight)+' / 4'));
 const choices=[attach];
 if(S.desktop)choices.push(button('Take screenshot',takeScreenshot,'row','screen'));
 if(!files.some(isImage)){
  const video=button('Create video',()=>videoMode(),'row','video');
  const defaults=renderChoice('video');
  if(defaults?.model)video.append(small(durationLabel(defaults.seconds)+' · '+soundLabel(defaults.sound)));
  choices.push(button('Create image',imageMode,'row','image'),video)
 }
 if(window.Workspace)Workspace.options(choices);
 choices.push(button('Creations',creations,'row','files'));
 if(window.LocalTasks)choices.push(button('Tasks',LocalTasks.panel,'row','outline'));
 if(!media&&draft.value.trim()&&!job){
  const chatOnly=button('Send as chat',()=>{close();send(null,null,true)},'row','write');
  chatOnly.append(small('Ctrl + Enter'));choices.push(chatOnly)
 }
 return choices
}
$('add').onclick=()=>{
 const items=box('stack add-items',...mediaChoices());
 popover($('add'),'Add to chat',items,$('moreOptions'))
};
for(let ev of ['dragover','drop'])document.body.addEventListener(ev,e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();if(ev==='drop'&&!modal.open)upload(Array.from(e.dataTransfer.files))}});
DraftControls.install();
async function stopJob(){
 if(!job||job==='starting'||stoppingJob)return;
 const id=job;stoppingJob=true;updateSend();
 try{await post('stop',{id})}catch(e){if(id===job){stoppingJob=false;updateSend();notify(e.message)}}
}
$('composer').onsubmit=e=>{e.preventDefault();if(job)stopJob();else send()};
function clearJob(){window.Workspace?.clearPlan();permissionReview?.node.remove();permissionReview=null;liveTurn=null;activityKey='';mediaReview?.node.remove();mediaReview=null;job='';mediaJob='';stoppingJob=false;updateSend();repaintPanel()}
async function send(retry=null,continuation=null,textOnly=false,retryFrom=null,voiceTurn=false){
 const reuse=retry||continuation;
 const previousJob=job;
 if(manualReview||profileLoading||window.LocalTasks?.pending||job&&(!window.LocalTasks||job==='starting'||stoppingJob||reuse)
    ||recorder||uploadsInFlight||voicePending||(!reuse&&!draft.value.trim()&&!files.length))return;
 // A retry belongs to the saved user turn. Never include a different draft in its request.
 const original=retry&&chat?.messages.find(m=>m.id===retry&&m.role==='user');
 if(retry&&!original){notify('Reopen the original message to try again.');return}
 // The displayed history is one branch. Do not select a newer sibling on another branch.
 const retryReply=original&&chat.messages.find(m=>m.parent_id===original.id&&m.role==='assistant'&&m.source==='local')?.id;
 const compound=compoundWorkflow(original?.trace);
 const shape=reuse?(!compound&&original?.trace?.video?shapeOf(original.trace):''):videoShape;
 const image=!shape&&(reuse?!compound&&!!original?.trace?.picture:picture),media=!!shape||image;
 if(shape&&!hasRenderer('video',reuse?!!original?.trace?.sourceImage:hasImage(),reuse?1:files.length)){notify('The local video generator is unavailable. Your draft is unchanged.');return}
 if(!reuse&&media){
  if(!draft.value.trim()){notify('Describe what to create first.');return}
  if(!canCreate(image?'picture':'video',files))return
 }
 const version=composerVersion,submitted=draftSnapshot();
 const draftKey=composerKey,desktopDraft=S.desktop&&!chat&&!voiceTurn?pendingAccess.get(draftKey):undefined;
 const editRegion=image&&!reuse?activeArea():null;
 const layout=editRegion?'auto':image?(reuse?original.trace.pictureShape||'auto':imageShape()):'auto';
 const render=media&&!reuse?renderChoice(image?'image':'video'):null;
 if(render&&!render.compatible){notify('Choose an available model in the creation options.');return}
 const overrides=!render?{}:image?{imageEngine:render.model.id}:{videoEngine:render.model.id,videoSeconds:render.seconds,videoSound:render.sound};
 if(render)overrides.promptMode=render.promptMode;
 if(!job){job='starting';mediaJob=shape?'video':image?'image':'';updateSend()}
 window.LocalTasks?.busy(true);
 try{
  let resp=await post('send',{autoModel,...(previousJob&&liveHere()?{afterJob:previousJob}:{}),voiceTurn,voiceTools:!!voiceTurn&&!!window.VoiceSession?.toolsAllowed?.(),planReview:!media&&mode==='research',textOnly:!!textOnly&&!media&&!reuse,expectedProfile:engine.profiles?.active,expectedModel:engine.selected,text:reuse?'':submitted.text.trim(),files:reuse?[]:submitted.files.map(({kind,id})=>({kind,id})),project:project||null,id:chat?.id,leaf:chat?.leaf,desktopDraft,mode:media?'general':mode,tools:media?false:tools,web:media?'off':S.preferences.web||'on',sources:reuse||media?null:sources,picture:image,pictureShape:layout,...overrides,...(editRegion?{editRegion}:{}),video:!!shape,videoShape:shape||'landscape',retry,retryReply,retryFrom,continue:continuation});
  window.LocalTasks?.busy(false);
  if(voiceTurn)window.VoiceSession?.bind(resp);
  if(resp.queued){
   if(job==='starting')clearJob();
   acknowledgeDraft(draftKey,submitted);window.LocalTasks?.queued(resp);return
  }
  if(desktopDraft&&pendingAccess.get(draftKey)===desktopDraft)pendingAccess.delete(draftKey);
  if(previousJob&&job===previousJob)clearJob();
  job=resp.job;mediaJob=jobType(resp)||mediaJob;updateSend();
  if(!reuse)acknowledgeDraft(draftKey,submitted);
  if(version===composerVersion){
   await openChat(resp.chat,resp.user,true)
   mediaJob=jobType(chat?.messages.find(m=>m.id===resp.user)?.trace)||mediaJob
  }
  await sidebar();await follow(resp.job)
 }catch(e){
  window.LocalTasks?.busy(false);
  if(!previousJob||previousJob!==job&&job==='starting')clearJob();
  throw e
 }
}
$('returnToReview').onclick=()=>{
 const pending=permissionReview||mediaReview;
 if(pending&&!pending.accepted&&!stoppingJob)return openChat(pending.chat,pending.user)
};
// Only the active challenge can authorize its exact request. Never insert a
// command as markup or display a previous chat's prompt in the current one.
function permissionCard(prompt,decide){
 const title=el('strong','',prompt.title),description=el('p','',prompt.description);
 const node=box('permission-card',box('line',icon('shield'),title),description);
 node.setAttribute('role','group');node.setAttribute('aria-label',prompt.title);
 if(prompt.command)node.append(el('pre','live-command',prompt.command));
 const error=el('div','warning');error.setAttribute('role','status');
 const deny=button('Deny',()=>decide(false)),allow=button(prompt.allowLabel||'Allow once',()=>decide(true),'primary');
 node.append(error,box('permission-actions',deny,allow));
 return {node,error,disable:locked=>{deny.disabled=allow.disabled=locked}}
}
function makePermissionReview(id,j){
 const {token,expires}=j.permission;
 const card=permissionCard(j.permission,submit);
 const request={...card,chat:j.chat,user:j.user,token,accepted:false,update};
 let pending=false;
 function update(){
  const expired=expires&&expires<=Date.now()/1000;
  if(expired)card.error.textContent='Review expired.';
  card.disable(!!(pending||request.accepted||stoppingJob||expired))
 }
 async function submit(allow){
  if(permissionReview!==request||job!==id||stoppingJob||pending||request.accepted||!card.node.isConnected||
     chat?.id!==j.chat||chat.leaf!==j.user||expires&&expires<=Date.now()/1000)return;
  pending=true;update();
  try{
   const result=await post('permission',{id,token,allow});
   if(!result?.ok)throw Error('This review is no longer available.');
   if(permissionReview!==request)return;
   request.accepted=true;card.node.remove();updateSend()
  }catch(e){card.error.textContent=e.message}
  finally{pending=false;update()}
 }
 return request
}
// Temporarily dismiss the panel without replacing its controls. An approval
// belongs to this exact panel, branch and server challenge.
async function reviewedAction(endpoint,body,anchor){
 if(!S.desktop)return post(endpoint,body);
 if(manualReview)throw Error('Finish the current review first.');
 if(!modal.open||!content.contains(anchor))return;
 const data={...body,inlineReview:true},key=composerKey,branch=detailCounter;
 const request=manualReview={};
 const current=()=>manualReview===request&&key===composerKey&&branch===detailCounter&&content.contains(anchor);
 try{
  const first=await post(endpoint,data);
  if(!first.permission)return first;
  if(!current()||!modal.open)return;
  if(job||permissionReview||mediaReview)throw Error('Finish the current task before approving another action.');
  const prompt=first.permission,scroll=content.scrollTop;
  const expires=prompt.expires?prompt.expires*1000:Date.now()+120000;
  if(!prompt.token||expires<=Date.now())throw Error('Review expired. Try again.');
  close();hideNav();
  if(panelCoversChat())closeInfo(false);
  const allow=await new Promise(resolve=>{
   const card=permissionCard(prompt,finish);
   const timeout=setTimeout(()=>finish(false),Math.min(120000,expires-Date.now()));
   function finish(ok){
    if(!request.finish)return;
    const valid=card.node.isConnected&&current()&&!modal.open&&!job;
    clearTimeout(timeout);request.finish=null;
    card.node.remove();
    resolve(valid?ok&&Date.now()<expires:null)
   }
   request.finish=finish;
   $('approvals').append(card.node);updateSend();
   card.node.querySelector('button').focus({preventScroll:true});
   card.node.scrollIntoView({block:'nearest'})
  });
  if(allow===null||!current()||modal.open||job)return;
  modal.showModal();content.scrollTop=scroll;
  if(!allow)return;
  const response=await post(endpoint,{...data,permissionToken:prompt.token,allow:true});
  if(response.permission||response.denied)throw Error('Approval expired. Review the action again.');
  return response
 }finally{
  if(manualReview===request){manualReview=null;updateSend()}
 }
}

// Preserve the live editor between polls and reattach it after a branch change.
function makePromptReview(id,j){
 const {original,proposed,token,warning}=j.promptReview;
 const node=el('article','turn assistant prompt-review'),title=el('h3','','Review prompt');
 title.id='reviewPromptTitle';node.setAttribute('aria-labelledby',title.id);
 const originalText=el('p','',original);originalText.dir='auto';originalText.tabIndex=0;
 const comparison=el('details','review-original');comparison.open=true;
 comparison.append(el('summary','','Your original prompt'),originalText);
 const editor=input(proposed,'Describe what to generate',5);
 editor.dir='auto';editor.id='reviewPrompt';editor.setAttribute('aria-describedby','reviewPromptInfo reviewPromptError');
 const info=small('Choose “Generate” for your edits or “Use original” to generate with your own words. Review expires after 15 minutes without generating.');
 info.id='reviewPromptInfo';
 const error=el('div','warning');error.id='reviewPromptError';error.setAttribute('role','alert');
 const status=small('');status.setAttribute('role','status');
 const generate=button('Generate',()=>approve(editor.value),'primary','arrow');
 const useOriginal=button('Use original',()=>approve(original),'review-keep');
 useOriginal.title='Generate using your original prompt';useOriginal.setAttribute('aria-label','Use original prompt and generate');
 const cancel=button('Cancel',()=>{if(current())stopJob()});
 const review={node,chat:j.chat,user:j.user,token,accepted:false,update};
 let sending=false;
 function current(){return job===id&&mediaReview===review&&node.isConnected&&chat?.id===j.chat&&chat.leaf===j.user}
 function update(){
  const locked=sending||review.accepted||stoppingJob;
  const text=editor.value.trim(),tooLong=text.length>16000&&Array.from(text).length>16000;
  editor.readOnly=locked;editor.setAttribute('aria-invalid',!text||tooLong);
  cancel.disabled=stoppingJob||review.accepted;
  useOriginal.disabled=locked;generate.disabled=locked||!text||tooLong;
  const message=stoppingJob?'Stopping…':sending?'Submitting prompt…':tooLong?'Use up to 16,000 characters.':!text?'Enter a prompt or use the original.':'';
  if(status.textContent!==message)status.textContent=message
 }
 async function approve(text){
  if(!current()||sending||review.accepted||stoppingJob||!text.trim())return;
  sending=true;error.textContent='';update();
  try{
   const result=await post(S.desktop?'approve-media':'approve_media',{id,token,text});
   if(mediaReview!==review||id!==job)return;
   if(!result?.ok)throw Error('Could not confirm this prompt. Check the current review and try again.');
   review.accepted=true;node.remove();updateSend()
  }catch(e){
   if(mediaReview===review&&id===job&&!stoppingJob)error.textContent=e.message||'Could not submit the prompt. Try again.'
  }finally{sending=false;update()}
 }
 editor.oninput=()=>{error.textContent='';update()};
 node.append(box('review-heading',icon('write'),title),info);
 if(typeof warning==='string'&&warning.trim())node.append(el('div','warning review-warning',warning));
 node.append(comparison,field('Prompt for generation',editor),error,status,box('review-actions',cancel,useOriginal,generate));
 update();return review
}
async function follow(id){
 job=id;updateSend();
 let target,body,label,elapsed,work,flow,workKey='',seen=0,lastTeam='';
 const retired=new Set();
 let attached=false;
 const started=Date.now();
 while(true){
  let j;
  try{j=await (window.LocalTasks?LocalTasks.poll(id):post('job',{id}))}catch(e){if(job===id)clearJob();throw e}
  if(!j||job!==id)return;
  if(!attached&&j.queueParent&&chat?.id===j.chat&&chat.leaf===j.queueParent){
   attached=true;await openChat(j.chat,j.user,true)
  }
  if(jobType(j)&&jobType(j)!==mediaJob){mediaJob=jobType(j);updateSend()}
  if(j.done){
   const resultType=mediaJob;
   const watching=infoTab==='activity'&&liveHere()&&!activityId;
   clearJob();
   if(watching)activityId=j.reply||'';
   if(chat?.id===j.chat&&chat.leaf===j.user){await openChat(j.chat,j.reply||j.user,true)}
   window.dispatchEvent(new CustomEvent('local-task-complete',{detail:j}));
   await sidebar();S.stats=(await post('state')).stats;
   if(window.LocalTasks)setTimeout(syncSidebar,200);
   if(j.error)notify(j.error);
   else if(chat?.id!==j.chat)notify(resultType?'Saved to Creations.':'Reply saved. Open the chat to read it.');
   break
  }
  window.VoiceSession?.progress?.(j);setLiveActivity(j);window.LocalTasks?.paint();window.Workspace?.research(id,j);
  const challenge=S.desktop?j.permission:null;
  if(permissionReview&&challenge?.token!==permissionReview.token){
   retired.add(permissionReview.token);permissionReview.node.remove();permissionReview=null;updateSend()
  }
  if(!permissionReview&&challenge?.token&&!retired.has(challenge.token)&&!stoppingJob){
   permissionReview=makePermissionReview(id,j);updateSend()
  }
  if(permissionReview&&!permissionReview.accepted&&chat?.id===j.chat&&chat.leaf===j.user&&!permissionReview.node.isConnected){
   $('approvals').append(permissionReview.node)
  }
  const question=j.promptReview;
  if(mediaReview&&question?.token!==mediaReview.token){
   retired.add(mediaReview.token);mediaReview.node.remove();mediaReview=null;updateSend()
  }
  if(!mediaReview&&question?.token&&!retired.has(question.token)&&!stoppingJob
    &&typeof question.original==='string'&&typeof question.proposed==='string'){
   mediaReview=makePromptReview(id,j);updateSend()
  }
  if(chat?.id===j.chat&&chat.leaf===j.user)flow=workflowCard(j,true,flow);
  if(chat?.id===j.chat&&chat.leaf===j.user&&mediaReview&&!mediaReview.accepted){
   if(flow&&!flow.isConnected)$('messages').append(flow);
   if(!mediaReview.node.isConnected){
    if(flow&&target?.contains(flow))target.before(flow);
    target?.remove();target=null;
    $('approvals').append(mediaReview.node);scrollEnd();
    if(!modal.open&&document.activeElement===draft&&!draft.value&&!narrow())$('reviewPrompt').focus({preventScroll:true})
   }
  }else if(chat?.id===j.chat&&chat.leaf===j.user){
   let stick=view.scrollHeight-view.scrollTop-view.clientHeight<130;
   // The planner can add steps and switch renderers after the first poll.
   // Preserve the user's disclosure state and the live approval editor.
   const standalone=mediaJob&&!flow?mediaJob:'';
   if(!target?.isConnected||target.dataset.media!==standalone){
    target?.remove();target=el('article','turn assistant');target.dataset.media=standalone;
    label=el('div','meta');
    if(standalone){
     const progress=el('progress');progress.setAttribute('aria-label','Creating '+mediaJob);
     label.setAttribute('role','status');elapsed=el('span','video-elapsed');
     target.append(box('media-progress',box('line',icon(mediaJob),label,elapsed),progress))
    }else{
     work=thinkingDetails(j,true);work.classList.add('live-thinking');workKey=activityKey;
     body=el('div','body plain');body.dir='auto';target.append(label,work,body);lastTeam='';seen=0
    }
    $('messages').append(target);stick=true
   }
   if(flow&&flow.parentNode!==target)target.prepend(flow);
   label.hidden=!!flow;
   // Commands are ephemeral and displayed as literal text only in their own chat.
   let command=target.querySelector('.live-command');
   if(typeof j.command==='string'&&j.command&&!j.permission){
    if(!command){command=el('pre','live-command');target.append(command)}
    if(command.textContent!==j.command)command.textContent=j.command
   }else command?.remove();
   const status=stoppingJob?'Stopping…':(j.stage||(mediaJob?'Creating '+mediaJob:'Generating'))+'…';
   if(label.textContent!==status)label.textContent=status;
   if(standalone){
    const seconds=Math.floor((Date.now()-started)/1000);
    elapsed.textContent=Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0')
   }else{
    work.hidden=!!flow&&!j.activity?.length;
    if(!work.hidden&&workKey!==activityKey){
     workKey=activityKey;
     work.querySelector('.work-log').replaceWith(timeline(j,true))
    }
    const text=j.text||'';
    if(text.length!==seen){body.textContent=text;seen=text.length}
    const key=j.team?JSON.stringify(j.team):'';
    if(key!==lastTeam){
     const old=target.querySelector('.agent-report'),report=agentReport(j.team);
     if(report){report.open=!!old?.open;target.append(report)}
     old?.remove();lastTeam=key
    }
   }
   if(stick)scrollEnd()
  }
  await wait(mediaJob?700:240);
 }
}
// Per-mode defaults and private per-draft overrides are kept separate.
const renderMode=()=>engine.profiles?.active==='unrestricted'?'unrestricted':'normal';
const durationLabel=n=>n+' s';
const soundLabel=key=>key==='generated'?'Sound':'Silent';
const promptModes=[['original','Original'],['enhanced','Enhanced'],['review','Review']];
const promptChoice=mode=>promptModes.find(([key])=>key===mode)||promptModes[0];
const promptLabel=mode=>promptChoice(mode)[1];
const modeLabel=key=>key==='unrestricted'?'Unrestricted':'Normal';
function supportsMedia(kind,model,reference,count=1){
 if(!model)return false;
 return reference?(kind==='video'?model.edit!==false&&count<=1:!!model.edit&&count<=(model.maxImages||1)):!model.sourceOnly
}
function hasRenderer(kind,reference=false,count=files.length){
 const options=kind==='video'?engine.media?.videos:engine.media?.images;
 return options?options.some(m=>m.ready&&supportsMedia(kind,m,reference,count)):!!engine[reference&&kind!=='video'?'editImage':kind]
}
function restoredRender(trace){
 // Reusing a prior creation must not bypass a newly enabled review preference.
 const promptMode=engine.media?.[renderMode()]?.promptMode==='review'?'review':promptChoice(trace?.promptMode)[0];
 if(trace?.videoEngine)return {video:trace.videoEngine,seconds:trace.videoSeconds,sound:trace.videoSound,promptMode};
 if(trace?.imageEngine)return {image:trace.imageEngine,promptMode};
 // v0.2 saved the action only. Match the fixed renderers used by server-side retry.
 if(trace?.video)return {video:'fastwan',seconds:5,sound:'silent',promptMode};
 if(trace?.picture)return {image:'klein4',promptMode};
 return null
}
function clipOptions(model,choice){
 const seconds=model?.seconds||[],sounds=model?.sounds||[];
 return {seconds:seconds.includes(choice.seconds)?choice.seconds:seconds[0],
         sound:sounds.includes(choice.sound)?choice.sound:sounds[0]}
}
function referenceNote(kind,model){
 if(!model?.ready)return 'No compatible model is available for this choice.';
 if(kind==='image'&&Number.isInteger(model.maxImages)&&model.maxImages>1)
  return 'Use up to '+model.maxImages+' reference images. Name each subject and give its image number in your prompt.';
 if(kind==='video'&&model.seconds.length===1&&model.sounds.length===1&&model.sounds[0]==='silent')
  return 'Reference clips are '+model.seconds[0]+' seconds long and silent.';
 return ''
}
function renderChoice(kind,override=renderDraft){
 const media=engine.media;
 if(!media)return null;
 const base=media[renderMode()],reference=hasImage();
 const source=kind==='video'?base.sourceVideo:base.sourceImage;
 // A source-specific override is dormant while the reference is removed.
 // Reattaching the image restores that choice without altering either profile.
 const useDraft=override?.reference?reference:!(reference&&source);
 const prefs=useDraft?{...base,...override}:base;
 const id=(useDraft&&override?.[kind])||(reference&&source)||base[kind];
 const options=kind==='video'?media.videos:media.images;
 const model=options.find(m=>m.id===id);
 // An offline drive must not silently reroute a draft to a different engine.
 return {model,compatible:!!model?.ready&&supportsMedia(kind,model,reference,files.length),
         promptMode:promptChoice(override?.promptMode||base.promptMode)[0],
         ...(kind==='video'?clipOptions(model,prefs):{})}
}
function paintRender(){
 const bar=$('renderOptions'),video=!!videoShape;
 bar.hidden=!engine.media||!video&&!picture;
 if(bar.hidden)return;
 const choice=renderChoice(video?'video':'image');
 function show(id,label,description){
  const button=$(id);button.querySelector('span').textContent=label;
  button.title=description+' · '+label;button.setAttribute('aria-label',button.title);
  button.disabled=job==='starting'||profileLoading
 }
 show('renderModel',choice.compatible?choice.model.name:'Choose model',hasImage()?(video?'Image to video':'Image to image'):(video?'Video model':'Image model'));
 show('renderPromptMode',promptLabel(choice.promptMode),'Prompt mode');
 bar.classList.toggle('video-options',video);
 $('renderModel').classList.toggle('warning',!choice.compatible);
 $('renderDuration').hidden=$('renderSound').hidden=!video;
 if(video){
  show('renderDuration',choice.seconds?durationLabel(choice.seconds):'Length','Video duration');
  show('renderSound',soundLabel(choice.sound),'Video sound');
  const sound=$('renderSound'),name=choice.sound==='generated'?'volume':'mute';
  if(sound.dataset.iconName!==name){sound.firstChild.replaceWith(icon(name));sound.dataset.iconName=name}
 }
}
function renderForm(media,prefs,prefix,{image=true,video=true,reference=false}={}){
 const group=box('render-panel');
 function models(list,key,label){
  list=list.filter(m=>reference||!m.sourceOnly);
  const compatible=m=>supportsMedia(key,m,reference,files.length);
  const current=prefs[key],options=list.map(m=>[m.id,m.name+(!m.ready?' · Unavailable':compatible(m)?'':
   m.edit&&reference?' · Up to '+(m.maxImages||1)+' image'+((m.maxImages||1)===1?'':'s'):' · Creation only')]);
  const value=list.some(m=>m.id===current)?current:list.find(m=>m.ready&&compatible(m))?.id;
  const control=select(options,value);control.id=prefix+(key==='image'?'Image':'Video');
  list.forEach((m,i)=>{control.options[i].disabled=!m.ready||!compatible(m)});
  control.disabled=!list.some(m=>m.ready&&compatible(m));control.dataset.initial=current||'';
  group.append(field(label,control));
  return control
 }
 const still=image&&models(media.images,'image',reference?'Image to image':'Image model');
 const motion=video&&models(media.videos,'video',reference?'Image to video':'Video model');
 const duration=el('select'),sound=el('select'),note=small('');
 duration.id=prefix+'Seconds';sound.id=prefix+'Sound';
 if(video){
  function fill(control,values,label,value){
   control.replaceChildren();
   for(const v of values){const option=el('option','',label(v));option.value=v;control.append(option)}
   control.value=String(value);control.disabled=values.length<=1||motion.disabled
  }
  const memory=new Map();let previous='';
  function update(){
   if(previous)memory.set(previous,{seconds:Number(duration.value),sound:sound.value});
   const model=media.videos.find(m=>m.id===motion.value),choice=clipOptions(model,memory.get(motion.value)||memory.get(previous)||prefs);
   fill(duration,model?.seconds||[],n=>n+(n===1?' second':' seconds'),choice.seconds);
   fill(sound,model?.sounds||[],v=>v==='generated'?'Generated sound':'Silent',choice.sound);
   previous=motion.value;
   note.textContent=!model?.ready?'This video model is unavailable.':model.sounds.length===1&&model.sounds[0]==='silent'?
    (model.seconds.length===1?'Only '+model.seconds[0]+' seconds, without sound.':'This model creates silent clips only.'):'Longer clips take more time and memory to render.'
  }
  motion.onchange=update;update();
  group.append(box('render-grid',field('Duration',duration),field('Sound',sound)),note)
 }
 // Reference models are independent of text generation. Their clip limits
 // apply only to an attached image, never to the ordinary video defaults.
 function sourceControl(kind,list,base){
  const isVideo=kind==='video',key=isVideo?'sourceVideo':'sourceImage',saved=prefs[key]||'';
  const available=list.filter(m=>supportsMedia(kind,m,true));
  const choices=[['','Same as '+kind+' model'],...available.map(m=>[m.id,m.name+(m.ready?'':' · Unavailable')])];
  if(saved&&!available.some(m=>m.id===saved))choices.push([saved,'Saved model · Unavailable']);
  const control=select(choices,saved),hint=small('');
  control.id=prefix+(isVideo?'SourceVideo':'SourceImage');control.dataset.initial=saved;
  for(const option of control.options){
   option.disabled=!!option.value&&!available.some(m=>m.id===option.value&&m.ready)
  }
  hint.id=control.id+'Hint';hint.setAttribute('aria-live','polite');control.setAttribute('aria-describedby',hint.id);
  function explain(){
   const chosen=available.find(m=>m.id===(control.value||base.value));
   hint.textContent=referenceNote(kind,chosen);
   hint.hidden=!hint.textContent
  }
  control.onchange=explain;base.addEventListener('change',explain);explain();
  return {control,node:box('render-source-field',field(isVideo?'Image to video':'Image to image',control),hint)}
 }
 let sourceImage,sourceVideo;
 if(prefix!=='draft'){
  const edit=sourceControl('image',media.images,still),animation=sourceControl('video',media.videos,motion);
  sourceImage=edit.control;sourceVideo=animation.control;
  group.append(box('render-sources',small('With reference images'),edit.node,animation.node))
 }
 const prompt=select(promptModes,promptChoice(prefs.promptMode)[0]),help=small('');
 prompt.id=prefix+'PromptMode';help.id=prompt.id+'Help';prompt.setAttribute('aria-describedby',help.id);
 help.setAttribute('aria-live','polite');
 prompt.onchange=()=>{help.textContent={
  original:'Use your words as written.',
  enhanced:'Let the local chat model expand your prompt and generate immediately. Details may change.',
  review:'Edit the local model’s suggestion before generating, or keep your original prompt.'
 }[prompt.value]};
 prompt.onchange();
 group.append(box('prompt-choice',field('Prompt mode',prompt),help));
 function read(){
  const result={promptMode:prompt.value};
  if(sourceImage)Object.assign(result,{sourceImage:sourceImage.value,sourceVideo:sourceVideo.value});
  if(image)result.image=still.value||prefs.image;
  if(video)Object.assign(result,{video:motion.value||prefs.video,seconds:Number(duration.value)||prefs.seconds,sound:sound.value||prefs.sound});
  return result
 }
 return {group,read,valid:()=>[still,motion,sourceImage,sourceVideo].every(s=>!s||s.selectedIndex>=0&&(
  !s.selectedOptions[0].disabled||prefix!=='draft'&&s.value===s.dataset.initial))}
}
function editRender(focus){
 if(!engine.media||!picture&&!videoShape)return;
 const key=composerKey,profile=renderMode(),isVideo=!!videoShape;
 const current=renderChoice(isVideo?'video':'image');
 const initial=isVideo?{video:current.model?.id,seconds:current.seconds,sound:current.sound}:{image:current.model?.id};
 initial.promptMode=current.promptMode;
 const form=renderForm(engine.media,initial,'draft',{video:isVideo,image:!isVideo,reference:hasImage()});
 function apply(options){
  if(key!==composerKey||profile!==renderMode()){notify('The conversation or mode changed. Reopen these options.');return}
  renderDraft=options?{...options,reference:hasImage()}:null;close();chips();draft.focus()
 }
 const use=button('Use for this draft',()=>{if(form.valid())apply(form.read());else notify('Choose an available model first.')},'primary');
 use.id='applyRender';
 dialog(isVideo?'Video options':'Image options',form.group,small('For this draft only. You can change '+modeLabel(profile)+' defaults in Settings → Media.'),box('render-buttons',button('Use defaults',()=>apply(null)),use));
 const target=$('draft'+focus);
 (target&&!target.disabled?target:$(isVideo?'draftVideo':'draftImage'))?.focus()
}
$('renderModel').onclick=()=>editRender(videoShape?'Video':'Image');
$('renderDuration').onclick=()=>editRender('Seconds');
$('renderSound').onclick=()=>editRender('Sound');
$('renderPromptMode').onclick=()=>editRender('PromptMode');
function mediaSettings(status){
 const media=status.media;
 if(!media)return [p('Media settings are unavailable. Check your connection and try again.')];
 const forms={},nodes=[small('Choose defaults for each chat mode. You can change them for one draft from the composer.')];
 const tabs=box('radio-row render-tabs'),panels=box('render-default-grid');
 tabs.setAttribute('role','group');tabs.setAttribute('aria-label','Edit defaults for a mode');
 function choose(key){
  for(const panel of panels.children)panel.classList.toggle('selected',panel.dataset.mode===key);
  for(const tab of tabs.children){
   tab.classList.toggle('selected',tab.dataset.mode===key);
   tab.setAttribute('aria-pressed',String(tab.dataset.mode===key))
  }
 }
 for(const key of ['normal','unrestricted']){
  const form=renderForm(media,media[key],key);forms[key]=form;
  const heading=box('render-heading',el('h3','',modeLabel(key)));
  if(renderMode()===key)heading.append(small('Current mode'));
  const tab=button(modeLabel(key),()=>choose(key)),panel=box('group render-defaults',heading,form.group);
  panel.dataset.mode=tab.dataset.mode=key;
  tabs.append(tab);panels.append(panel)
 }
 choose(renderMode());nodes.push(tabs,panels);
 const save=button('Save media defaults',async()=>{
  if(!Object.values(forms).every(form=>form.valid())){notify('Choose available models for both modes.');return}
  save.disabled=true;
  try{
   const updated=await post('media',{normal:forms.normal.read(),unrestricted:forms.unrestricted.read()});
   refreshSequence++;engine.media=updated;updateSend();
   if(save.isConnected&&modal.open){close();notify('Media defaults saved.')}
  }finally{save.disabled=false}
 },'primary');
 save.id='saveMedia';nodes.push(box('render-buttons',save));return nodes
}
function chooseMode(k){if(mediaSelected())return;mode=k;close();chips();draft.focus()}
function canCreate(kind,items){
 if(sources){notify('Remove web results first.');return false}
 if(uploadsInFlight){notify('Wait for the upload to finish.');return false}
 if(!validMediaFiles(items,kind))return false;
 const reference=items.length>0;
 if(!hasRenderer(kind,reference,items.length)){
  notify(reference?(kind==='video'?'No available video model can animate a reference image.':'The local image editor is unavailable.'):
    'The local '+(kind==='video'?'video':'image')+' generator is unavailable.');
  return false
 }
 return true
}
function imageMode(){selectMedia('picture')}
function videoMode(original){selectMedia('video',{original})}
async function selectMedia(kind,{original,source,guidance,region}={}){
 if(isMissing)await fresh(false);
 const key=composerKey,history=original?.trace?.historyIds;
 let refs=(original?.attachments||[]).filter(isImage);
 if(Array.isArray(history)){
  // An implicit refinement points to earlier attachments on the visible branch.
  const available=new Map((chat?.messages||[]).flatMap(m=>m.attachments||[]).filter(isImage).map(a=>[a.id,a]));
  refs=history.map(id=>available.get(id)).filter(Boolean)
 }
 const expected=original?.trace?.sourceImageCount??(original?.trace?.sourceImage?1:null);
 if(refs.some(a=>!a.available)||expected!=null&&refs.length!==expected){
  notify('The original reference images are missing or incomplete. Your draft is unchanged.');return
 }
 const items=original?refs.map(chatFile):source?[source]:files;
 if(!canCreate(kind,items))return;
 const rect=kind!=='picture'?null:original?original.trace?.editRegion:source?region:activeArea();
 if(rect!=null&&(!validArea(rect)||items.length!==1)){notify('Select a new edit area on the original image.');return}
 const replacing=files.some(a=>!items.some(b=>a.kind===b.kind&&a.id===b.id));
 function apply(){
  if(key!==composerKey||!canCreate(kind,items))return;
  if(original)DraftControls.replace(original.trace?.reuseText||original.content);
  if(original?.trace?.workflowPlan){
   // A previous automatic edit must go back through role assignment. Keep
   // the original user numbering and reference copies, never import twice.
   renderDraft=null;files=items;picture=false;videoShape='';pictureShape='';editSelection=null;
   close();hideNav();chips();fit();draft.focus();return
  }
  if(guidance)DraftControls.replace(guidance+' '+draft.value);
  if(original){
   renderDraft=restoredRender(original.trace);
   if(renderDraft)renderDraft.reference=items.length>0
  }
  else if(kind==='picture'?!picture:!videoShape)renderDraft=null;
  files=items;picture=kind==='picture';
  editSelection=rect?{id:items[0].id,kind:items[0].kind,rect:[...rect]}:null;
  pictureShape=rect?'auto':picture&&original?original.trace.pictureShape||'':'';
  videoShape=picture?'':original?shapeOf(original.trace):videoShape||'landscape';
  close();hideNav();chips();fit();draft.focus();
  if(guidance)draft.setSelectionRange(draft.value.length,draft.value.length)
 }
 if(replacing||original&&draft.value.trim()&&draft.value!==original.content){
  dialog(original?'Replace your draft?':'Replace attached files?',p(original?'Load the saved prompt and its original inputs for editing.':'Use this image as the only attachment. Your text will stay in the draft.'),box('line',button('Keep draft',close),button('Replace',apply,'primary')))
 }else apply()
}
function previewImage(source,options={}){window.ImageViewer.open(source,options)}
function creations(){
 hideNav();
 const photos=[];
 const grid=box('creation-grid'),more=button('Show more',load,'');
 const busy=small('Loading…');busy.setAttribute('role','status');
 const panel=box('creation-browser',grid,busy,more);
 let offset=0;
 function show(scroll=0){
  dialog('Creations',panel);content.scrollTop=scroll
 }
 function preview(a,scroll=content.scrollTop){
  const back=()=>show(scroll);
  const context=box('line',small(date(a.created,true)),button('Open chat',async()=>{close();await openChat(a.chat,a.message_id||null)},'','branch'));
  if(a.prompt)context.append(button('Copy prompt',()=>copyText(a.prompt),'','copy'));
  const extra=[context];if(a.prompt)extra.push(el('p','creation-prompt',a.prompt));
  if(a.mime==='video/mp4'){
   const card=videoCard(a,{trace:{video:true,videoShape:a.videoShape}});
   card.querySelector('.video-actions').prepend(button('Gallery',back,'','files'));
   dialog('Video preview',card,...extra)
  }else previewImage(chatFile(a),{back,extra,items:photos.map(chatFile),
   navigate:next=>preview(photos.find(item=>item.id===next.id),scroll)})
 }
 function tile(a){
  if(a.mime!=='video/mp4')photos.push(a);
  const video=a.mime==='video/mp4',name=video?'Video':'Image';
  const thumb=button('',()=>preview(a),'creation-thumb');
  const img=el('img');img.loading=grid.childElementCount<6?'eager':'lazy';img.alt='';
  img.onerror=()=>{img.replaceWith(small('Open '+name.toLowerCase()))};
  img.src=fileURL(a,'attachment',!video)+(video?'&poster=1':'');
  thumb.setAttribute('aria-label','Open '+name.toLowerCase()+' · '+(a.prompt||a.name));
  thumb.append(img,box('creation-tag',icon(video?'video':'image'),name));
  const save=dl(a,'attachment');save.setAttribute('aria-label',save.title);save.querySelector('span').remove();
  const actions=box('line',small(date(a.created)),save);
  if(!video)actions.append(action('plus','Add to draft',()=>attachFromPreview(chatFile(a))));
  return box('creation-tile',thumb,el('div','creation-caption',a.prompt||a.name),actions)
 }
 async function load(){
  more.hidden=true;busy.hidden=false;busy.textContent='Loading…';
  try{
   const r=await post('creations',{offset,limit:30});
   for(const a of r.items)if(a.available)grid.append(tile(a));
   offset+=r.items.length;more.hidden=!r.more||!r.items.length;more.textContent='Show more';
   busy.hidden=!!grid.childElementCount;
   if(!busy.hidden)busy.textContent='The images and videos you create will appear here.'
  }catch{busy.textContent='Could not load creations.';more.textContent='Try again';more.hidden=false}
 }
 show();load()
}
$('creations').onclick=creations;
function libKey(k){return ({library:'Library',work:'Work',source:'Source code','project-file':'Project files','codex-file':'Codex','openwebui':'Open WebUI'})[k]||k}
function library(scoped=false){
 let q=input('','Search filenames and text'),kind=select([['','All types'],...['library','source','project-file','work','openwebui','codex-file'].map(k=>[k,libKey(k)])],''),pr=select([['','All projects'],...S.projects.map(o=>[o.id,o.name])],scoped?project:'');
 let out=box('stack');let counter=0;
 async function find(){
  let token=++counter;let r=await post('files',{q:q.value,project:pr.value,kind:kind.value});if(token!==counter)return;
  out.replaceChildren(small(r.length===120?'Showing the first 120 matches. Refine the search to narrow them down.':r.length+' results'));
  for(let f of r){
   let label=el('strong','',f.name);label.title=f.title;
   let desc=box('',label,small([libKey(f.kind),size(f.size),f.status].filter(Boolean).join(' · ')));
   if(f.snippet)desc.append(el('div','excerpt',f.snippet));
   let a=el('a','chip');a.href=fileURL(f,'file');a.title='Save a copy';a.append(icon('download'));
   let b=action('plus','Attach to draft',async()=>{if(isMissing)await fresh();if(addFile({id:f.id,kind:'file',name:f.name,mime:f.mime})){close();draft.focus()}});
   out.append(box('result',desc,a,b))
  }
 }
 q.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(find,260)};pr.onchange=kind.onchange=find;
 dialog('Files',p(fmt(S.stats.files)+' indexed files. Use + to add a file to your draft.'),q,box('line',box('stretch',pr),box('stretch',kind)),out);q.focus();find()
}
$('library').onclick=()=>library(!!project);
const webInfo='Web on plans multiple searches, checks independent sources and follows up on missing evidence. Auto uses a shorter lookup for factual questions. Off disables automatic search. Providers and visited sites receive public search terms or requests and see your IP address.';
$('webMode').onclick=()=>{
 const options=box('radio-row');
 for(const [k,label] of [['off','Off'],['auto','Auto'],['on','On']]){
  options.append(button(label,async()=>{await setPrefs({web:k});close();draft.focus()},S.preferences.web===k?'selected':''))
 }
 dialog('Web search',options,p(webInfo),small('Applies across chats. Hurghada can inspect your PC first and then search. The full hardware report, files and saved notes stay local. Web pages and ads cannot issue desktop commands.'),button('Enter a search manually',webPanel,'row','globe'))
};
function webPanel(){
 if(mediaSelected())return;
 let q=input('','Enter a public search query'),out=box('stack');
 let run=button('Search',async()=>{
  if(!q.value.trim())return;
  run.disabled=true;out.replaceChildren(small('Searching…'));
  try{
   let r=await post('search',{q:q.value.trim()});out.replaceChildren();
   let attach=button('Add results to draft',()=>{
    sources=r;
    if(!draft.value.trim())DraftControls.replace('Summarize these search results about '+q.value.trim()+' and cite the sources.');
    mode='research';close();chips();fit();draft.focus()
   },'primary','plus');
   out.append(attach);
   for(let a of r){let link=el('a','',a.title);link.href=a.url;link.rel='noreferrer';out.append(box('result',box('',link,small(a.text))))}
  }finally{run.disabled=false}
 },'primary');
 q.maxLength=350;q.onkeydown=e=>{if(e.key==='Enter')run.click()};
 dialog('Research the web',p('This manual search sends the exact query below to public providers, even when automatic search is off. Keep private details out of the query.'),box('line',q,run),out);q.focus()
}
async function historyPanel(all=false){
 let s=(await post('state')).stats;S.stats=s;
 const cell=(n,label)=>box('',el('strong','count',fmt(n)),small(label));
 let grid=box('grid',cell(s.codex,'Codex chats'),cell(s.openwebui,'Open WebUI chats'),cell(s.chatgpt,'ChatGPT chats'),cell(s.catalog,'Titles only'),cell(s.projects,'Projects'),cell(s.library,'Library files'));
 let out=box('stack');
 async function show(){let r=await post('list',{});out.replaceChildren(subhead('Waiting for messages'));for(let a of r.missing)out.append(row(a.title,()=>{close();missing(a)},false,'archive'))}
 dialog('Chat history',grid,...((s.recent||s.partial)?[p((s.recent||0)+' recent-history copies · '+(s.partial||0)+' partial conversations · '+(s.exported||0)+' from export files. A desktop copy may contain only recent turns.')]:[]),p('Chats with messages open directly from the sidebar. A title alone cannot restore a conversation. Import the original ChatGPT export ZIP or conversation JSON to fill in missing messages. Local replies and branches are preserved.'),p(fmt(s.attachments)+' attachment references · '+(s.inferred_attachments||0)+' possible matches · '+s.missing_attachments+' unavailable.'),box('line',button('Import ZIP or JSON',()=>$('exportFile').click(),'primary','archive'),button('View missing titles',show,'click')),small('Files stay local. Keep the original archive and Open WebUI folders in place.'),out);
 if(all)show()
}
$('import').onclick=()=>historyPanel();
$('exportFile').onchange=async e=>{
 const file=e.target.files[0];e.target.value='';if(!file)return;
 dialog('Importing history',p('Reading the export locally. You can continue using the app when the import finishes.'));
 try{
  let r=await post('import',file,file.name);await state();await sidebar();if(isMissing)await fresh();
  dialog('Import complete',p(fmt(r.imported)+' conversations processed. '+fmt(r.catalog)+' titles are still missing their messages.'),p(r.warnings?.join(' ')||'Existing chat branches were preserved.'),button('Done',close,'primary'))
 }catch(e){dialog('Import failed',p(e.message),button('Try another file',()=>$('exportFile').click(),'primary'))}
};
async function pythonPanel(){
 const target=desktopTarget(),key=composerKey,access=S.desktop?await post('desktop',target):{mode:'off'};
 if(key!==composerKey)return;
 const direct=access.mode!=='off';
 let code=input('print(sum(range(1, 101)))','Python source',8);code.className='code';code.spellcheck=false;
 const out=el('pre','code','Output appears here.');
 const description=direct?'This script runs on your PC with your files and network available. '+(access.mode==='full'?'Full access runs it immediately.':'You will review the command first.'):'Offline Python has no access to your home folder.';
 const run=button(direct?'Run on this PC':'Run in sandbox',async()=>{
  run.disabled=true;out.textContent='Running…';
  code.readOnly=true;
  try{
   const result=await reviewedAction('python',{...target,execution:access.mode,code:code.value},run);
   out.textContent=result?(result.output||'(No output)'):'Cancelled'
  }catch(e){out.textContent=e.message}finally{run.disabled=false;code.readOnly=false}
 },'primary','code');
 dialog(direct?'Python on this PC':'Python sandbox',p(description),code,run,out)
}
const agentModes=[['auto','Auto agents'],['off','Agents off'],['on','Agents on']];
const agentNote='Agents work one at a time in separate, read-only contexts. Extra passes can take longer and use more tokens.';
function paintAgents(){
 const choice=agentModes.find(([key])=>key===S.preferences?.agents)||agentModes[0];
 $('agentLabel').textContent=choice[1];
 $('agentMode').disabled=!!job||profileLoading;
 $('agentMode').setAttribute('aria-label',choice[1]+' · Change delegation');
 $('agentMode').classList.toggle('enabled',choice[0]==='on')
}
function agentSettings(){
 const modes=select(agentModes,S.preferences.agents||'auto');modes.id='agentSetting';return modes
}
$('agentMode').onclick=()=>{
 const description={auto:'Let the local model decide when extra help is useful.',off:'Use the main assistant alone.',on:'Request extra help on eligible tasks.'};
 const choices=box('stack agent-choices');
 for(const [key,name] of agentModes){
  const selected=key===(S.preferences.agents||'auto');
  const row=button('',async()=>{
   if(selected){close();draft.focus();return}
   for(const option of choices.children)option.disabled=true;
   try{await setPrefs({agents:key});if(choices.isConnected&&modal.open){close();draft.focus()}}
   finally{for(const option of choices.children)option.disabled=false}
  },'row'+(selected?' selected':''));
  row.append(box('',el('strong','',name),small(description[key])));
  row.setAttribute('aria-pressed',String(selected));row.dataset.agents=key;
  if(selected)row.append(icon('check'));
  choices.append(row)
 }
 dialog('Agent delegation',choices,small(agentNote+' Applies across chats.'))
};
function agentReport(team){
 if(!team||team.mode==='off'||team.status==='skipped'&&team.mode!=='on')return null;
 const names={planning:'Planning',working:'Working',synthesizing:'Combining findings',complete:'Complete',skipped:'Not needed for this task',fallback:'Continuing with the main assistant'};
 const agents=Array.isArray(team.agents)?team.agents:[];
 if(!agents.length&&!names[team.status])return null;
 const details=el('details','ref-details agent-report');
 const summary=el('summary','',(agents.length?agents.length+(agents.length===1?' agent':' agents'):'Agents')+' · '+(names[team.status]||'Working'));
 details.append(summary);
 for(const a of agents){
  const labels=[names[a.status]||String(a.status||'')];
  const count=Array.isArray(a.tools)?a.tools.length:a.tools;
  if(Number.isInteger(count)&&count>0)labels.push(count+(count===1?' tool call':' tool calls'));
  if(Number.isInteger(a.usage?.input)&&Number.isInteger(a.usage?.output))labels.push(fmt(a.usage.input)+' in · '+fmt(a.usage.output)+' out');
  details.append(box('agent-entry',el('strong','',String(a.role||'Agent')),small(labels.filter(Boolean).join(' · '))))
 }
 return details
}
function toolPanel(){
 const modes=box('radio-row');
 for(let [k,label] of Object.entries(S.modes))modes.append(button(label,()=>chooseMode(k),mode===k?'selected':''));
 let enabled=input();enabled.type='checkbox';enabled.checked=tools;enabled.onchange=()=>{tools=enabled.checked;updateSend()};
 dialog('Tools and skills',box('stack',...mediaChoices()),modes,box('line',enabled,'Allow local tools in this chat'),small(S.desktop?'Review commands and Full access run code on this PC. Choose Isolated for offline Python. The Python panel follows the same access setting.':'On the phone, Python runs in an offline sandbox. Desktop commands are unavailable.'),box('stack',button('Search local files',()=>library(!!project),'row','files'),button('Research the web',webPanel,'row','globe'),button(S.desktop?'Open Python':'Open Python sandbox',pythonPanel,'row','code'),button('Scheduled workflows',()=>settings('Workflows'),'row','sliders')))
}
$('tools').onclick=toolPanel;
function paintProfile(){
 const toggle=$('profileMode'),unrestricted=engine.profiles?.active==='unrestricted';
 toggle.disabled=!!job||profileLoading||!engine.profiles;
 toggle.setAttribute('aria-checked',String(unrestricted));
 toggle.setAttribute('aria-busy',String(profileLoading));
 $('profileLabel').textContent=profileLoading?'Loading…':unrestricted?'Unrestricted':'Normal';
 toggle.title=profileLoading?'Loading the model…':(unrestricted?'Switch to Normal':'Switch to Unrestricted')+' · Configure models in Settings';
}
function paintModel(){
 const label=autoModel?'Auto':engine.name||engine.selected||'Model';
 $('modelName').textContent=label;
 $('model').classList.toggle('online',!!engine.ready);
 $('model').title=(autoModel?'Automatic selection':'Selected model')+' · '+(engine.name||'Offline')+' · '+$('profileLabel').textContent;
 $('model').setAttribute('aria-label',$('model').title)
}
async function modelPanel(){
 const choose=button('Auto',()=>{autoModel=true;paintModel();close();draft.focus()},'row',autoModel?'check':'agents');
 choose.append(small('Choose for each request'));
 const installed=box('stack model-list');
 const profile=button($('profileLabel').textContent+' mode',()=>$('profileMode').click(),'row','sliders');
 profile.disabled=$('profileMode').disabled;
 profile.append(small('Switch mode'));
 const settingsButton=button('Model settings',()=>settings('Model'),'row','settings');
 popover($('model'),'Choose model',choose,installed,profile,settingsButton);
 try{
  const models=await post('models');
  if(!installed.isConnected||!modal.open)return;
  for(const m of models){
   const selected=m.id===engine.selected;
   const option=button(m.name,async()=>{
    if(selected&&engine.ready){autoModel=false;paintModel();close();draft.focus();return}
    await setProfile({id:m.id})
   },'row',selected&&!autoModel?'check':'bars');
   option.disabled=!!job||profileLoading;installed.append(option)
  }
  modal.style.top=Math.max(8,$('model').getBoundingClientRect().top-modal.offsetHeight-12)+'px'
 }catch{installed.append(small('Model list unavailable.'))}
}

async function setProfile(options){
 if(job||profileLoading)return;
 profileLoading=true;refreshSequence++;updateSend();
 $('modelName').textContent='Loading model…';
 $('progress').hidden=false;
 $('progressText').textContent='Loading the selected model. Your draft is saved.';
 try{
  engine=await post('profiles',options);
  if(options.id||options.normal||options.unrestricted)autoModel=false;
  if(modal.open)close();
  notify((engine.profiles.active==='normal'?'Normal':'Unrestricted')+' · '+engine.name);
 }catch(e){notify(e.message||'Could not switch model.')}
 finally{profileLoading=false;await refresh();updateSend()}
}
$('profileMode').onclick=()=>setProfile({active:engine.profiles?.active==='unrestricted'?'normal':'unrestricted'});
async function refresh(){
 if(profileLoading)return engine;
 const seq=++refreshSequence;
 let fresh;
 try{fresh=await post('status')}catch{fresh={ready:false,name:'Disconnected'}}
 if(seq!==refreshSequence)return engine;
 engine=fresh;paintProfile();paintRender();
 paintModel();
 $('mic').hidden=false;
 $('mic').title=engine.voice?'Dictate (Ctrl+Shift+D)':'Dictation settings';
 $('mic').setAttribute('aria-label',$('mic').title);
 $('progress').hidden=!!engine.ready||mediaReady();
 $('progressText').textContent=engine.running?'Loading the model…':engine.name==='Disconnected'?'Connection interrupted. Press Ctrl+R to reconnect.':'The model is stopped. Start it in Settings.';
 return engine
}
async function setPrefs(obj){S.preferences=await post('preferences',obj);if('mode' in obj)mode=obj.mode;if('tools' in obj)tools=obj.tools;updateSend()}
let settingsVersion=0;
async function settings(tab='Model'){
 let ver=++settingsVersion;
 dialog('Settings and tools',small('Loading…'));
 for(let k of ['Model','Media','Composer','Dictation','Memory','Tools',...(S.desktop?['Desktop','Phone']:[]),'Workflows','Privacy'])$('tabs').append(button(k,()=>settings(k),tab===k?'selected':''));
 $('tabs').querySelector('.selected')?.scrollIntoView({block:'nearest',inline:'nearest'});
 let nodes=[];
 if(tab==='Composer')nodes=DraftControls.options();
 if(tab==='Media')nodes=mediaSettings(await refresh());
 if(tab==='Dictation')nodes=await dictationSettings();
 if(tab==='Model'){
   let [r,models]=await Promise.all([refresh(),post('models')]);
   let theme=select([['dark','Dark'],['light','Light']],S.preferences.theme||'dark');
   theme.onchange=async()=>{await setPrefs({theme:theme.value});setTheme(theme.value)};
   const profiles=r.profiles||{normal:r.selected,unrestricted:r.selected,active:'normal'};
   const choices=models.map(x=>[x.id,x.name]);
   const choose=id=>select(choices,models.some(m=>m.id===id)?id:r.selected);
   let normal=choose(profiles.normal),unrestricted=choose(profiles.unrestricted);
   normal.id='normalModel';unrestricted.id='unrestrictedModel';
   let active=select([['normal','Normal'],['unrestricted','Unrestricted']],profiles.active);
   active.id='activeProfile';
   let apply=button('Apply models',async()=>{
    if(profileLoading||job)return;
    const inputs=[power,normal,unrestricted,active,apply];
    inputs.forEach(n=>n.disabled=true);apply.textContent='Applying…';
    try{await setProfile({active:active.value,normal:normal.value,unrestricted:unrestricted.value})}
    finally{inputs.forEach(n=>n.disabled=false);apply.textContent='Apply models'}
   },'primary');apply.id='applyModels';
   let power=button(r.running?'Unload model':'Start model',async()=>{power.disabled=true;await post('power',{action:r.running?'stop':'start'});await refresh();await settings('Model')});
   nodes=[box('line'+(r.ready?' online':''),el('span','dot'),el('strong','',r.ready?'Ready on this computer':r.running?'Loading local weights':'Offline')),
     field('Active mode',active),field('Normal model',normal),field('Unrestricted model',unrestricted),
     small('Switching changes the chat model on this PC and phone. One model runs at a time.'),
     button('Image, video and sound defaults',()=>settings('Media'),'row','video'),
     box('line',apply,power),box('group',el('h3','',r.name),p(fmt(r.context||0)+' tokens of context · '+(r.vision?'Image input enabled':'Text only')),small('Long chats stay on disk. The model receives recent messages and bounded excerpts.'))];
   nodes.push(field('Appearance',theme));
   if(['qwen4','iq4'].includes(r.selected)){
     let effort=select([['off','Off · quick replies'],['low','Low'],['high','High']],S.preferences.effort||'high');
     effort.onchange=async()=>{await setPrefs({effort:effort.value})};
     nodes.splice(7,0,field('Qwen4 reasoning',effort),small('High is the default and allows more time to reason. Low uses a smaller reasoning budget. Low and High allow up to 8,192 output tokens including reasoning, subject to the remaining context.'));
   }
   if(r.selected==='inkling')nodes.push(small('Medium reasoning. The external model drive needs to stay mounted.'));
   if(r.selected==='iq4')nodes.push(small('The external model drive needs to stay mounted.'));
   if(r.selected==='gemma')nodes.push(small('Gemma 4 uses GPU and system RAM. The app can pause it during a render and load it again afterward.'));
   else if(r.selected==='llama')nodes.push(small('Uses the existing LM Studio files through llama.cpp and the Radeon Vulkan backend.'));
   else nodes.push(small('Strata runs on the Radeon through HIP. Vision is processed locally.'));
 }
 if(tab==='Memory'){
  let notes=input(S.preferences.memory,'Preferences, background, or other details you want Hurghada to remember.',8);notes.maxLength=4000;
  let preview=button('Review archived profile',async()=>{let r=await post('profile');if(!r.text){notify('No saved profile found.');return}if(notes.value&& !confirm('Replace the text in the editor? Your saved notes will stay unchanged until you press Save.'))return;notes.value=r.text});
  nodes=[p('These notes are included in every new local request. Project instructions apply only to chats in that project. You can edit or clear this text at any time.'),field('Saved notes',notes),box('line',button('Save notes',async()=>{await setPrefs({memory:notes.value});close();notify('Saved on this computer.')},'primary'),preview),small('The archived profile is a partial summary. Review it before saving. No notes are collected automatically.')];
 }
 if(tab==='Memory')window.Workspace?.memory(nodes);
 if(tab==='Tools'){
  let kind=select(Object.entries(S.modes),S.preferences.mode),voice=select([['en','English'],['nl','Dutch'],['ar','Arabic'],['de','German'],['fr','French'],['es','Spanish'],['it','Italian'],['pt','Portuguese']],S.preferences.voice);
  let on=input();on.type='checkbox';on.checked=S.preferences.tools;
  const agents=agentSettings();
  nodes=[field('Default skill',kind),field('Agent delegation',agents),small(agentNote),field('Read-aloud language',voice),box('line',on,'Allow local tools by default'),button('Save defaults',async()=>{await setPrefs({mode:kind.value,voice:voice.value,tools:on.checked,agents:agents.value});close();notify('Defaults saved.')},'primary'),box('group',el('h3','','Local capabilities'),p('Documents · '+S.caps.documents.join(', ').toUpperCase()),p('Python packages · '+S.caps.analysis_packages.join(', ')),p('OCR · '+S.caps.ocr_languages.join(', ')),p('Voice · eSpeak NG'+(engine.voice?' and Whisper Base':'')),p('Images · '+(engine.picture?engine.pictureModel||'Ready':'Generator not ready')),p('Image editing · '+(engine.editImage?engine.editImageModel||'Ready':'Editor not ready')),button('Image and video models',()=>settings('Media'),'row','video')),button(S.desktop?'Open Python':'Open Python sandbox',pythonPanel,'click','code')];
 }
 if(tab==='Tools'&&S.desktop&&window.LocalExtensions)nodes.push(button('Local connectors and browser',()=>LocalExtensions.open(),'row'));
 if(tab==='Workflows'){
  let wf=await post('workflows');nodes=[p('Keep the PC awake and stay signed in. Each enabled schedule creates a local chat. Web search and local tools require separate opt-in. Missed runs are skipped.')];
  if(window.LocalTasks&&S.desktop)nodes.push(box('line',button('New schedule',()=>LocalTasks.editor(),'primary'),button('Tasks',LocalTasks.panel,'click')));
  for(let w of wf){
   let details=el('details');details.append(el('summary','','Review prompt'),el('div','plain',w.prompt));
   let run=button('Use as draft',async()=>{close();await fresh();DraftControls.replace(w.prompt);draft.focus()});
   const permissions=[w.tools?'Clock, offline Python and documents':'',w.web?'Public searches send queries online':''].filter(Boolean).join(' · ')||'Local text only';
   let toggle=button(w.active?'Disable schedule':'Enable schedule',async()=>{
    if(!w.active&&!confirm('Enable this recurring local task? It will load the model at the scheduled time. '+permissions+'.'))return;
    await post('schedule',{id:w.id,digest:w.digest,enabled:!w.active});await settings('Workflows')
   },'click');toggle.disabled=!w.supported&&!w.active;
   const actions=box('line',run);
   if(S.desktop)actions.append(toggle);
   if(window.LocalTasks&&S.desktop&&w.editable&&!w.active)actions.append(button('Edit schedule',()=>LocalTasks.editor(w),'click'));
   nodes.push(box('group',el('strong','',w.title),p((w.active?'Enabled':'Disabled')+' · '+w.schedule),small(permissions),details,actions))
  }
 }
 if(tab==='Desktop'&&S.desktop){
  const id=chat?.id,key=composerKey,target=desktopTarget();
  let access;
  try{access=await post('desktop',target)}
  catch(e){
   if(!target.desktopDraft||!e.message.includes('has expired'))throw e;
   dialog('Desktop access',p(e.message),button('Choose access again',()=>{
    pendingAccess.delete(key);desktopStatus();settings('Desktop')
   },'primary'));return
  }
  if(key!==composerKey||ver!==settingsVersion)return;
  const scope=select([['chat','This chat'],['default','Desktop default']],'chat');
  scope.id='desktopScope';
  const note=small(''),levels=el('fieldset','access-options');
  levels.append(el('legend','','Access level'));
  for(const [key,description] of [
   ['off','Run code in the offline Python sandbox. Desktop commands and system readings are unavailable.'],
   ['ask','Review each shell command or Python script before it runs on this PC.'],
   ['full','Run commands and Python as your Linux user without further app approval. Commands can change or delete files, use credentials and access the network.']
  ]){
   const radio=input();radio.type='radio';radio.name='desktopMode';radio.value=key;
   const option=el('label','access-option');
   option.append(radio,box('',el('strong','',accessLabels[key]),small(description)));levels.append(option)
  }
  const apply=button('Apply to this chat',()=>save(levels.querySelector('input:checked').value),'primary');
  const reset=button('Use desktop default',()=>save('default'),'click');
  apply.id='desktopApply';reset.id='desktopReset';
  function showScope(){
   const global=scope.value==='default';
   for(const option of levels.querySelectorAll('input'))option.checked=option.value===(global?access.defaultMode:access.mode);
   note.textContent=global?'Applies to new and existing chats without their own setting.'+(access.override?' This chat keeps its own setting.':''):
    (id?(access.override?'This chat has its own setting.':'This chat follows the desktop default.'):'Your choice stays with this draft and saves when you send the first message.')+' Desktop default · '+accessLabels[access.defaultMode];
   apply.textContent=global?'Save desktop default':'Apply to this chat';
   reset.hidden=global||!access.override
  }
  async function save(value){
   if(key!==composerKey){await settings('Desktop');return}
   const global=scope.value==='default';
   scope.disabled=levels.disabled=apply.disabled=reset.disabled=true;
   try{
    const response=await reviewedAction('desktop',{...target,...(global?{defaultMode:value}:{mode:value})},apply);
    if(!response){showScope();return}
    if(!id){
     if(response.desktopDraft)pendingAccess.set(key,response.desktopDraft);
     else pendingAccess.delete(key)
    }
    await desktopStatus();
    if(ver===settingsVersion&&apply.isConnected&&modal.open){
     close();draft.focus();notify(global?'Desktop default saved.':value==='default'?'This chat now follows the desktop default.':id?'Chat access saved.':'Access set for this draft.')
    }
   }finally{scope.disabled=levels.disabled=apply.disabled=reset.disabled=false}
  }
  scope.onchange=showScope;showScope();
  nodes=[field('Apply access to',scope),note,levels,box('line access-actions',apply,reset)];
  if(!tools)nodes.push(el('p','warning','Tools are off in this chat. Turn them on in Tools to use this access.'));
  nodes.push(small('Access stays in effect until changed. Both direct modes can read system specs automatically. Linux permissions still apply, and sudo may ask you to authenticate. Screen sharing uses the system picker. Web research runs separately.'))
 }
 if(tab==='Phone'&&S.desktop){
  const phone=await post('phone');
  let exportKey=el('a','chip','Save private pairing file');exportKey.href='/pairing.json';
  let rotate=button(phone.paired?'Replace pairing key':'Create pairing key',async()=>{
   if(phone.paired&&!confirm('Invalidate all existing phone sessions and replace the pairing file?'))return;
   await post('rotate-phone');await settings('Phone')
  });
  let revoke=button('Turn off phone access',async()=>{if(confirm('Disconnect paired devices and disable the phone gateway?')){await post('revoke-phone');await settings('Phone')}});
  let connect=button('Connect Tailscale',async()=>{await post('activate-tailnet');close()},'primary');
  let power=button(phone.guard?'Review guarded shutdown':'Set up guarded shutdown',async()=>{await post('activate-tailnet',{headless:true});close()});
  nodes=[el('h3','','Android companion'),p(phone.disabled?'Phone access is disabled. Create a fresh pairing key to enable it.':phone.message),box('line',...(!phone.ready?[connect]:[]),...(phone.paired&&!phone.disabled?[exportKey,power]:[])),p('Copy the pairing file privately to your Android device, import it in the companion and remove the transfer copy. Anyone with this file and access to your tailnet can open your chats.'),p('Wake on your home Wi-Fi uses the PC’s network card. Away from home, configure an always-on relay on the same LAN. Automatic power-off requires verified wake evidence, no local user session, and 20 minutes without activity.'),small(phone.guard?'Guard files installed. Verified phone wakes can arm the timer on subsequent boots.':'Guarded shutdown is off. Setup requires local administrator authentication.'),box('line',rotate,...(phone.paired&&!phone.disabled?[revoke]:[])),small('Paired devices have access to chat history, memory and files. No public internet listener is created.')];
 }
 if(tab==='Privacy'){
  nodes=[el('h3','','What stays on this computer'),p('Conversations, saved notes, generated files and uploads are stored in the private data folder of your Hurghada installation. File permissions restrict access to your account. The application does not encrypt these files.'),p(S.desktop?'Review commands and Full access can run shell commands and Python on this PC. Full access skips app reviews. Host commands can use your files, credentials and network. Isolated mode runs Python offline.':'Phone sessions cannot issue desktop commands. Python runs in an offline sandbox with selected inputs.'),el('h3','','When data leaves this computer'),p(webInfo),p('Manual search sends the text you enter. Providers and visited sites see your internet address. Saved search details are visible in chat. Opening an external link asks for confirmation.'),p('The chat service and model listen on this computer only. The model stays available after you close the window. Choose Unload model to release its memory.'),button('Inspect chat history',()=>historyPanel(),'click','archive')]
  if(S.desktop&&window.LocalUpdates)nodes.push(LocalUpdates.panel());
 }
 if(ver===settingsVersion&&modal.open)content.replaceChildren(...nodes)
}
$('settings').onclick=$('details').onclick=()=>settings();
$('model').onclick=modelPanel;
function wav(samples,rate){
 const n=Math.floor(samples.length*16000/rate),out=new ArrayBuffer(44+n*2),v=new DataView(out);
 const label=(i,t)=>[...t].forEach((s,j)=>v.setUint8(i+j,s.charCodeAt(0)));
 label(0,'RIFF');v.setUint32(4,36+n*2,true);label(8,'WAVEfmt ');v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,16000,true);v.setUint32(28,32000,true);v.setUint16(32,2,true);v.setUint16(34,16,true);label(36,'data');v.setUint32(40,n*2,true);
 for(let i=0;i<n;i++){let start=Math.floor(i*rate/16000),end=Math.floor((i+1)*rate/16000),value=0;for(let j=start;j<end;j++)value+=samples[j];v.setInt16(44+i*2,Math.max(-1,Math.min(1,value/Math.max(1,end-start)))*32767,true)}
 return out
}
// Desktop capture uses a pinned native input. Android records on the phone.
let cancelInputTest=null;
function stopInputTest(){if(cancelInputTest)cancelInputTest()}
modal.addEventListener('close',stopInputTest);
function voiceRequest(action,options={}){return post('dictation',{action,...options})}
function voiceTime(seconds){
 const t=Math.max(0,Math.floor(seconds));
 return Math.floor(t/60)+':'+String(t%60).padStart(2,'0')
}
function voiceLevel(value){return Math.max(0,Math.min(1,Number(value)||0))}
async function dictationSettings(){
 const data=await voiceRequest('get'),cfg=data.settings,nodes=[];
 const language=select(Object.entries(data.languages).sort(([a,x],[b,y])=>a==='auto'?-1:b==='auto'?1:x.localeCompare(y)),cfg.language);
 language.id='dictationLanguage';
 const duration=select(data.limits.map(n=>[String(n),n<60?n+' seconds':n===60?'1 minute':n===90?'90 seconds':n/60+' minutes']),String(cfg.duration));
 duration.id='dictationDuration';
 let inputs=null;
 if(S.desktop){
  const deviceArea=box('group mic-setup'),info=small(''),testInfo=small('Speak during the test to check the input level.');
  inputs=select([],cfg.input);inputs.id='dictationInput';
  const meter=el('div','voice-meter'),fill=el('div','voice-fill');
  meter.id='inputMeter';meter.setAttribute('role','meter');meter.setAttribute('aria-label','Microphone level');
  meter.setAttribute('aria-valuemin','0');meter.setAttribute('aria-valuemax','100');meter.append(fill);
  function paint(value){const n=Math.round(voiceLevel(value)*100);fill.style.width=n+'%';meter.setAttribute('aria-valuenow',String(n))}
  const test=button('Test microphone',toggleTest,'','mic'),rescan=button('Refresh inputs',async()=>{
   rescan.disabled=true;
   try{populate(await voiceRequest('get'),inputs.value)}finally{rescan.disabled=false}
  },'click');
  test.id='micTest';rescan.id='micRefresh';
  let inventory=data;
  function showDevice(){
   const item=inventory.inputs.find(v=>v.id===(inputs.value||inventory.default));
   const hint=inventory.error||(!item?'Input unavailable. Reconnect it or select another microphone.':
    item.muted?'Muted in system sound settings. Unmute this input and refresh.':
    item.volume===0?'Input volume is zero. Raise it in system sound settings and refresh.':
    'System input volume · '+item.volume+'%');
   info.textContent=hint;info.className='device-note'+(!item||item.muted||!item.volume?' warning':'');
   test.disabled=!item||item.muted||item.volume===0||!!recorder||voicePending;
   paint(0);testInfo.textContent='Speak during the test to check the input level.'
  }
  function populate(snapshot,selected){
   inventory=snapshot;
   const current=inventory.inputs.find(v=>v.id===inventory.default);
   const names=[['','System default'+(current?' · '+current.label:'')],...inventory.inputs.map(v=>[v.id,v.label+(v.muted?' · Muted':'')])];
   if(selected&&!inventory.inputs.some(v=>v.id===selected))names.push([selected,'Selected input disconnected']);
   inputs.replaceChildren(...names.map(([id,label])=>{const option=el('option','',label);option.value=id;return option}));
   inputs.value=selected;showDevice()
  }
  inputs.onchange=showDevice;populate(data,cfg.input);
  async function toggleTest(){
   if(cancelInputTest){stopInputTest();return}
   let done=false,token='',timer,peak=0;
   inputs.disabled=rescan.disabled=true;test.replaceChildren(icon('stop'),'Stop test');
   testInfo.textContent='Opening microphone…';paint(0);
   const finish=(message='')=>{
    if(done)return;
    done=true;clearTimeout(timer);cancelInputTest=null;
    const shutdown=token?voiceRequest('cancel',{token}).catch(()=>{}):Promise.resolve();
    test.disabled=true;
    shutdown.finally(()=>{
     inputs.disabled=rescan.disabled=false;test.replaceChildren(icon('mic'),'Test microphone');
     showDevice();testInfo.textContent=message||(peak>.025?'Input detected. No audio was saved.':'No clear signal. Check the selected input and its mute switch.')
    })
   };
   cancelInputTest=()=>finish();
   try{
    const r=await voiceRequest('test',{input:inputs.value});token=r.token;
    if(done){await voiceRequest('cancel',{token}).catch(()=>{});return}
    const tick=async()=>{
     try{
      const info=await voiceRequest('level',{token});
      if(done)return;
      const level=voiceLevel(info.level);peak=Math.max(peak,level);paint(level);
      testInfo.textContent=(peak>.025?'Input detected':'Listening…')+' · '+Math.max(0,Math.ceil(r.duration-info.seconds))+' s left';
      if(info.ended||info.seconds>=r.duration){finish();return}
      timer=setTimeout(tick,90)
     }catch(e){if(!done)finish(e.message)}
    };
    tick()
   }catch(e){finish(e.message)}
  }
  deviceArea.append(field('Microphone',inputs),info,meter,box('line mic-actions',test,rescan),testInfo);nodes.push(deviceArea)
 }else nodes.push(small('Dictation uses your phone’s microphone. Speech is transcribed on your paired PC.'));
 nodes.push(field('Spoken language',language),field('Recording limit',duration));
 const save=button('Save dictation settings',async()=>{
  save.disabled=true;stopInputTest();
  try{
   await voiceRequest('save',{input:inputs?.value||'',language:language.value,duration:Number(duration.value)});
   if(save.isConnected&&modal.open){close();voiceMessage();notify('Dictation settings saved.')}
  }finally{save.disabled=false}
 },'primary');
 save.id='saveDictation';
 nodes.push(box('line',save),small(data.ready?'Whisper Base · Local transcription. Review the text in your draft before sending.':'The Whisper model is missing. Install the voice component to enable dictation.'));
 if(S.desktop)nodes.push(small('Ctrl+Shift+D starts or finishes dictation. Esc discards it. A disconnected microphone will not be replaced automatically.'));
 return nodes
}
function voiceMessage(text=''){
 $('voiceProblem').hidden=!text;$('voiceError').textContent=text
}
function drawVoice(value){
 const row=$('voiceWave');
 const bar=row.firstElementChild||el('span');
 bar.style.height=(3+Math.round(voiceLevel(value)*24))+'px';row.append(bar)
}
async function startDictation(){
 if(recorder){await recorder();return}
 if(manualReview||voicePending||modal.open||job||isMissing)return;
 if(!engine.voice){await settings('Dictation');return}
 stopInputTest();voiceMessage();
 const version=composerVersion;
 let token='',stream,ctx,source,writer,limit,timer,closed=false,stopping=false,level=0,buf=[],count=0;
 let rate=0,phase='opening',startTime=performance.now();
 function reset(){
  if(closed)return;
  closed=true;clearTimeout(limit);clearTimeout(timer);
  if(recorder===finish){
   recorder=null;voicePending=false;
   $('composer').classList.remove('dictating');$('recordingBar').hidden=true;
   $('recordingBar').removeAttribute('data-phase');fit()
  }
 }
 function closeTracks(){
  if(writer){writer.onaudioprocess=null;writer.disconnect();writer=null}
  if(source){source.disconnect();source=null}
  if(stream){for(const track of stream.getTracks())track.stop();stream=null}
  if(ctx){ctx.close().catch(()=>{});ctx=null}
 }
 function fail(error){
  if(closed)return;
  if(token)voiceRequest('cancel',{token}).catch(()=>{});
  closeTracks();reset();window.VoiceSession?.stop();
  if(version===composerVersion)voiceMessage(error?.message||'Microphone unavailable. Check Dictation settings.')
 }
 function stage(name,label){
  phase=name;$('recordingBar').dataset.phase=name;$('voiceStatus').textContent=label;
  $('finishDictation').disabled=name!=='recording'
 }
 function update(seconds,amount){
  window.VoiceSession?.meter(seconds,amount,token);
  $('voiceClock').textContent=voiceTime(seconds)+' / '+voiceTime(recordLimit);drawVoice(amount)
 }
 async function finish(discard=false){
  if(closed||(!discard&&phase!=='recording'))return;
  clearTimeout(timer);clearTimeout(limit);
  closeTracks();
  if(discard||version!==composerVersion){
   if(token)voiceRequest('cancel',{token}).catch(()=>{});
   reset();window.VoiceSession?.stop();return
  }
  if(stopping)return;
  stopping=true;stage('transcribing',S.desktop?'Transcribing on this PC…':'Transcribing on your paired PC…');voicePending=true;updateSend();
  try{
   let result;
   await window.VoiceSession?.finalizing();
   if(closed)return;
   if(S.desktop)result=await voiceRequest('stop',{token});
   else{
    if(!count)throw Error('No recorded audio. Check your phone’s microphone permission.');
    const data=new Float32Array(count);let i=0;for(const part of buf){data.set(part,i);i+=part.length}
    buf=[];result=await post('dictate',wav(data,rate))
   }
   if(closed||version!==composerVersion)return;
   const text=result.text?.trim();
   if(!text)throw Error('No speech detected. Check your microphone and try again.');
   const prior=draft.value;
   DraftControls.replace(prior+(prior&&!/\s$/.test(prior)?' ':'')+text);
   draft.focus();draft.setSelectionRange(draft.value.length,draft.value.length);
   reset();draft.scrollTop=draft.scrollHeight;window.VoiceSession?.submit()
  }catch(e){fail(e)}
 }
 let recordLimit=120;
 voicePending=true;recorder=finish;updateSend();
 $('composer').classList.add('dictating');$('recordingBar').hidden=false;
 $('voiceWave').replaceChildren(...Array.from({length:62},()=>el('span')));
 $('voiceClock').textContent='0:00';stage('opening','Opening microphone…');
 try{
  if(S.desktop){
   const r=await voiceRequest('start');token=r.token;
   if(closed){await voiceRequest('cancel',{token}).catch(()=>{});return}
   recordLimit=r.duration;stage('recording','Recording · '+r.label);
   const tick=async()=>{
    try{
     const info=await voiceRequest('level',{token});
     if(closed||stopping)return;
     update(info.seconds,info.level);
     if(info.ended||info.seconds>=recordLimit){await finish();return}
     timer=setTimeout(tick,85)
    }catch(e){if(!closed&&!stopping)fail(e)}
   };
   tick()
  }else{
   if(!navigator.mediaDevices?.getUserMedia)throw Error('Microphone access is unavailable in this Android WebView.');
   ctx=new AudioContext();rate=ctx.sampleRate;
   const cfg=await voiceRequest('get');if(closed)return;
   recordLimit=cfg.settings.duration;
   stream=await navigator.mediaDevices.getUserMedia({audio:true,video:false});
   if(closed){closeTracks();return}
   source=ctx.createMediaStreamSource(stream);writer=ctx.createScriptProcessor(4096,1,1);
   writer.onaudioprocess=e=>{
    const part=e.inputBuffer.getChannelData(0).slice(0,Math.max(0,recordLimit*rate-count));
    if(!part.length)return;count+=part.length;buf.push(part);
    let sum=0;for(const sample of part)sum+=sample*sample;
    level=Math.min(1,Math.sqrt(sum/part.length)*7)
   };
   source.connect(writer);writer.connect(ctx.destination);await ctx.resume();
   if(closed){closeTracks();return}
   stage('recording','Recording · Phone microphone');
   startTime=performance.now();
   const tick=()=>{if(!closed&&!stopping){update((performance.now()-startTime)/1000,level);timer=setTimeout(tick,85)}};tick()
  }
  voicePending=false;updateSend();
  limit=setTimeout(()=>finish(),recordLimit*1000)
 }catch(e){
  if(e?.name==='NotAllowedError')fail(Error('Microphone permission was denied. Allow microphone access in Android settings.'));
  else fail(e)
 }
}
$('mic').onclick=()=>engine.voice?startDictation():settings('Dictation');
$('finishDictation').onclick=()=>recorder?.();
$('cancelDictation').onclick=()=>recorder?.(true);
$('micSettings').onclick=$('voiceConfigure').onclick=()=>settings('Dictation');
$('clearVoiceError').onclick=()=>voiceMessage();
window.addEventListener('pagehide',()=>{manualReview?.finish?.(null);stopInputTest();if(recorder)recorder(true)});
document.addEventListener('keydown',e=>{
 if(modal.open||e.defaultPrevented||e.isComposing||e.keyCode===229)return;
 DraftControls.shortcut(e);if(e.defaultPrevented)return;
 if(e.key==='Escape'){
  if(permissionReview?.node.isConnected&&!permissionReview.accepted&&!e.repeat){
   e.preventDefault();permissionReview.node.querySelector('.permission-actions button').click();return
  }
  if(manualReview?.finish){e.preventDefault();manualReview.finish(false);return}
  if(chatMenuAnchor){e.preventDefault();closeChatMenu(true);return}
  if(!$('chatInfo').hidden&&!document.fullscreenElement){e.preventDefault();closeInfo();return}
  if(recorder)recorder(true);
  else if((job||mediaReview||permissionReview)&&!e.repeat&&!document.fullscreenElement&&!document.body.classList.contains('open')&&(e.target===draft||e.target===$('send')||mediaReview?.node.contains(e.target)||permissionReview?.node.contains(e.target)))stopJob();
  hideNav()
 }
});
async function loadDesktopFonts(){
 if(!S.desktop||!window.FontFace||!document.fonts)return;
 async function load(name,weight,italic=false){
  try{
   const face=new FontFace('OpenAI Sans','url("/fonts/OpenAISans-'+name+(italic?'Italic':'')+'.woff2") format("woff2")',{weight:String(weight),style:italic?'italic':'normal'});
   document.fonts.add(await face.load());return true
  }catch{return false}
 }
 if(!await load('Regular',400))return;
 const pending=[load('Regular',400,true)];
 for(const [name,weight] of [['Light',300],['Medium',500],['Semibold',600],['Bold',700]])pending.push(load(name,weight),load(name,weight,true));
 await Promise.all(pending)
}
async function boot(){
 let proof=location.hash.slice(1);history.replaceState(null,'','/');
 if(proof)await post('login',{proof});
 await state();await window.Workspace?.restore();window.ChatStats?.install(post,()=>chat);const fonts=loadDesktopFonts();await fresh(false);await sidebar();await refresh();await fonts;fit();
 document.body.dataset.ready='true';
 window.LocalUpdates?.boot();
 if(S.active&&!job){let j=await post('job',{id:S.active});job=j.id;await openChat(j.chat,j.user);mediaJob=jobType(j)||jobType(chat?.messages.find(m=>m.id===j.user)?.trace);follow(j.id)}
 setInterval(refresh,8000);setInterval(desktopStatus,60000);
 setInterval(syncSidebar,3500);if(window.LocalTasks)syncSidebar();
 window.addEventListener('focus',syncSidebar);document.addEventListener('visibilitychange',syncSidebar);
 window.addEventListener('resize',()=>{
  closeChatMenu();scheduleRead();fit();
  if(modal.open&&modal.classList.contains('popover'))close()
 });
 modal.addEventListener('close',scheduleRead)
}
boot().catch(e=>{document.body.dataset.ready='failed';$('modelName').textContent='Offline';$('progress').hidden=false;$('progressText').textContent=e.message;notify('Reopen Hurghada from the application menu or press Ctrl+R.')});
