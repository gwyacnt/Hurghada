'use strict';
// The conversation remains usable during a render. Queueing and steering are
// distinct operations. A transient poll failure must never resubmit a request.
window.LocalTasks=(()=>{
 let pending=false,canSteer='',counts={},bar,disconnected=false,observed='';
 const submittedJobs=new Set();
 const labels={paused:'Paused',interrupted:'Interrupted',running:'Running',complete:'Completed',
  cancelled:'Stopped',failed:'Failed',queued:'Queued'};

 function paint(){
  const text=draft.value.trim(),ready=job&&job!=='starting'&&!stoppingJob&&!manualReview&&!uploadsInFlight&&!voicePending;
  const queue=ready&&(text||files.length),steer=text&&ready&&canSteer===job&&liveHere()&&
   !mediaJob&&!files.length&&!sources&&!videoShape&&!picture&&!permissionReview&&!mediaReview;
  if(!bar){
   bar=box('task-bar');bar.setAttribute('role','group');bar.setAttribute('aria-label','Tasks');
   $('composer').before(bar)
  }
  const status=[counts.queued?counts.queued+' queued':'',counts.attention?counts.attention+' to review':''].filter(Boolean).join(' · ');
  const key=JSON.stringify([!!queue,!!steer,status,pending,disconnected]);
  if(bar.dataset.key===key)return;
  bar.dataset.key=key;bar.replaceChildren();
  if(disconnected)bar.append(small('Reconnecting…'));
  if(status||queue)bar.append(button(status||'Tasks',panel,'click','outline'));
  if(steer){
   const b=button('Steer',direct,'click');b.disabled=pending;
   b.title='Adjust the current answer at the next model step. Running commands continue.';bar.append(b)
  }
  if(queue){
   const b=button('Queue ↵',()=>send(),'click');b.disabled=pending;
   b.title='Send after the current task finishes';bar.append(b)
  }
  bar.hidden=!bar.childElementCount
 }

 function busy(value){pending=value;paint()}
 async function direct(){
  if(pending||canSteer!==job||!liveHere())return;
  const submitted=draftSnapshot(),key=composerKey,id=job;
  busy(true);
  try{
   await post('tasks',{action:'steer',id,text:submitted.text});
   acknowledgeDraft(key,submitted);notify('Direction saved for the next answer step.')
  }catch(e){notify(e.message)}finally{busy(false)}
 }

 async function poll(id){
  let delay=500;
  while(job===id){
   try{
    const j=await post('job',{id});
    disconnected=false;canSteer=j.canSteer&&!j.done?id:'';paint();return j
   }catch(e){
    if(e.httpStatus&&e.httpStatus<500||!(e instanceof TypeError||e instanceof SyntaxError||e.httpStatus>=500||e.name==='AbortError')){
     disconnected=false;paint();throw e
    }
    disconnected=true;paint();
    await wait(delay);delay=Math.min(delay*2,8000)
   }
  }
 }

 // Follow work started while the client was asleep, or dispatched directly
 // from the queue. Do not move the user off a manually selected branch.
 async function observe(snapshot,watched){
  counts=snapshot.tasks||{};paint();
  if(job||pending)return;
  const last=counts.last;
  if(last&&watched&&watched===chat?.id&&last.id!==observed&&submittedJobs.has(last.id)){
   submittedJobs.delete(last.id);
   observed=last.id;
   if([last.leaf,last.user].includes(chat.leaf)&&(last.reply||last.user)!==chat.leaf){
    await openChat(watched,last.reply||last.user,true)
   }
  }
  if(snapshot.active&&!job&&!pending)follow(snapshot.active).catch(e=>notify(e.message))
 }
 function queued(resp){
  if(submittedJobs.size>=64)submittedJobs.delete(submittedJobs.values().next().value);
  submittedJobs.add(resp.job);
  counts.queued=(counts.queued||0)+1;paint();
  notify('Queued on this computer.');setTimeout(syncSidebar,200)
 }

 async function panel(){
  const rows=await post('tasks');
  const items=box('stack task-list');
  const links=box('line',button('Refresh',panel,'click'));
  if(S.desktop)links.append(button('Schedules',()=>settings('Workflows'),'click','timer'));
  for(const row of rows){
   const actions=box('line');
   const message=[row.text,...row.directions].filter(Boolean).join('\n\n');
   const details=el('details');
   details.append(el('summary','',message.slice(0,100)+(message.length>100?'…':'')||(row.owner===false?'Private draft':'Attached files')),el('div','plain',message));
   const group=box('group task-item',box('line',el('strong','',labels[row.state]),small([row.origin,date(row.created,true)].filter(Boolean).join(' · '))),details);
   if(row.files)group.append(small(row.files+' attachment'+(row.files>1?'s':'')));
   if(row.error)group.append(p(row.error));
   async function change(action){
    if(action==='resume'&&row.checkpoint&&!confirm('Finish a text answer from saved evidence? No actions, tools or searches will be repeated. Check anything interrupted before you retry it.'))return;
    if(action==='resume'&&!row.checkpoint&&!confirm('Queue this prompt again with its saved options and current local settings? Desktop access: '+row.access+'.'))return;
    if(action==='discard'&&['paused','queued'].includes(row.state)&&!confirm('Discard this waiting request? Later requests that depend on it will pause.'))return;
    await post('tasks',{id:row.id,action});await panel();syncSidebar()
   }
   if(row.chat)actions.append(button('Open chat',async()=>{close();await openChat(row.chat,row.reply||row.user||null)},'click'));
   if(row.state==='running')actions.append(button('Stop',async()=>{await post('stop',{id:row.id});close()},'click'));
   if(row.owner===false){
    if(['interrupted','paused','queued'].includes(row.state))group.append(small('Manage this request on the '+row.origin.toLowerCase()+'.'));
    items.append(group);group.append(actions);continue
   }
   if(row.checkpoint){
    group.append(small(row.checkpoint+' · Resume as a read-only answer without running any actions.'));
    actions.append(button('Finish from saved evidence',()=>change('resume'),'click'))
   }else if(row.state==='paused')actions.append(button('Resume',()=>change('resume'),'click'));
   else if(row.state==='interrupted')group.append(small('Open the saved message to retry manually.'));
   if(message&&['interrupted','paused','failed'].includes(row.state))actions.append(button('Copy text',()=>copyText(message),'click'));
   if(row.state!=='running')actions.append(button(['queued','paused'].includes(row.state)?'Discard':'Dismiss',()=>change('discard'),'click'));
   items.append(group);group.append(actions)
  }
  dialog('Tasks',links,rows.length?items:p('No recent tasks.'))
 }

 function editor(row={}){
  const title=input(row.title||'','Schedule name'),prompt=input(row.prompt||'','What should Hurghada do?',6);
  title.maxLength=120;prompt.maxLength=16000;
  const when=input(row.time||'09:00');when.type='time';when.step=60;
  const zone=input(row.zone||Intl.DateTimeFormat().resolvedOptions().timeZone||'UTC');
  zone.maxLength=80;
  const web=input(),tools=input();web.type=tools.type='checkbox';
  web.checked=!!row.web;tools.checked=!!row.tools;
  const days=box('task-days');
  const checks=['Mon','Tue','Wed','Thu','Fri','Sat','Sun'].map((name,i)=>{
   const label=el('label'),check=input();check.type='checkbox';check.checked=!row.days||row.days.includes(i);
   label.append(check,name);days.append(label);return check
  });
  const error=el('div','warning');error.setAttribute('role','status');
  async function save(remove=false){
   if(remove&&!confirm('Delete this disabled schedule? Existing chats will stay on this computer.'))return;
   saveButton.disabled=true;
   try{
    await post('schedule-edit',{id:row.id,digest:row.digest,delete:remove,title:title.value,prompt:prompt.value,
     time:when.value,zone:zone.value.trim(),web:web.checked,tools:tools.checked,days:checks.flatMap((c,i)=>c.checked?[i]:[])});
    await settings('Workflows')
   }catch(e){error.textContent=e.message;saveButton.disabled=false}
  }
  const saveButton=button('Save schedule',()=>save(),'primary');
  const actions=box('line',saveButton,button('Cancel',()=>settings('Workflows')));
  if(row.id)actions.append(button('Delete',()=>save(true),'click'));
  dialog(row.id?'Edit schedule':'New schedule',field('Name',title),field('Prompt',prompt),
   field('Local time',when),field('Time zone',zone),days,
   box('line',tools,'Allow the clock, offline Python and document creation'),
   box('line',web,'Allow public web searches'),
   small('Keep the PC awake and signed in. Missed times are skipped. Public searches send queries online. Leave both options off for text-only answers. Save, then enable after reviewing.'),error,actions);
  title.focus()
 }
 return {get pending(){return pending},busy,paint,poll,observe,queued,panel,editor}
})();
