/* Local canvas. A document belongs to a chat. Git access is never implicit. */
(() => {
 'use strict';
 const formats=[['markdown','Markdown'],['code','Code'],['html','HTML'],['diagram','Flowchart'],['svg','SVG diagram'],['csv','Table (CSV)']];
 const ext={markdown:'.md',code:'.txt',html:'.html',diagram:'.txt',svg:'.svg',csv:'.csv'};
 const line=(...kids)=>box('canvas-line',...kids);
 const guard=fn=>async(...args)=>{try{await fn(...args)}catch(e){notify(e.message)}};
 const btn=(name,fn,cl='')=>button(name,guard(fn),cl);
 const savedDrafts=new Map();
 let active=null;

 function openView(title){
  const cid=chat.id,body=box('canvas-body');
  const back=action('x','Back to files',()=>{active=null;repaintPanel(true)});
  const node=box('local-canvas',box('canvas-heading',el('strong','',title),back),body);
  const view=active={cid,node,body,leaf:chat.leaf};
  openInfo('resources');
  return view
 }
 function resources(root){
  if(!chat?.id){active=null;return}
  if(active?.cid!==chat.id||active?.leaf!==chat.leaf)active=null;
  if(active){root.append(active.node);return}
  const group=box('canvas-launch',panelRow('Canvas','write',()=>library()));
  if(images().length>1)group.append(panelRow('Compare images','image',compare));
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
    const format=({__proto__:null,md:'markdown',markdown:'markdown',html:'html',svg:'svg',csv:'csv',mermaid:'diagram',flowchart:'diagram'})[lang]||'code';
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
  const title=input(record.title,'Title'),format=select(formats,record.format);
  title.maxLength=120;title.setAttribute('aria-label','Title');format.setAttribute('aria-label','Document format');
  const source=input(record.content,'Write here…',15),output=box('canvas-preview'),state=small('');
  source.spellcheck=false;source.className='canvas-source';source.setAttribute('aria-label','Document content');
  state.setAttribute('role','status');
  const versions=select([],''),history=line(versions);
  versions.setAttribute('aria-label','Compare with version');
  let saving=false,show=0;
  const fields=()=>({title:title.value.trim(),format:format.value,content:source.value});
  const api=(action,data={})=>post('canvas',{id:cid,action,...data});
  const edit=()=>{
   ++show;source.hidden=false;output.hidden=true;source.focus()
  };
  const changed=()=>{
   const now=fields(),dirty=!head||Object.keys(now).some(k=>now[k]!==head[k]);
   if(dirty)savedDrafts.set(cid,{head,record:now});else savedDrafts.delete(cid);
   state.textContent=dirty?'Unsaved · save before closing the app':'Saved · v'+head.rev;
   save.disabled=saving||!dirty;
   reviewPatch.hidden=!S.desktop||!/^diff --git |^--- [^\n]+\n\+\+\+ /m.test(source.value);
   download.hidden=dirty;
   source.classList.toggle('code',format.value!=='markdown');
   source.placeholder=format.value==='diagram'?'Start -> Check -> Finish':'Write here…';
   source.dir=format.value==='markdown'?'auto':'ltr'
  };
  const refresh=()=>{
   history.hidden=!head;
   if(head){
    versions.replaceChildren();
    for(let i=head.rev;i>=1;i--)versions.append(new Option('v'+i+(i===head.rev?' (latest)':''),i));
    versions.value=String(Math.max(1,head.rev-1));
    download.href='/file?'+new URLSearchParams({kind:'canvas',id:cid,doc:head.doc,rev:head.rev})
   }
   changed()
  };
  async function persist(copy=false){
   if(saving||active!==view||cid!==chat?.id)return;
   saving=true;save.disabled=true;
   try{
    head=await api('save',{...fields(),...(copy?{}:{doc:head?.doc,rev:head?.rev})});
    if(active===view&&chat?.id===cid)refresh()
   }finally{saving=false;if(active===view&&chat?.id===cid)changed()}
  }
  async function display(diff=false){
   const n=++show,data=fields();
   const result=await api(diff?'diff':'preview',{...data,doc:head?.doc,rev:+versions.value});
   if(n!==show||active!==view)return;
   source.hidden=true;output.hidden=false;
   if(diff)output.replaceChildren(diffView(result.diff));
   else{
    // HTML and markdown are rebuilt from an inert tag allowlist on the local server.
    output.innerHTML=result.html;
    if(['html','svg'].includes(data.format))output.prepend(small('Static preview · scripts, styles and external resources disabled. Export saves the original source.'))
   }
  }
  const reviewPatch=btn('Review as Git patch',()=>workspace(source.value));
  const save=btn('Save version',()=>persist(),'primary');
  const download=el('a','canvas-download','Export');
  const preview=btn('Preview',()=>display()),attach=btn('Attach to chat',async()=>{
   let name=title.value.trim()||'Canvas';
   if(!/\.[\w]{1,12}$/.test(name))name+=ext[format.value];
   await upload([new File([source.value],name.replace(/[\\/]/g,'-'),{type:'text/plain'})]);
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
  source.oninput=title.oninput=()=>{show++;changed()};
  format.onchange=()=>{edit();changed()};
  source.onkeydown=e=>{
   if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){e.preventDefault();if(!save.disabled)save.click()}
  };
  body.append(line(btn('Documents',()=>library()),state),line(title,format),
   line(btn('Edit',edit),preview,btn('Copy',()=>copyText(source.value)),attach),source,output,
   line(save,btn('Save a copy',()=>persist(true)),download),history);
  if(S.desktop)body.append(reviewPatch);
  refresh();edit()
 }
 function images(){
  return (chat?.messages||[]).flatMap(m=>(m.attachments||[]).filter(a=>a.available&&isImage(a))
   .map(a=>({...a,label:(m.role==='assistant'?'Output':'Input')+' · '+a.name})))
 }
 function compare(){
  const files=images();if(files.length<2)return;
  const {body}=openView('Compare images');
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
  path.oninput=()=>{changes.replaceChildren();report('');status.textContent=''};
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
    else{
     changes.replaceChildren();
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
  body.append(field('Local Git repository',path),line(btn('Refresh changes',()=>run('changes'),'primary'),status),
    field('Run in this repository',script),line(btn('Run command',()=>run('run',{command:script.value}))),
    output,tree,apply,changes);
  path.focus()
 }
 function forget(id){
  savedDrafts.delete(id);roots.delete(id);if(active?.cid===id)active=null
 }
 window.LocalCanvas={actions,resources,forget}
})();
