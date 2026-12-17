"""Load every shipped UI module together. Use a fake microphone, jobs and DB."""
import re
import unittest
from unittest.mock import patch
import test_chat_ui as ui


EXERCISE=r"""
async function exercise(){
 const original=post,requests=[],persisted=[],inputs=[];
 let selected=false,played=0,stopped=0,levels=0;
 post=async(k,d={})=>{
  if(k==='workspace'){
   if(d.action==='restore')return {'chat:d:answer':{text:'Restored draft',files:[]}};
   if(d.action==='save')persisted.push(d);
   return []
  }
  if(k==='research_plan'){requests.push(d);return {}}
  if(k==='dictation'){
   if(d.action==='start')return {token:'voice',duration:30,label:'Fixture mic'};
   if(d.action==='level'){
    levels++;return {seconds:levels<5?levels:7,level:levels<5?.45:.001}
   }
   if(d.action==='preview')return {text:'Testing a transcript'};
   if(d.action==='stop'){stopped++;return {text:'Testing a voice turn.'}}
   if(d.action==='cancel')return {}
  }
  if(k==='send'){inputs.push(d);return {job:'test',chat:'d',user:'ask'}}
  if(k==='job')return {id:'test',chat:'d',user:'ask',reply:'answer',done:true};
  if(k==='speech'){played++;return new Blob(['wav'])}
  if(k==='tasks')return [];
  return original(k,d)
 };
 await Workspace.restore();await setupSample();
 check(draft.value==='Restored draft','restored at branch');
 await openChat('d','answer',false,'ask');
 check($('messages').querySelector('.search-hit')?.dataset.id==='ask','exact search hit');
 draft.value='edited draft';draft.dispatchEvent(new Event('input'));
 await wait(340);
 check(persisted.some(v=>v.key==='chat:d:answer'&&v.value.text==='edited draft'),'durable input');
 $('add').click();
 check(content.textContent.includes('Voice conversation')&&content.textContent.includes('Deep research'),'simple plus menu');
 close();await wait(30);
 Workspace.research('test',{chat:'d',user:'answer',searchPlan:{version:2,round:1,queries:['original'],wait:true}});
 const plan=$('approvals').querySelector('.plan-review');
 check(plan&&plan.open,'explicit research plan');
 plan.querySelector('textarea').value='changed search';plan.querySelector('.primary').click();await wait(40);
 check(requests[0].queries[0]==='changed search'&&!plan.isConnected,'edited plan');
 check(document.querySelector('[aria-label="Open in canvas"]'),'canvas hook');
 check(document.querySelector('[aria-label="Remember this message"]'),'memory hook');
 draft.value='';fit();
 window.Audio=class {play(){return Promise.resolve()}pause(){}};
 VoiceSession.start();await wait(100);
 check(document.querySelector('.voice-session')?.dataset.recording==='true','recording visible');
 for(let i=0;i<50&&!played;i++)await wait(50);
 check(inputs.length===1&&inputs[0].voiceTurn&&inputs[0].text==='Testing a voice turn.','voice auto-send');
 check(played>0&&stopped===1,'local speech chunk');
 VoiceSession.interrupt();await wait(55);
 check(!!recorder,'interrupt to listen');
 VoiceSession.stop();await wait(30);
 check(!recorder&&!document.querySelector('.voice-session'),'mic session ended');
 check(document.body.scrollWidth<=innerWidth+1,'no page overflow');
 return 'PASS'
}
exercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""


class Desktop(unittest.TestCase):
    def test_shipped_scripts(self):
        html=(ui.ROOT/'index.html').read_text()
        names=re.findall(r'<script defer src="/([^"]+)"></script>',html)
        styles=re.findall(r'<link rel="stylesheet" href="/([^"]+)">',html)
        extra='\n;\n'.join((ui.ROOT/n).read_text() for n in names
                            if n not in ('ui.js','composer.js','viewer.js','stats.js'))
        css='\n'.join((ui.ROOT/n).read_text() for n in styles if n not in ('ui.css','stats.css'))
        page=ui.page
        def bundled(_):
            return page(EXERCISE).replace('</style>',css+'</style>',1).replace('<script>','<script>'+extra+'\n;\n',1)
        with patch.object(ui,'page',bundled):
            ui.ChatControls.test_sidebar(self)
