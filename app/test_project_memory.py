"""Offline cross-feature checks, using synthetic data and a fresh per-test DB."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

import chat
import features
import importer
import media_review
import orchestrator
import research_plan
import workspace
from test_video_api import server


class Workspace(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(chat,'DB',self.home/'test.sqlite'))
        self.enterContext(patch.object(features,'DATA',self.home))
        self.enterContext(patch.object(features,'config',return_value=dict(model='fixture',name='Fixture',context=16384)))
        chat.init()
        self.c=c=chat.connect()
        self.addCleanup(c.close)
        self.rules='x'*3970+'Check generated manifests.'
        with c:
            for pid in ('one','two'):
                server.api(c,'project',dict(id=pid,name=pid,instructions=self.rules))
            for cid,pid in (('a','one'),('b','one'),('c','two')):
                c.execute('INSERT INTO chats VALUES(?,?,?,1,1,?,NULL)',(cid,cid,pid,'local'))
            a=importer.append(c,'a','user','What about Azurite?')
            self.fork=importer.append(c,'a','assistant','Old branch Zeolite',a)
            self.child=importer.append(c,'a','user','Continue',self.fork)
            self.new=importer.append(c,'a','assistant','Current branch',a)
            self.other=importer.append(c,'b','user','Azurite uses bronze.')
            importer.append(c,'c','user','Azurite confidential')

    def request(self,action,project='one',**d):
        return workspace.api(self.c,dict(project=project,action=action,**d))

    def test_project_boundary_pinned_and_moved(self):
        self.request('remember',id=self.other)
        text,refs=workspace.recall(self.c,'one','Azurite','a',4000,False)
        self.assertIn('bronze',text)
        self.assertNotIn('confidential',text)
        self.assertIn('source',refs[0])
        with self.assertRaises(ValueError):self.request('read','two',id=refs[0]['source'])
        with self.c:self.c.execute("UPDATE chats SET project_id='two' WHERE id='b'")
        self.assertEqual(self.request('list'),[])
        self.assertEqual(workspace.recall(self.c,'one','Azurite','a',4000),('',[]))

    def test_forget_blocks_automatic_recall_and_remember_restores_it(self):
        def recall():return workspace.recall(self.c,'one','Azurite','a',4000)
        self.request('remember',id=self.other)
        self.request('remember',id=self.other)
        sources=recall()[1]
        self.assertEqual(len(sources),1)
        self.assertEqual(sources[0]['message'],self.other)
        self.request('forget',id=sources[0]['source'])
        self.assertEqual(recall(),('',[]))
        self.assertIn('bronze',importer.history(self.c,'b')[-1]['content'])
        self.request('remember',id=self.other)
        self.assertIn('bronze',recall()[0])

    def test_context_end_and_memory_isolation(self):
        job={}
        body,_,_=chat.build_context(self.c,'a',self.new,dict(tools=False),job)
        self.assertIn(self.rules,body['messages'][0]['content'])
        notes=orchestrator.context(self.c,'one','a','Azurite',2000,{},job,True)
        self.assertEqual(notes,'')
        self.assertIn('bronze',job['_privateContext'])
        self.assertNotIn('confidential',job['_privateContext'])
        self.assertEqual(orchestrator.context(self.c,'one','a','Azurite',2000,dict(related=False),{},False),'')

    def test_file_index_search_and_forget(self):
        folder=self.home/'uploads';folder.mkdir()
        upload=folder/'sample';upload.write_text('The Azurite delivery is Friday.')
        with self.c:self.c.execute("INSERT INTO pending VALUES('sample','a.txt',?,'text/plain',31,0)",(str(upload),))
        sid=self.request('index',id='sample',name='folder/a.txt')['id']
        self.assertFalse(upload.exists())
        self.assertEqual(self.request('list',q='FRIDAY')[0]['name'],'folder/a.txt')
        self.assertEqual(self.request('list','two'),[])
        self.request('forget',id=sid)
        self.assertEqual(self.request('list'),[])

    def test_search_navigates_to_branch(self):
        row=chat.list_chats(self.c,dict(q='zeolite'))['chats'][0]
        self.assertEqual((row['matchId'],row['matchLeaf']),(self.fork,self.child))
        self.assertIn(self.fork,[m['id'] for m in importer.history(self.c,'a',row['matchLeaf'])])
        self.assertEqual(importer.history(self.c,'a')[-1]['id'],self.new)

    def test_restart_pending_and_draft_deletion(self):
        folder=self.home/'uploads';folder.mkdir()
        path=folder/'pending';path.write_text('data')
        with self.c:self.c.execute("INSERT INTO pending VALUES('pending','n.txt',?,'text/plain',4,0)",(str(path),))
        key='chat:a:'+self.new
        self.request('save',key=key,_desktop=True,value=dict(text='draft',desktopDraft='secret',files=[dict(kind='upload',id='pending')]))
        chat.init()
        draft=self.request('restore',_desktop=True)[key]
        self.assertEqual(draft['text'],'draft')
        self.assertEqual(draft['files'][0]['name'],'n.txt')
        self.assertNotIn('desktopDraft',draft)
        self.assertFalse(self.request('restore',_desktop=False))
        path.unlink()
        self.assertFalse(self.request('restore',_desktop=True)[key]['files'])
        with self.c:self.c.execute("DELETE FROM chats WHERE id='a'")
        self.assertFalse(self.request('restore',_desktop=True))


class Review(unittest.TestCase):
    def test_native_review_contains_no_prompt_or_command(self):
        import tasks
        job=dict(_tracked=True,_taskDesktop=True,text='private',command='private')
        with patch.object(tasks,'_background') as send:
            tasks.needs_review(dict(job,_taskDesktop=False))
            tasks.needs_review(dict(job,cancel=True))
            tasks.needs_review(job)
            send.assert_called_once_with('A request is waiting for your review.')

    def test_verifier_no_repeat_failed_command(self):
        job=dict(_tracked=True)
        self.assertTrue(orchestrator.record(job,'desktop_command','Exit 7\nNo output'))
        with patch.object(orchestrator.online_research,'_local',return_value='REVISE\nThe test failed.') as review:
            answer=orchestrator.review(dict(text='Run tests',_orchestrate=True),job,'All passed.',[])
        self.assertEqual(answer,'The test failed.')
        review.assert_called_once()
        self.assertEqual(job['verification']['unsuccessful'],1)
        self.assertNotIn('No output',json.dumps(job['verification']))

    def test_no_phantom_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'fake.pdf'
            with self.assertRaises(ValueError):orchestrator.verify_files([p])
            p.write_text('invalid')
            with self.assertRaises(ValueError):orchestrator.verify_files([p])

    def test_cast_and_intent(self):
        def image(rgb):return Image.new('RGB',(90,60),rgb)
        refs=[image((103,104,101)),image((125,108,93))]
        overshot=image((230,132,14))
        self.assertEqual(media_review._palette_check(refs,overshot,2)['status'],'mismatch')
        self.assertIsNone(media_review._palette_check(refs,overshot,0))
        self.assertIsNone(media_review._palette_check(refs,refs[1],2))

    def test_public_plan_wait_and_steer(self):
        job=dict(_desktop=True,_reviewQueries=True)
        results=[]
        thread=threading.Thread(target=lambda:results.extend(research_plan.start(job,['original'],1,4)),daemon=True)
        thread.start()
        for _ in range(100):
            if job.get('searchPlan'):break
            time.sleep(.005)
        self.assertTrue(job['searchPlan']['wait'])
        for q,desktop in [('public',False),('/home/test',True)]:
            with self.assertRaises(ValueError):research_plan.api(job,dict(version=2,queries=[q],_desktop=desktop))
        research_plan.api(job,dict(version=2,queries=['new angles'],_desktop=True))
        thread.join(1)
        self.assertEqual(results,['new angles'])
        research_plan.api(job,dict(version=3,queries=['more data'],_desktop=True))
        self.assertEqual(research_plan.advance(job),['more data'])
        with self.assertRaises(ValueError):research_plan.api(job,dict(version=3,queries=['more data'],_desktop=True))

    def test_evidence_quotes(self):
        rows=[dict(kind='page',url='https://'+host,text=text) for host,text in
              [('example.org','Listed as bronze'),('example.net','Listed as steel')]]
        job={'web':{}}
        quote=json.dumps(dict(quotes=[dict(page=i,text=row['text']) for i,row in enumerate(rows,1)]))
        with patch.object(research_plan.online_research,'_local',side_effect=[quote.replace('steel','glass'),quote]):
            research_plan.conflicts(rows,job)
            self.assertNotIn('conflict',job['web'])
            research_plan.conflicts(rows,job)
            self.assertEqual(len(job['web']['conflict']),2)
