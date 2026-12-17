'use strict';
// Half-duplex to avoid transcribing the speaker output. Each turn is bound
// to the user turn it created, never to whichever job happens to finish next.
window.VoiceSession=(()=>{
 let active=null;
 function stop(message=''){
  const s=active;if(!s)return;
  active=null;s.node.remove();s.cancel?.();
  if((s.listening||s.finishing)&&recorder)recorder(true);
  if(message)notify(message)
 }
 function show(s,label,recording=false){
  if(active!==s)return;
  s.node.dataset.recording=String(recording);s.label.textContent=label;
  s.skip.hidden=recording||!s.speaking
 }
 async function listen(s){
  if(s!==active)return;
  if(job||draft.value||files.length||modal.open||document.hidden||recorder||voicePending){
   stop('Voice conversation ended.');return
  }
  Object.assign(s,{listening:true,speaking:false,heard:0,last:0,preview:0,partial:null,user:null});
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
  s.node=box('voice-session',s.label,s.skip,button('End voice',()=>stop(),'click'));
  s.node.setAttribute('role','status');
  $('composer').before(s.node);
  listen(s)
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
  s.finishing=false;show(s,'Working locally…');
  send(null,null,true,null,true).then(()=>{if(active===s&&!s.user&&!s.listening&&!s.speaking)stop()})
   .catch(e=>{if(active===s)stop(e.message)})
 }
 function bind(r){if(active){if(r.queued)stop();else active.user=r.user}}
 async function play(s,blob){
  if(s!==active||!s.speaking)return;
  const url=URL.createObjectURL(blob),audio=new Audio(url);
  try{
   await new Promise((ok,fail)=>{
    s.cancel=ok;audio.onended=ok;audio.onerror=()=>fail(Error('Audio unavailable.'));audio.play().catch(fail)
   })
  }finally{audio.pause();URL.revokeObjectURL(url);s.cancel=null}
 }
 function interrupt(){
  const s=active;if(!s?.speaking)return;
  s.speaking=false;s.cancel?.();listen(s)
 }
 async function complete({detail:j}){
  const s=active;
  if(!s||!s.user||s.user!==j.user)return;
  if(j.error||!j.reply||chat?.id!==j.chat||chat?.leaf!==j.reply){stop();return}
  s.speaking=true;show(s,'Speaking · Microphone off');
  const text=(chat.messages.find(m=>m.id===j.reply)?.content||'').replace(/```[\s\S]*?```/g,' ').replace(/[*#_]/g,'');
  const parts=text.match(/[^.!?。؟\n]{1,400}[.!?。؟]?/gu)||[];
  // Synthesize the next sentence while the previous one plays.
  const synth=part=>post('speech',{text:part}).catch(()=>null);
  let next=parts.length?synth(parts[0]):null;
  try{
   for(let i=0;i<parts.length;i++){
    const audio=await next;if(s!==active||!s.speaking)return;
    if(!audio)throw Error('Read-aloud is unavailable.');
    if(i+1<parts.length)next=synth(parts[i+1]);
    await play(s,audio);
    if(s!==active||!s.speaking)return
   }
   await listen(s)
  }catch(e){if(s===active)stop(e.message)}
 }
 addEventListener('local-task-complete',complete);
 addEventListener('pagehide',()=>stop());
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stop()});
 addEventListener('keydown',e=>{if(e.key==='Escape'&&active){e.preventDefault();e.stopImmediatePropagation();if(active.speaking)interrupt();else stop()}},true);
 return {start,meter,finalizing,submit,bind,stop,interrupt}
})();
