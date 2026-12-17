"""Simulated recording, streaming, interruption and per-turn tool review in WebKit."""
import unittest
from unittest.mock import patch

import test_chat_ui as ui


SCRIPT = r"""
async function exercise(){
 const original=post,spoken=[],submitted=[];
 let turns=0,stops=0,samples=0,paused=0,release;
 post=async(k,d={})=>{
  if(k==='dictation'){
   if(d.action==='start'){turns++;samples=0;return {token:'mic'+turns,duration:30,label:'Fixture'}}
   if(d.action==='level'){
    samples++;
    return {seconds:samples<4?1+samples/10:4,level:samples<4?.45:.001}
   }
   if(d.action==='stop'){
    if(turns===2)check(d.start>0,'pre-roll missing');
    return {text:turns===1?'First question':'Interrupting response'}
   }
   if(d.action==='cancel'||d.action==='preview')return {}
  }
  if(k==='send'){submitted.push(d);return {job:'job'+submitted.length,chat:'d',user:'ask'}}
  if(k==='job'){
   if(submitted.length===2)return new Promise(ok=>release=ok);
   return stops?{id:'job1',chat:'d',user:'ask',done:true,error:'Stopped'}:
    {id:'job1',chat:'d',user:'ask',text:'First sentence. This is unfinished'}
  }
  if(k==='stop'){stops++;return {}}
  if(k==='speech'){spoken.push(d.text);return new Blob(['wav'])}
  return original(k,d)
 };
 await setupSample();
 window.Audio=class {play(){return Promise.resolve()}pause(){paused++}};
 VoiceSession.start();
 const option=name=>[...document.querySelectorAll('.voice-session button')].find(b=>b.textContent===name);
 option('Hands-free').click();
 for(let i=0;i<50&&!spoken.length;i++)await wait(30);
 check(spoken.join('')==='First sentence.','stream only a finished sentence during generation');
 option('Review tools').click();
 for(let i=0;i<100&&!option('Allow once');i++)await wait(35);
 check(stops===1&&paused===1&&turns===2,'speech stopped the right answer');
 check(submitted.length===1&&!submitted[0].voiceTools&&draft.value==='Interrupting response','hold transcript');
 option('Allow once').click();await wait(100);
 check(submitted.length===2&&submitted[1].voiceTools,'explicit voice review');
 VoiceSession.stop();release?.({id:'job2',chat:'d',user:'ask',done:true,error:'Stopped'});
 return 'PASS'
}
exercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""


class Voice(unittest.TestCase):
    def test_hands_free(self):
        page = ui.page
        script = (ui.ROOT/'voice_session.js').read_text() + '\n' + SCRIPT
        def bundled(_):
            return page(script)
        with patch.object(ui, 'page', bundled):
            ui.ChatControls.test_sidebar(self)
