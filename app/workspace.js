'use strict';
window.Workspace=(()=>{
 const request=(action,data={})=>post('workspace',{action,...data});
 let timer,pending,last='',ready=false,tail=Promise.resolve(),plan;
 function flush(){
  clearTimeout(timer);
  if(!pending)return;
  const data=pending;pending=null;
  tail=tail.then(()=>request('save',data)).catch(()=>{last='';notify('Could not save your draft. Keep this window open and try again.')})
 }
 function save(key,value,now=false){
  if(!ready||!key)return;
  const data={key,value:value?{...value,files:value.files.map(({id,kind})=>({id,kind})),editSelection:null,renderDraft:null}:null};
  const json=JSON.stringify(data);
  if(pending&&pending.key!==key)flush();
  if(json!==last){last=json;pending=data;clearTimeout(timer);timer=setTimeout(flush,250)}
  if(now)flush()
 }
 function changed(){if(ready&&composerKey)save(composerKey,draftSnapshot())}
 async function restore(){
  try{
   for(const [key,value] of Object.entries(await request('restore')))drafts.set(key,value);
   ready=true;
   draft.addEventListener('input',changed);
   addEventListener('pagehide',()=>{changed();flush()});
   document.addEventListener('visibilitychange',()=>{if(document.hidden)flush()})
  }catch{notify('Draft storage unavailable. Your saved drafts were left alone.')}
 }
 const projectId=()=>chat?chat.project_id||null:project||null;
 async function source(pid,id){
  const r=await request('read',{project:pid,id});
  dialog('Saved source',el('div','plain source-text',r.content),button('Back',()=>library(pid)))
 }
 function library(pid=projectId()){
  const projectName=S.projects.find(x=>x.id===pid)?.name;
  const list=box('stack'),search=input('','Search saved text and paths'),status=small('');
  let version=0;
  async function load(){
   const token=++version,rows=await request('list',{project:pid,q:search.value});
   if(token!==version)return;
   list.replaceChildren();
   if(!rows.length)list.append(small('No matching sources.'));
   for(const r of rows){
    const remove=button('Forget',async()=>{
     if(!confirm('Remove this source from memory? Messages and original files will remain.'))return;
     await request('forget',{id:r.id,project:pid});await load()
    },'click');
    const actions=box('line',button('View',()=>source(pid,r.id),'click'),remove);
    if(r.chat)actions.append(button('Open chat',()=>{close();openChat(r.chat,r.message,false,r.message)},'click'));
    list.append(box('group',el('strong','',r.name),small(r.preview),actions))
   }
  }
  function note(){
   const title=input('','Title'),text=input('','Decision or preference',5);text.maxLength=12000;
   dialog('New memory',title,text,button('Save',async()=>{
    await request('note',{project:pid,name:title.value,text:text.value});library(pid)
   },'primary'));text.focus()
  }
  function choose(folder){
   const picker=input();picker.type='file';picker.multiple=true;
   if(folder)picker.setAttribute('webkitdirectory','');
   picker.onchange=async()=>{
    const chosen=Array.from(picker.files).filter(f=>!f.webkitRelativePath.split('/').some(x=>x.startsWith('.')));
    if(chosen.length>100||chosen.some(x=>x.size>33554432)){notify('Select up to 100 files, each under 32 MiB.');return}
    if(folder&&!confirm('Index '+chosen.length+' files in this project on this PC?'))return;
    const failed=[];let i=0;
    for(const file of chosen){
     if(!modal.open||!list.isConnected)break;
     status.textContent='Reading '+(++i)+' of '+chosen.length;
     try{
      const data=await post('upload',file,file.name);
      await request('index',{project:pid,id:data.id,name:file.webkitRelativePath||file.name})
     }catch{failed.push(file.name)}
    }
    status.textContent='Indexed '+(i-failed.length)+' files.'+(failed.length?' Unreadable files include '+failed.slice(0,3).join(', '):'');
    await load()
   };
   picker.click()
  }
  search.oninput=load;
  const actions=box('line',button('Add note',note,'primary'));
  if(pid)actions.append(button('Add files',()=>choose(false)),button('Add folder',()=>choose(true)));
  dialog(projectName||'Personal memory',small(pid?'Only this project can use these notes and document excerpts. Folder import skips hidden files. Each snapshot keeps up to 200,000 characters per file.':'For chats outside projects. Select a project to index files and folders.'),actions,status,search,list);
  load()
 }
 function memory(nodes){
  const toggle=input();toggle.type='checkbox';toggle.checked=S.preferences.related!==false;
  toggle.onchange=()=>setPrefs({related:toggle.checked});
  nodes.push(box('line',toggle,'Recall relevant user messages from other chats in this project'),button('Manage local sources',()=>library(),'row','files'))
 }
 function actions(root,m){
  if(!m.id||!m.content)return;
  root.append(action('plus','Remember this message',async()=>{
   await request('remember',{project:projectId(),id:m.id});
   notify('Saved in '+(projectId()?'project':'personal')+' memory.')
  }))
 }
 function sources(n,m){
  const outcome=m.trace?.verification;
  if(outcome){
   const report=el('details','ref-details');
   const label=outcome.unsuccessful?outcome.unsuccessful+' unsuccessful actions':outcome.status==='limited'?'Result check incomplete':outcome.status==='revised'?'Response revised after review':'Response reviewed';
   report.append(el('summary','',label),small(outcome.actions+' tool calls · '+outcome.files+' files checked. Review checks the available evidence. It does not rerun commands.'));
   n.append(report)
  }
  if(m.trace?.web?.conflict){
   const evidence=el('details','ref-details');
   evidence.append(el('summary','','Possible source disagreement'));
   for(const r of m.trace.web.conflict)evidence.append(p('['+r.page+'] '+r.text));
   n.append(evidence)
  }
  const refs=m.trace?.localSources;
  if(!refs?.length)return;
  const group=el('details','ref-details');group.append(el('summary','','Local sources · '+refs.length));
  refs.forEach((r,i)=>{
   group.append(button('['+(i+1)+'] '+r.name+' · line '+r.line,()=>r.chat?openChat(r.chat,r.message,false,r.message):source(projectId(),r.source),'row'))
  });n.append(group)
 }
 function options(list){
  list.push(button(projectId()?'Project sources':'Personal memory',()=>library(),'row','files'));
  if(!picture&&!videoShape){
   list.push(button('Deep research',()=>{
    close();
    if(S.preferences.web==='off'){notify('Web is off. Enable web search to review a public research plan.');return}
    mode='research';fit();draft.focus()
   },'row','search'));
   if(S.desktop&&window.VoiceSession)list.push(button('Voice conversation',()=>{close();VoiceSession.start()},'row','mic'))
  }
 }
 function clearPlan(){plan?.node.remove();plan=null}
 function research(id,j){
  const state=j.searchPlan;
  if(!state||chat?.id!==j.chat||chat?.leaf!==j.user||state.closed){clearPlan();return}
  if(plan?.id===id&&plan.version===state.version){
   if(!plan.node.isConnected)$('approvals').append(plan.node);
   return
  }
  const dirty=plan?.id===id&&plan.dirty;
  const old=dirty?plan.text.value:null;
  clearPlan();
  const text=input(old??state.queries.join('\n'),'One public search per line',3);
  const title=state.wait?'Review public searches':'Research pass '+state.round+' · '+(j.web?.pagesRead||0)+' pages read';
  const node=el('details','plan-review');node.open=state.wait||dirty;
  const apply=button(state.wait?'Start research':'Change next searches',async()=>{
   apply.disabled=true;
   try{await post('research_plan',{id,version:state.version,queries:text.value.split('\n')});clearPlan()}
   catch(e){notify(e.message);apply.disabled=false}
  },'primary');
  text.oninput=()=>{plan.dirty=true};
  node.append(el('summary','',title),small('Only enter public information. Up to four searches. Changes apply at the next pass.'),text,box('line',apply,button('Stop',stopJob)));
  plan={id,version:state.version,node,text,dirty};$('approvals').append(node)
 }
 return {restore,save,changed,options,memory,actions,sources,library,research,clearPlan}
})();
