"""Offline WebKit checks for the chat sidebars. Uses fictional conversations only."""
from pathlib import Path
import re
import unittest

ROOT=Path(__file__).parent
FIXTURE=r"""
const check=(condition,message)=>{if(!condition)throw Error(message)};
const clone=value=>JSON.parse(JSON.stringify(value));
const rowOf=id=>[...$('list').querySelectorAll('[data-id]')].find(row=>row.dataset.id===id);
let focused=false,declaredRead=[],deletes=[],rev=1,titles=[{id:'empty',title:'Title without messages'}];
document.hasFocus=()=>focused;
const sampleState={preferences:{web:'on',mode:'general',theme:'dark',agents:'auto',tools:true},projects:[{id:'p',name:'Home network',chats:4}],desktop:true,stats:{}};
const rows=[
 {id:'a',title:'Network notes',pinned:1},
 {id:'b',title:'Weekend itinerary',running:'run'},
 {id:'c',title:'Reading list',unread:true,unreadReply:'answer'},
 {id:'d',title:'How does local search work?'},
 {id:'e',title:'Compare two text editors'},
 {id:'f',title:'A long conversation name with a very long last word for clipping'},
 {id:'g',title:'Old draft',archived:1}
].map(item=>({source:'local',updated:1640995200,...item}));
const demoActivity=[{label:'Reading context',at:0.1},{label:'Searching the web',at:1.9},{label:'Reading public pages',at:3.1},{label:'Thinking',at:6.4},{label:'Writing',at:10.1},{label:'Saving reply',at:14.1}];
const demoTrace={seconds:14.23,usage:{input:1290,output:271,reasoning:105},tools:[],activity:demoActivity,model:'Local AI',web:{rounds:1,pagesRead:3}};
const demoTurns=[
 {id:'m1',role:'user',content:'What is stored on the computer?',created:1640995200},
 {id:'m2',role:'assistant',content:'Your chat history and attachments stay on this computer.',created:1640995210,trace:{model:'Local AI'}},
 {id:'ask',role:'user',content:'And what happens when I ask for a web search?',created:1640995260},
 {id:'answer',role:'assistant',created:1640995274,parent_id:'ask',trace:demoTrace,content:'The app finds pages relevant to your request and checks them before it replies.',html:'<p>The app finds pages relevant to your request and checks them before it replies. <a href="https://example.org/research">Read more</a></p>'}
];
post=async(key,d={})=>{
 if(key==='list')return clone({revision:String(rev),chats:rows.filter(r=>!d.q||r.title.includes(d.q)),missing:titles});
 if(key==='state')return clone(sampleState);
 if(key==='status')return engine;
 if(key==='desktop')return {mode:'ask'};
 if(key==='sidebar'){
  const watched=rows.find(r=>r.id===d.watch);
  return {revision:String(rev),exists:!!watched,title:watched?.title}
 }
 if(key==='detail')return clone({...rows.find(o=>o.id===d.id),leaf:d.leaf||'answer',current_id:'answer',leaves:[{id:'answer'}],messages:demoTurns,conversation_files:[{id:'file',name:'notes.md',mime:'text/markdown',available:true,size:512}]});
 if(key==='preferences'){Object.assign(sampleState.preferences,d);return clone(sampleState.preferences)}
 if(key==='edit'){
  const item=rows.find(o=>o.id===d.id);
  Object.assign(item,d);if('project' in d)item.project_id=d.project||null;
  rev++;return {ok:true}
 }
 if(key==='delete_chat'){check(d.confirm===true,'missing confirmation');deletes.push(d.id);rows.splice(rows.findIndex(x=>x.id===d.id),1);rev++;return {ok:true}}
 if(key==='remove_title'){check(d.confirm===true&&d.id==='empty','title-only request');titles=[];rev++;return {ok:true}}
 if(key==='mark_read'){
  declaredRead.push(d);const item=rows.find(x=>x.id===d.id);
  if(d.reply!==item.unreadReply)return {marked:false};
  item.unread=false;item.unreadReply=null;rev++;return {marked:true}
 }
 throw Error('Unexpected request '+key)
};
async function setupSample(){
 await state();engine={name:'Qwen4 35B · High',ready:true,voice:true,profiles:{active:'normal'}};
 window.ChatStats?.install(post,()=>chat);
 await fresh(false);await sidebar();await refresh();await openChat('d');await wait(80)
}
"""
SCENARIO=r"""
async function exercise(){
 await setupSample();
 check($('footnote').textContent===''&&!$('footnote').offsetHeight,'general composer footnote');
 check(getComputedStyle(document.querySelector('main>header')).backgroundColor==='rgb(24, 24, 24)','dark header');
 setTheme('light');check(document.querySelector('meta[name=theme-color]').content==='#ffffff','light chrome');setTheme('dark');
 check($('pinnedItems').contains(rowOf('a'))&&document.querySelectorAll('button[data-id="a"]').length===1,'pin has one row');
 check(rowOf('b').querySelector('.running')&&rowOf('c').querySelector('.new-message'),'running and unread affordances');
 // Naming can finish during a response, even while the user is moving the chat.
 document.body.dataset.ready='true';
 const active=rows.find(r=>r.id==='d'),label=$('title').querySelector('.ellipsis'),turn=$('messages').firstElementChild;
 draft.value='Unsent question';fit();
 $('title').querySelector('button').click();
 const titleField=content.querySelector('input'),initial=titleField.value;
 content.querySelector('select').value='p';
 active.title='Local search explained';active.running='naming';rev++;
 await sidebar();
 check(chat.title===active.title&&label.textContent===active.title&&rowOf('d').textContent===active.title,'new title in sidebar and header');
 check(rowOf('d').querySelector('.running')&&turn===$('messages').firstElementChild&&draft.value==='Unsent question','title preserves stream and draft');
 check(modal.open&&titleField.value===initial,'title refresh preserves the open edit dialog');
 content.querySelector('button.primary').click();await wait(30);
 check(active.project_id==='p'&&active.title==='Local search explained','moving chat keeps generated title');
 $('query').value='Weekend';await sidebar();
 $('title').querySelector('button').click();content.querySelector('input').value='My own title';
 active.title='New title on another device';rev++;
 await syncSidebar();
 check(!rowOf('d')&&chat.title===active.title&&label.textContent===active.title,'filtered chat follows its watched title');
 check(content.querySelector('input').value==='My own title','manual rename in progress is untouched');
 content.querySelector('button.primary').click();await wait(30);
 check(active.title==='My own title'&&label.textContent===active.title,'manual rename wins');
 active.running=null;rev++;$('query').value='';draft.value='';fit();await sidebar();
 if(narrow())$('expand').click();
 rowOf('d').nextElementSibling.click();
 check(!$('chatMenu').hidden&&$('chatMenu').querySelectorAll('[role=menuitem]').length===4,'row actions');
 $('chatMenu').firstElementChild.click();await wait(30);
 check($('pinnedItems').contains(rowOf('d'))&&chat.pinned,'pin from row');
 $('pinFold').click();check($('pinnedItems').hidden,'collapse pinned');$('pinFold').click();
 rowOf('d').nextElementSibling.click();$('chatMenu').firstElementChild.click();await wait(30);
 check($('chats').contains(rowOf('d'))&&!chat.pinned,'unpin');
 await openChat('c');await wait(80);
 check(!declaredRead.length,'background reply should be unread');
 focused=true;await markVisibleRead();
 check(declaredRead.length===1&&declaredRead[0].reply==='answer'&&!rowOf('c').querySelector('.new-message'),'reading a visible reply');
 $('openInfo').click();
 check(!$('chatInfo').hidden&&$('infoBody').querySelectorAll('.outline-row').length===2,'overview');
 check($('chatInfo').getBoundingClientRect().right<=innerWidth+1&&$('infoBody').scrollWidth<=$('infoBody').clientWidth+1,'drawer fits');
 check(panelCoversChat()===(innerWidth<=1100),'overlay breakpoint');
 $('resourcesTab').click();
 check($('infoBody').querySelectorAll('.resource-link').length===2,'one file and one link');
 $('activityTab').click();
 check($('panelLog').querySelectorAll('li').length===6&&$('panelLog').textContent.includes('105 reasoning tokens'),'saved activity');
 const entry=$('messages').querySelector('.thinking-details');
 check(!entry.offsetHeight,'hidden by default');$('thinkingToggle').click();await wait(30);
 check(entry.open&&entry.offsetHeight>0&&sampleState.preferences.showThinking,'toggle thinking on');
 $('thinkingToggle').click();await wait(30);
 check(!entry.offsetHeight&&!sampleState.preferences.showThinking,'toggle thinking off');
 // Simulate a full stream transition while the previous reply is selected.
 demoTurns.push({id:'m5',role:'user',content:'Any extra detail?',created:1640995300});
 await openChat('c','m5');openInfo('activity','answer');
 const original=post;
 let observed=false;
 post=async(key,d)=>{
  if(key!=='job')return original(key,d);
  if(!observed){observed=true;return {chat:'c',user:'m5',stage:'Writing',activity:demoActivity.slice(0,3)}}
  check($('activityReply')?.value===''&&$('panelLog')?.querySelectorAll('li').length===3,'live instead of old reply');
  demoTurns.push({id:'m6',role:'assistant',content:'Here you go.',created:1640995310,parent_id:'m5',trace:{...demoTrace,activity:demoActivity.slice(0,4)}});
  return {chat:'c',user:'m5',done:true,reply:'m6'}
 };
 await follow('fixture');post=original;
 check($('activityReply')?.value==='m6'&&$('panelLog').querySelectorAll('li').length===4,'newly completed activity');
 $('closeInfo').click();check($('chatInfo').hidden&&!document.querySelector('main').inert,'close and focus');
 $('messages').querySelector('button[aria-label="View response activity"]').click();
 check(!$('chatInfo').hidden&&$('activityTab').getAttribute('aria-selected')==='true','per reply activity');
 document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));check($('chatInfo').hidden,'escape');
 draft.value='Do not lose this draft';fit();if(narrow())$('expand').click();
 rowOf('e').nextElementSibling.click();$('chatMenu').lastElementChild.click();
 check(modal.open&&content.textContent.includes('Compare two text editors')&&content.textContent.includes('images, videos, previews')&&!deletes.length,'delete names chat and its media');
 modal.querySelector('.delete-cancel').click();await wait(20);check(!deletes.length,'cancelled');
 rowOf('e').nextElementSibling.click();$('chatMenu').lastElementChild.click();$('confirmDelete').click();await wait(35);
 check(deletes[0]==='e'&&!rowOf('e')&&draft.value==='Do not lose this draft','delete only requested chat');
 confirmDelete(rows.find(r=>r.id==='b'));check(!modal.open&&deletes.length===1,'block running chat deletion');
 hideNav();$('openInfo').click();$('overviewTab').click();$('infoBody').querySelector('.info-delete').click();$('confirmDelete').click();await wait(40);
 check(!chat&&!rowOf('c')&&!drafts.has('chat:c:answer')&&deletes[1]==='c','delete active chat');
 await openChat('f');draft.value='My other device deleted this conversation';fit();
 rows.splice(rows.findIndex(r=>r.id==='f'),1);rev++;document.body.dataset.ready='true';
 await syncSidebar();
 check(!chat&&!rowOf('f')&&draft.value==='My other device deleted this conversation','remote deletion keeps a draft');
 missing(titles[0]);$('removeTitle').click();
 check(modal.open&&content.textContent.includes('Title without messages'),'confirm title only');
 $('confirmDelete').click();await wait(30);
 check(!titles.length&&!isMissing&&deletes.length===2,'remove only missing title');
 check(document.body.scrollWidth<=innerWidth+1,'no page overflow');
 return 'PASS'
}
exercise().then(v=>window.result=v).catch(e=>window.result=String(e)+' '+e.stack);
"""

