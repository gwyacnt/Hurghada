"""Canvas regressions. Use synthetic chats and temporary repositories only."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import approvals
import canvas
import control


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('''PRAGMA foreign_keys=ON;
            CREATE TABLE chats(id TEXT PRIMARY KEY);
            INSERT INTO chats VALUES ('a'), ('b');
            CREATE TABLE desktop_default(id INTEGER,mode TEXT);
            INSERT INTO desktop_default VALUES (1,'ask');
            CREATE TABLE desktop_override(chat_id TEXT,mode TEXT);''')

    def request(self, action, **data):
        return canvas.api(self.db, {'id':'a', 'action':action, **data}, None, lambda t:t)

    def test_versions_scope_export_and_delete(self):
        base = self.request('save', title='hello.py', format='code', content='one\n')
        doc = base['doc']
        second = self.request('save', title='hello.py', format='code', content='two\n', doc=doc, rev=1)
        self.assertEqual(second['rev'], 2)
        with self.assertRaisesRegex(ValueError, 'newer'):
            self.request('save', title='hello.py', format='code', content='old', doc=doc, rev=1)
        self.assertEqual(self.request('list')['documents'][0]['rev'], 2)
        self.assertEqual(self.request('list',id='b')['documents'], [])
        with self.assertRaises(ValueError):
            self.request('read', id='b', doc=doc, rev=2)
        with self.assertRaises(ValueError):
            canvas.download(self.db,'b',doc,'1')
        self.assertIn('-one\n+two\n',self.request('diff', doc=doc, rev=1, content='two\n', format='code')['diff'])
        self.assertEqual(canvas.download(self.db,'a',doc,'1'), ('hello.py', b'one\n'))
        first = self.request('read', doc=doc, rev=1)
        restored = self.request('save', **dict(first,rev=2))
        self.assertEqual((restored['rev'],restored['content']),(3,'one\n'))
        unsafe = self.request('save', title='раздел"\n/../file', format='html', content='sample')
        filename, _ = canvas.download(self.db,'a',unsafe['doc'],1)
        self.assertRegex(filename,r'^[a-zA-Z0-9._ -]+\.html$')
        self.db.execute("DELETE FROM chats WHERE id='a'")
        self.assertFalse(self.db.execute('SELECT 1 FROM canvas_versions').fetchone())

    def test_previews_are_inert(self):
        raw = '''<style>@import 'https://x'</style><SCRIPT>alert(1)</SCRIPT>
                 <div onclick="danger()"><img src="http://x"><a href="javascript:bad">Title</a>
                 <form><base href="/"><h2 style="background:url(//x)">Heading</h2></form></div>'''
        for kind in ('html','markdown'):
            html = self.request('preview',format=kind,content=raw)['html']
            self.assertIn('<h2>Heading</h2>',html)
            self.assertNotRegex(html,'danger|script|form|base|http|url|src|alert|<a|<img')
        self.assertIn('&lt;script&gt;',self.request('preview',format='csv',content='x,y\n1,<script>')['html'])
        self.assertIn('&lt;b&gt;',self.request('preview',format='code',content='<b>')['html'])
        self.assertIn('<svg',self.request('preview',format='diagram',content='A -> B')['html'])
        with self.assertRaises(ValueError):
            self.request('save',title='a',content='a' * (canvas._LIMIT + 1), format='code')

    def test_desktop_permission_bound_to_exact_command(self):
        data={'_desktop':True,'id':'a','action':'run','path':'/local/fixture',
              'command':'printf hi','inlineReview':True}
        with patch.object(canvas,'_git',return_value='/local/fixture\n') as git, \
             patch.object(control,'run_regular',return_value='Exit 0\nhi') as run:
            with self.assertRaises(approvals.Review) as ctx:
                canvas.api(self.db,data,approvals.manual('canvas',data),None)
            git.assert_not_called()
            prompt=ctx.exception.response['permission']
            self.assertIn('printf hi',prompt['command'])
            approved=dict(data,allow=True,permissionToken=prompt['token'])
            with self.assertRaises(ValueError):
                approvals.manual('canvas',dict(approved,command='printf changed'))
            run.assert_not_called()
            with self.assertRaises(approvals.Review) as ctx:
                canvas.api(self.db,data,approvals.manual('canvas',data),None)
            approved['permissionToken']=ctx.exception.response['permission']['token']
            result=canvas.api(self.db,approved,approvals.manual('canvas',approved),None)
            self.assertEqual(result['output'],'Exit 0\nhi')
            with self.assertRaises(ValueError):
                approvals.manual('canvas',approved)

    def test_auth_and_canvas_export(self):
        from test_video_api import server, request
        import chat
        with tempfile.TemporaryDirectory() as tmp, patch.object(chat,'DB',Path(tmp)/'test.sqlite'), \
             patch.object(server,'SESSION','fixture'):
            db=chat.connect()
            db.execute("INSERT INTO chats(id,title) VALUES('sample','Sample')")
            db.commit()
            db.close()
            cookie='localai_session=fixture'
            headers=['Origin: '+server.ORIGIN,'X-Local-AI: desktop']
            body=dict(id='sample',action='save',title='example.html',format='html',content='<b>Text</b>')
            route='/api/canvas'
            self.assertNotEqual(request(route,method='POST',headers=headers,body=body)[0],200)
            status,_,data=request(route,method='POST',cookie=cookie,headers=headers,body=body)
            self.assertEqual(status,200,data)
            item=json.loads(data)
            url='/file?kind=canvas&id=sample&doc='+item['doc']+'&rev=1'
            self.assertNotEqual(request(url)[0],200)
            status,fields,data=request(url,cookie=cookie)
            self.assertEqual(status,200)
            self.assertIn('attachment',fields['Content-Disposition'])
            self.assertEqual(fields['Content-Type'],'application/octet-stream')
            self.assertEqual(data,b'<b>Text</b>')
            self.assertEqual(request(url.replace('id=sample','id=unknown'),cookie=cookie)[0],404)

    def test_svg_preview(self):
        source='<svg viewBox="0 0 100 30" onload="bad()"><rect width="99" height="22" fill="url(https://x)"/><text x="50" y="12">&lt;tag&gt;</text></svg>'
        result=self.request('preview',format='svg',content=source)['html']
        self.assertIn('&lt;tag&gt;',result)
        self.assertNotRegex(result,'onload|https|bad|url')
        for child in ('script','animate','foreignObject','image','use','a'):
            with self.assertRaises(ValueError):
                self.request('preview',format='svg',content='<svg><'+child+'/></svg>')

    def test_workspace_access(self):
        data={'_desktop':True,'id':'a','action':'changes','path':'/local/fixture'}
        with patch.object(canvas,'_git') as git:
            for forged in ({'_desktop':False},{'_desktop':None}):
                with self.assertRaises(ValueError):
                    canvas.api(self.db,dict(data,**forged),lambda *a,**kw:True,None)
            with self.assertRaises(ValueError):
                canvas.api(self.db,data,None,None)
            self.db.execute("UPDATE desktop_default SET mode='off'")
            with self.assertRaises(ValueError):
                canvas.api(self.db,data,lambda *a,**kw:True,None)
            git.assert_not_called()

    def test_worktree_arguments(self):
        data={'_desktop':True,'id':'a','action':'worktree','path':'/local/repo','name':'review-1'}
        with patch.object(canvas,'_git',return_value='/local/repo\n') as git, \
             patch.object(Path,'home',return_value=Path('/local/home')):
            result=canvas.api(self.db,data,lambda *a,**kw:True,None)
            dest='/local/home/.codex/worktrees/review-1/repo'
            self.assertEqual(result,{'path':dest})
            git.assert_called_with(Path('/local/repo'),'worktree','add','-b','review-1',dest,'HEAD')
            with self.assertRaises(ValueError):
                canvas.api(self.db,dict(data,name='../outside'),lambda *a,**kw:True,None)

    def test_real_hunks_selective_undo_and_test(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,HOME=tmp,GIT_CONFIG_NOSYSTEM='1'), \
             patch.object(control,'HOME',Path(tmp)),patch.object(control.f,'DATA',Path(tmp)):
            root=Path(tmp)/'synthetic repository'
            root.mkdir()
            def git(*args):
                subprocess.run(['git',*args],cwd=root,check=True,capture_output=True)
            git('init','-q')
            f=root/'example text'
            baseline=''.join(str(i)+'\n' for i in range(25))
            f.write_text(baseline)
            git('add','.')
            git('-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','Initial')
            f.write_text('first\n'+baseline+'last\n')
            def call(op,**data):
                return canvas.api(self.db,dict(_desktop=True,id='a',action=op,path=str(root),**data),
                                  lambda *a,**kw:True,None)
            initial=call('changes')
            self.assertEqual(len(initial['unstaged']),2)
            first=initial['unstaged'][0]['patch']
            call('stage',patch=first)
            staged=call('changes')
            self.assertEqual(len(staged['staged']),1)
            self.assertEqual(len(staged['unstaged']),1)
            with self.assertRaises(ValueError):
                call('discard',patch=first)
            call('unstage',patch=staged['staged'][0]['patch'])
            call('discard',patch=call('changes')['unstaged'][0]['patch'])
            self.assertEqual(f.read_text(),baseline+'last\n')
            call('apply',patch=first)
            self.assertEqual(f.read_text(),'first\n'+baseline+'last\n')
            extra=root/'new file'
            extra.write_text('review me\n')
            hidden=root/'.ignored'
            hidden.write_text('hidden\n')
            entries=[i for i in call('changes')['unstaged'] if i.get('new')]
            self.assertEqual(len(entries),1)
            untracked=entries[0]['patch']
            self.assertIn('+review me',untracked)
            with self.assertRaises(ValueError):
                call('discard',patch=untracked)
            call('stage',patch=untracked)
            self.assertIn('new file',call('changes')['staged'][0]['patch'])
            result=call('run',command="test -s 'example text' && printf verified")
            self.assertEqual(result['output'],'Exit 0\nverified')
            with self.assertRaises(ValueError):
                call('apply',patch='--- /dev/null\n+++ b/../outside\n@@ -0,0 +1 @@\n+oops\n')
            self.assertFalse((Path(tmp)/'outside').exists())


SCENARIO=r"""
(async()=>{
 const defaultPost=post;
 const docs=[],reviews=[];
 post=async(key,d={})=>{
  if(key==='upload')return {name:d.name,id:'fake',kind:'upload',mime:d.type,size:d.size};
  if(key!=='canvas')return defaultPost(key,d);
  if(d.action==='list')return {documents:docs.slice(-1)};
  if(d.action==='save'){docs.push({...d,doc:'test',rev:docs.length+1});return docs.at(-1)}
  if(d.action==='read')return docs[d.rev-1];
  if(d.action==='preview')return {html:'<strong>Example</strong>'};
  if(d.action==='diff')return {diff:'-one\n+two\n'};
  if(!d.permissionToken)return {permission:{token:'fixture',title:'Review changes',command:d.path,expires:Date.now()/1000+60}};
  reviews.push(d);
  return {status:'sample',trees:'main',staged:[],unstaged:[{editable:true,patch:'--- a/file.txt\n+++ b/file.txt\n@@ -1 +1 @@\n-one\n+two\n'}]};
 };
 await setupSample();
 const panel=$('infoBody');
 async function click(name){
  const node=[...panel.querySelectorAll('button')].find(x=>x.textContent.trim()===name||x.title===name);
  check(node&&!node.disabled&&node.offsetWidth,'Missing or disabled '+name);
  node.click();await wait(22)
 }
 const edit=(node,value)=>{node.value=value;node.dispatchEvent(new Event('input',{bubbles:true}))};
 $('messages').querySelector('[title="Open in canvas"]').click();
 const source=panel.querySelector('.canvas-source');
 check(source.value.includes('attachments'),'reply to editor');
 check(panel.scrollWidth<=panel.clientWidth+1,'editor overflow');
 edit(source,'one');await click('Save version');
 check(docs.length===1&&panel.querySelector('.canvas-download').href.includes('rev=1'),'first save and download');
 edit(source,'two');await click('Save version');await click('Compare');
 check(panel.querySelector('.canvas-diff .removed').textContent.trim()==='-one','diff');
 await click('Load version');
 check(source.value==='one','restore first version');
 await click('Preview');
 check(!source.offsetHeight&&panel.querySelector('.canvas-preview strong').textContent==='Example','static preview');
 await click('Edit');check(source.offsetHeight,'editor is visible');
 await click('Back to files');await click('Canvas');await click('Resume unsaved changes');
 check(panel.querySelector('.canvas-source').value==='one','preserve unsaved text');
 await click('Back to files');
 chat.messages[0].attachments=['a','b'].map(id=>({id,name:id+'.png',mime:'image/png',available:true}));
 repaintPanel(true);await click('Compare images');
 check(panel.querySelectorAll('.canvas-compare img').length===2,'pair of images');
 const range=panel.querySelector('input[type=range]');
 edit(range,'75');check(panel.querySelector('.canvas-divider').style.left==='75%','compare slider');
 await click('Back to files');await click('Code workspace');
 edit(panel.querySelector('input'),'/local/fixture');await click('Refresh changes');
 check(!modal.open&&$('approvals').textContent.includes('/local/fixture'),'inline workspace review');
 $('approvals').querySelector('.primary').click();await wait(30);
 check(reviews[0].allow&&panel.querySelector('.canvas-hunk'),'changes loaded after approval');
 panel.querySelector('.canvas-feedback').open=true;
 edit(panel.querySelector('.canvas-feedback textarea'),'Check this line');
 await click('Add to prompt');
 check(draft.value.includes('Check this line')&&!draft.value.includes('+two')&&files[0].name==='change-1.txt','hunk feedback');
 window.result='PASS'
})().catch(e=>{window.result=String(e)+' '+e.stack})
"""


class CanvasWebKit(unittest.TestCase):
    def test_native_panel(self):
        import test_chat_ui as ui
        # Use the same offline desktop/mobile fixture and window sizes as the chat tests.
        page=ui.page(SCENARIO)
        if 'window.LocalCanvas={' not in page:
            page=page.replace('<script>','<script>'+ (ui.ROOT/'canvas.js').read_text() + '\n',1)
        page=page.replace('<style>','<style>'+ (ui.ROOT/'canvas.css').read_text() + '\n',1)
        with patch.object(ui,'page',return_value=page):
            ui.ChatControls.test_sidebar(self)


if __name__=='__main__':
    unittest.main()
