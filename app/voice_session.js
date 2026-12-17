'use strict';
// Each capture and playback session belongs to exactly one voice turn. A
// background job finishing or a late speech response must never start the mic.
window.VoiceSession=(()=>{
 let active=null;
 const current=(s,t)=>s===active&&s.turn===t;
 function stop(message=''){
  const s=active;if(!s)return;
  active=null;s.node.remove();
  if(s.turn){s.turn.cancel?.();release(s.turn)}
  if((s.listening||s.finishing)&&recorder)recorder(true);
  if(message)notify(message)
 }
 function show(s,label,recording=false){
  if(active!==s)return;
  s.node.dataset.recording=String(recording);s.label.textContent=label;
  s.skip.hidden=!s.turn||s.turn.interrupted
 }
 async function listen(s){
  if(s!==active)return;
  if(job||draft.value||files.length||modal.open||document.hidden||recorder||voicePending){
   stop('Voice conversation ended.');return
  }
  Object.assign(s,{listening:true,heard:0,last:0,preview:0,partial:null,turn:null});
  show(s,'Opening microphone…');
  await startDictation();
  if(s===active&&!recorder&&s.listening)stop()
 }
 function start(){
  if(!engine.voice){settings('Dictation');return}
  if(job||draft.value||files.length||picture||videoShape||sources||recorder||manualReview){
   notify('Start voice with an empty composer when the current turn finishes.');return
  }
  if(active)return;
  currentAudio?.stop();
  const s=active={label:el('span'),skip:button('Interrupt',()=>interrupt(),'click')};
  s.node=box('voice-session',s.label,s.skip);
  s.node.setAttribute('role','status');
  if(S.desktop){
   const hands=button('Hands-free',()=>{
    s.hands=!s.hands;
    hands.setAttribute('aria-pressed',String(s.hands));
    hands.textContent=s.hands?'Hands-free on':'Hands-free';
    if(s.hands)notify('Use headphones. The microphone stays on while Hurghada answers. Speak to interrupt.');
    if(s.turn&&!s.turn.interrupted){
     if(s.hands)monitor(s,s.turn);
     else{release(s.turn);show(s,'Working locally · Microphone off')}
    }
   },'click');
   hands.title='Use headphones to interrupt by speaking during a reply';
   hands.setAttribute('aria-pressed','false');s.node.append(hands)
  }
  if(S.preferences?.tools!==false){
   const tools=button('Review tools',()=>{
    s.review=!s.review;tools.setAttribute('aria-pressed',String(s.review));
    tools.textContent=s.review?'Review tools on':'Review tools'
   },'click');
   tools.title='Review each transcript before allowing offline Python, documents or clock';
   tools.setAttribute('aria-pressed','false');s.node.append(tools)
  }
  s.node.append(button('End voice',()=>stop(),'click'));
  $('composer').before(s.node);listen(s)
 }
 function meter(seconds,level,token){
  const s=active;if(!s?.listening)return;
  if(level>.06){s.heard++;s.last=seconds}
  if(!s.preview)show(s,'Listening · Local voice chat',true);
  if(s.heard>=3&&seconds-s.last>1.3){recorder?.();return}
  if(seconds>20&&!s.heard){stop('Voice stopped after silence.');return}
  if(token&&s.heard>=3&&seconds-s.preview>2.8&&!s.partial){
   s.preview=seconds;
   s.partial=voiceRequest('preview',{token}).then(r=>{
    if(active===s&&s.listening&&r.text)show(s,r.text,true)
   }).catch(()=>{}).finally(()=>{s.partial=null})
  }
 }
 async function finalizing(){
  const s=active;if(!s)return;
  s.listening=false;s.finishing=true;show(s,'Finishing transcription…');
  await s.partial
 }
 function submit(){
  const s=active;if(!s)return;
  s.finishing=false;
  const text=draft.value;
  let sent=false;
  function answer(allowed){
   if(sent||s!==active)return;
   if(draft.value!==text||job||!text.trim()||files.length||picture||videoShape||sources){
    stop('Your draft changed. Review it before sending.');return
   }
   sent=true;s.choice?.remove();s.choice=null;s.allowed=allowed;
   show(s,'Working locally…');
   send(null,null,true,null,true).then(()=>{if(active===s&&!s.turn&&!s.listening&&!s.finishing&&!s.choice)stop()})
    .catch(e=>{if(active===s)stop(e.message)})
  }
  if(!s.review){answer(false);return}
  show(s,'Allow the clock, offline Python and document creation for this transcript?');
  s.choice=box('line',button('Allow once',()=>answer(true),'primary'),button('Text only',()=>answer(false),'click'));
  s.node.append(s.choice)
 }
 function bind(r){
  const s=active;if(!s)return;
  if(r.queued){stop();return}
  const turn=s.turn={id:r.job,user:r.user,chat:r.chat,queue:[],spoken:'',read:'',tools:s.allowed};
  s.allowed=false;show(s,'Working locally…');
  if(s.hands)monitor(s,turn)
 }
 async function play(s,t,blob){
  if(!current(s,t)||t.interrupted)return;
  const url=URL.createObjectURL(blob),audio=new Audio(url);
  try{
   await new Promise((ok,fail)=>{
    t.cancel=ok;audio.onended=ok;audio.onerror=()=>fail(Error('Audio unavailable.'));audio.play().catch(fail)
   })
  }finally{audio.pause();URL.revokeObjectURL(url);t.cancel=null}
 }
 function release(t){
  const m=t.mic;t.mic=null;
  if(m&&!m.consumed){
   m.consumed=true;
   return m.ready.then(({token})=>voiceRequest('cancel',{token})).catch(()=>{})
  }
  return Promise.resolve()
 }
 async function monitor(s,t){
  if(t.mic||t.interrupted||!current(s,t))return;
  const m=t.mic={ready:voiceRequest('start')};
  const listening=()=>current(s,t)&&t.mic===m;
  show(s,'Working locally · Listening for speech',true);
  try{
   const {token,duration}=await m.ready;
   let heard=0,last=0,start=0;
   while(listening()){
    const {seconds,level,ended}=await voiceRequest('level',{token});
    if(!listening())return;
    if(level>.09){
     if(seconds-last>.45&&!t.interrupted)heard=0;
     if(!heard)start=Math.max(0,seconds-.5);
     heard++;last=seconds
    }
    if(heard>=3&&!t.interrupted){
     t.interrupted=true;t.cancel?.();t.queue=[];
     show(s,'Listening…',true);
     if(job===t.id&&!t.done)stopJob()
    }
    if(ended||seconds>=duration||(t.interrupted&&seconds-last>1.25))break;
    await wait(90)
   }
   if(!listening())return;
   if(!t.interrupted){
    await release(t);
    if(current(s,t)&&s.hands&&!t.closing)monitor(s,t);
    return
   }
   show(s,'Finishing transcription…');
   m.consumed=true;
   const result=await voiceRequest('stop',{token,start});
   if(!listening())return;
   const text=result.text?.trim();
   // Reject obvious speaker echo without resending the assistant's speech.
   const clean=value=>value.toLowerCase().replace(/[^\p{L}\p{N}]+/gu,' ').trim();
   if(text&&clean(text)&&!clean(t.spoken).includes(clean(text)))t.next=text;
   t.captured=true;advance(s,t)
  }catch(e){if(listening())stop(e.message)}
 }
 async function advance(s,t){
  if(!current(s,t)||!t.done||t.closing||t.interrupted&&!t.captured)return;
  t.closing=true;await release(t);
  if(!current(s,t))return;
  s.turn=null;
  if(!t.next){listen(s);return}
  if(job||draft.value||files.length||modal.open||document.hidden||recorder||voicePending||chat?.id!==t.chat){
   stop('Voice stopped after the conversation changed.');return
  }
  DraftControls.replace(t.next);submit()
 }
 function interrupt(){
  const s=active,t=s?.turn;if(!t||t.interrupted)return;
  t.interrupted=true;t.captured=true;t.cancel?.();t.queue=[];
  if(job===t.id&&!t.done)stopJob();
  release(t).then(()=>advance(s,t))
 }
 async function pump(s,t){
  if(t.busy||t.interrupted||!current(s,t))return;
  t.busy=true;
  const synth=part=>post('speech',{text:part}).catch(()=>null);
  try{
   let next;
   while(t.queue.length){
    const part=t.queue.shift();
    const audio=await (next||synth(part));
    if(!current(s,t)||t.interrupted)return;
    if(!audio)throw Error('Read-aloud is unavailable.');
    next=t.queue.length?synth(t.queue[0]):null;
    show(s,t.mic?'Speaking · Listening for speech':'Speaking · Microphone off',!!t.mic);
    t.spoken+=part+' ';await play(s,t,audio);
    if(!current(s,t)||t.interrupted)return
   }
   if(t.done)await advance(s,t)
  }catch(e){if(current(s,t))stop(e.message)}
  finally{t.busy=false}
 }
 function append(s,t,text,final){
  // Speak stable sentences from plain text. Actions, fenced code and model
  // control markers are never streamed into the headset.
  const clean=text.replace(/\x60{3}[\s\S]*?(?:\x60{3}|$)/g,' ').replace(/[*#_]/g,'');
  if(!clean.startsWith(t.read)){
   if(!final)return;
   t.queue=[];
   if(t.spoken)notify('The saved answer was revised. Check the chat for the final wording.');
   else t.read=''
  }
  if(clean.startsWith(t.read)){
   let extra=clean.slice(t.read.length);
   if(!final){
    const end=extra.match(/^([\s\S]*[.!?。؟])(?=\s)/u);
    if(!end||/[<>]/.test(extra))return;
    extra=end[1]
   }
   t.read+=extra;
   t.queue.push(...(extra.match(/[^.!?。؟\n]{1,400}[.!?。؟]?/gu)||[]).map(x=>x.trim()).filter(Boolean))
  }
  pump(s,t)
 }
 function progress(j){
  const s=active,t=s?.turn;
  if(!t||j.id!==t.id||j.user!==t.user||t.interrupted||t.done||t.tools||j.tools?.length||j.web||!j.text)return;
  if(chat?.id===t.chat&&chat?.leaf===t.user)append(s,t,j.text,false)
 }
 function complete({detail:j}){
  const s=active,t=s?.turn;
  if(!t||t.id!==j.id||t.user!==j.user)return;
  if(chat?.id!==j.chat||![j.user,j.reply].includes(chat?.leaf)){stop();return}
  t.done=true;
  if(t.interrupted){advance(s,t);return}
  if(j.error||!j.reply||chat?.leaf!==j.reply){stop();return}
  append(s,t,chat.messages.find(m=>m.id===j.reply)?.content||'',true)
 }
 addEventListener('local-task-complete',complete);
 addEventListener('pagehide',()=>stop());
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
 addEventListener('keydown',e=>{if(e.key==='Escape'&&active){e.preventDefault();e.stopImmediatePropagation();if(active.turn)interrupt();else stop()}},true);
 return {start,meter,finalizing,submit,bind,progress,stop,interrupt,toolsAllowed:()=>!!active?.allowed}
})();