def page(script):
    html=(ROOT/'index.html').read_text()
    html=re.sub(r'<link [^>]+>|<script [^>]+></script>','',html)
    policy="<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:\">"
    css=(ROOT/'ui.css').read_text()+(ROOT/'stats.css').read_text()
    html=html.replace('<head>','<head>'+policy+'<style>'+css+'</style>')
    code=(ROOT/'stats.js').read_text()+'\n'+(ROOT/'ui.js').read_text().split('\nboot().catch')[0]
    return html.replace('</body>','<script>'+code+'\n'+FIXTURE+script+'</script></body>')


class ChatControls(unittest.TestCase):
    def test_sidebar(self):
        try:
            import gi
            gi.require_version('Gtk','3.0')
            gi.require_version('WebKit2','4.1')
            from gi.repository import GLib, Gtk, WebKit2
        except (ImportError,ValueError):
            self.skipTest('WebKitGTK is required')
        if not Gtk.init_check()[0]:
            self.skipTest('A graphical session is required')
        for width in (340,820,1120,1440):
            with self.subTest(width=width):
                win=Gtk.OffscreenWindow()
                win.set_default_size(width,820)
                web=WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
                web.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
                win.add(web)
                win.show_all()
                loop=GLib.MainLoop()
                result=[]
                def done(view,res,*_):
                    value=view.evaluate_javascript_finish(res).to_string()
                    if value:
                        result.append(value)
                        loop.quit()
                def poll():
                    web.evaluate_javascript("window.result||''",-1,None,None,None,done,None)
                    return True
                web.load_html(page(SCENARIO),None)
                timer=GLib.timeout_add(100,poll)
                timeout=GLib.timeout_add_seconds(12,lambda:(loop.quit(),True)[1])
                try:
                    loop.run()
                    self.assertEqual(result,['PASS'])
                finally:
                    GLib.source_remove(timer)
                    GLib.source_remove(timeout)
                    win.destroy()

if __name__=='__main__':
    unittest.main()
