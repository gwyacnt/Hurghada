"""Offline DOM-to-send coverage for a research retry on an earlier turn."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_chat_ui as ui


SCENARIO = r"""
(async()=>{
 const fixture=post, requests=[];
 const source={kind:'page',title:'Archived sample',url:'https://example.org/archive',text:'Excerpt from a previous search.'};
 const question='Your data is old. Find research written in the past two months.';
 const history=[
  {id:'topic',role:'user',parent_id:null,content:'Review research on ocean currents.'},
  {id:'seed',role:'assistant',parent_id:'topic',content:'Here is a first review.',
   trace:{web:{query:'ocean currents',status:'reviewed'},sources:[source]}},
  {id:'refinement',role:'user',parent_id:'seed',content:question},
  {id:'earlier-reply',role:'assistant',parent_id:'refinement',content:'Here is the revised review.',
   trace:{...demoTrace,web:{query:'ocean currents recent papers',rounds:2,status:'reviewed'},sources:[source]}},
  {id:'later',role:'user',parent_id:'earlier-reply',content:'Check my local folder for notes.'},
  {id:'answer',role:'assistant',parent_id:'later',content:'This answer belongs to the newest turn.'}
 ].map((m,i)=>({source:'local',created:1640995200+i,...m}));
 demoTurns.splice(0,demoTurns.length,...history);
 post=async(key,d={})=>{
  if(key==='send'){
   requests.push(clone(d));
   return {chat:'d',user:'refinement',job:'synthetic-run'}
  }
  if(key==='job')return {chat:'d',user:'refinement',done:true,reply:'synthetic-reply'};
  const data=await fixture(key,d);
  if(key==='detail'&&['refinement','synthetic-reply'].includes(d.leaf)){
   data.messages=data.messages.slice(0,3);
   if(d.leaf==='synthetic-reply')data.messages.push({id:d.leaf,parent_id:'refinement',role:'assistant',
      source:'local',content:'Synthetic reply.',created:1640995400})
  }
  return data
 };
 await setupSample();
 draft.value='Do not submit my unrelated draft.';
 files=[{kind:'upload',id:'unrelated-upload',name:'other.txt',mime:'text/plain',size:45}];
 sources=[{...source,url:'https://example.org/unrelated'}];
 fit();chips();
 for(const [id,label,web] of [['earlier-reply','Regenerate','on'],['refinement','Generate another answer','auto'],
                              ['earlier-reply','Regenerate','off']]){
  await setPrefs({web});
  await openChat('d','answer',true);
  check(chat.leaf==='answer'&&chat.messages.at(-1).id==='answer','fixture must have a later turn');
  const article=$('messages').querySelector('article[data-id="'+id+'"]');
  const button=[...article.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')===label||
                 b.title===label||b.textContent.trim()===label);
  check(button&&!button.disabled&&button.offsetWidth,'missing '+label+' on '+id);
  const count=requests.length;
  const completed=new Promise(resolve=>window.addEventListener('local-task-complete',()=>resolve(true),{once:true}));
  button.click();
  check(await Promise.race([completed,wait(2000).then(()=>false)]),label+' did not submit and finish');
  check(requests.length===count+1,'expected exactly one retry');
  const sent=requests[count];
  check(sent.id==='d'&&sent.retry==='refinement','retry must name the original user message');
  check(sent.retryReply==='earlier-reply','retryReply must identify the visible historical assistant answer');
  check(sent.retryFrom==null&&!sent.continue,'a successful answer is neither a failed checkpoint nor a continuation');
  check(sent.web===web,'honor the current web preference '+web);
  check(sent.sources==null&&sent.files.length===0&&sent.text==='', 'never submit prior results or the active draft as new input');
  check(!/example\.org|unrelated-upload|local folder|ocean currents/i.test(JSON.stringify(sent)), 'no old sources or derived search query');
  check(draft.value==='Do not submit my unrelated draft.'&&sources[0].url.endsWith('/unrelated')&&files[0].id==='unrelated-upload',
        'retry must preserve the unrelated draft')
 }
 return 'PASS'
})().then(value=>window.result=value).catch(error=>window.result=String(error)+' '+error.stack);
"""


class RegenerateUI(unittest.TestCase):
    def test_historical_research_refinement(self):
        # The WebKit fixture is ephemeral and blocks network access with CSP.
        # Load the production event handlers from an isolated static snapshot.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('index.html', 'stats.css', 'ui.css', 'stats.js', 'viewer.js', 'composer.js', 'ui.js'):
                (root / name).write_bytes((ui.ROOT / name).read_bytes())
            with patch.object(ui, 'ROOT', root), patch.object(ui, 'SCENARIO', SCENARIO):
                ui.ChatControls.test_sidebar(self)


if __name__ == '__main__':
    unittest.main()
