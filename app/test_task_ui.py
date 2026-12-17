"""Offline WebKit checks with the existing synthetic chat renderer."""
from unittest.mock import patch
import unittest

import test_chat_ui as ui


SCRIPT = r"""
async function tasksExercise(){
 await setupSample();
 const baseline=post;
 const sent=[],directions=[],edits=[],updates=[];
 let polls=0;
 job='active';
 setLiveActivity({id:job,chat:'d',user:'answer',stage:'Writing'});
 post=async(key,d={})=>{
  if(key==='send'){sent.push(d);return {queued:true,job:'later',chat:'d'}}
  if(key==='job'){
   if(++polls===1)throw new TypeError('Network unavailable');
   return {id:job,canSteer:true,chat:'d',user:'answer'}
  }
  if(key==='tasks'){
   if(d.action==='steer'){directions.push(d);return {ok:true}}
   return [{id:'later',state:'queued',chat:'d',text:'My message',directions:[],created:1640995200}]
  }
  if(key==='updates'){updates.push(d);return {installed:'v0.5.0',enabled:false,downloads:false}}
  if(key==='workflows')return [];
  if(key==='schedule-edit'){edits.push(d);return {ok:true}}
  return baseline(key,d)
 };
 draft.value='My message';fit();
 check(document.querySelector('.task-bar').textContent.includes('Queue'),'queue action');
 const result=await LocalTasks.poll(job);
 check(polls===2&&sent.length===0&&result.canSteer,'idempotent reconnect');
 const steer=[...document.querySelectorAll('.task-bar button')].find(b=>b.textContent==='Steer');
 check(steer,'steer available');
 steer.click();await wait(30);
 check(directions.length===1&&directions[0].text==='My message'&&!draft.value,'direction sent once');
 draft.value='Next request';fit();
 draft.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}));
 await wait(30);
 check(sent.length===1&&sent[0].text==='Next request'&&!draft.value&&job==='active','queue with Enter');
 await LocalTasks.panel();
 check(content.textContent.includes('Queued')&&content.textContent.includes('My message'),'task list');
 close();clearJob();
 LocalTasks.editor();
 content.querySelector('input').value='Schedule';
 content.querySelector('textarea').value='A prompt';
 content.querySelector('.task-days input').click();
 content.querySelector('button.primary').click();await wait(30);
 check(edits.length===1&&edits[0].days.length===6&&edits[0].prompt==='A prompt','weekday editor');
 const preferences=LocalUpdates.panel();dialog('Updates',preferences);await wait(30);
 check(updates.length===1&&updates[0].action==='status','settings never opt in');
 const checks=preferences.querySelectorAll('input');
 check(!checks[0].checked&&checks[1].disabled,'automatic updates off');
 checks[0].click();checks[1].click();preferences.querySelector('button').click();await wait(30);
 check(updates.length===2&&updates[1].action==='configure'&&updates[1].enabled&&updates[1].downloads,'update preferences saved');
 check(document.body.scrollWidth<=innerWidth+1,'no page overflow');
 return 'PASS'
}
tasksExercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""


class TaskUI(unittest.TestCase):
    def test_queue_and_editor(self):
        page = ui.page
        css = (ui.ROOT/'tasks.css').read_text()
        script = '\n'.join((ui.ROOT/name).read_text() for name in ('tasks.js', 'updates.js')) + '\n' + SCRIPT
        def bundled(_):
            return page(script).replace('</style>', css+'</style>', 1)
        with patch.object(ui, 'page', bundled):
            ui.ChatControls.test_sidebar(self)
