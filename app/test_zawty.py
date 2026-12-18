"""Offline release scenarios, no real workspace or network."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import test_project_memory as base
import chat
import control
import goal_loop
import importer
import inquiry
import orchestrator
import project_index
import research_plan
import research_reader
import workspace


class Project(unittest.TestCase):
    setUp=base.Workspace.setUp
    request=base.Workspace.request

    def test_link_edits_ignore_symlinks_and_forget(self):
        path=self.home/'folder'
        path.mkdir()
        (path/'note.md').write_text('Apricot')
        (path/'outside.md').symlink_to(path/'note.md')
        (path/'.secret.txt').write_text('Never indexed')
        args=dict(action='link',project='one',folder=str(path),_desktop=True)
        for data in [args,dict(args,_desktop=False)]:
            with self.assertRaises(ValueError):workspace.api(self.c,data)
        workspace.api(self.c,args,lambda *a,**kw:True)
        rows=self.request('list')
        self.assertEqual([x['name'] for x in rows],['note.md'])
        self.assertFalse(self.request('list',project='two'))
        (path/'note.md').write_text('Bluebell')
        project_index.sync(self.c,'one')
        self.assertEqual(self.request('read',id=rows[0]['id'])['content'],'Bluebell')
        self.request('forget',id=rows[0]['id'])
        (path/'next.md').write_text('Cardamom')
        project_index.sync(self.c,'one')
        self.assertEqual([r['name'] for r in self.request('list')],['next.md'])
        state=self.request('profile',_desktop=True)
        self.request('unlink',_desktop=True,id=state['roots'][0]['id'])
        self.assertFalse(self.request('list'))
        self.assertTrue((path/'note.md').exists())

    def test_automatic_is_opt_in_verbatim_and_forgettable(self):
        for enabled in (False,True):
            self.request('automatic',_desktop=True,enabled=enabled)
            with patch.object(inquiry,'_object',side_effect=[dict(quote='Fabricated phrase'),dict(quote='Azurite uses bronze.')]):
                for _ in range(2):project_index.learn(self.c,'one',self.other,'Azurite uses bronze.',{})
            rows=self.request('list')
            self.assertEqual(len(rows),int(enabled))
        self.request('forget',id=rows[0]['id'])
        with patch.object(inquiry,'_object',return_value=dict(quote='Azurite uses bronze.')):
            project_index.learn(self.c,'one',self.other,'Azurite uses bronze.',{})
        self.assertEqual(self.request('list'),[])

    def test_checker_gets_current_branch_and_scoped_evidence(self):
        job=dict(_tracked=True,tools=[])
        self.request('note',name='Project decision',text='Azurite uses bronze.')
        with patch.object(inquiry,'_object',return_value={}):
            chat.build_context(self.c,'a',self.new,dict(tools=False),job)
        with patch.object(orchestrator.online_research,'_local',return_value='KEEP') as check:
            orchestrator.review(dict(mode='coding',_auto=True,_orchestrate=True,text='Continue'),job,'Draft',[])
        data=json.loads(check.call_args.args[1])
        self.assertIn('Azurite',str(data['context']['conversation']))
        self.assertIn('bronze',data['context']['sources'])
        self.assertNotIn('Zeolite',str(data))
        self.assertNotIn('confidential',str(data))
        self.assertNotIn('bronze',str(job['verification']))

    def test_related_concepts_and_multiple_hits(self):
        with patch.object(inquiry,'_object',return_value=dict(terms=['bronze'])):
            text,_=workspace.recall(self.c,'one','Which alloy?', 'a',1000,True,dict(_tracked=True))
        self.assertIn('bronze',text)
        with self.c:importer.append(self.c,'a','user','More Azurite',self.new)
        rows=chat.list_chats(self.c,dict(q='azurite'))['chats']
        self.assertEqual(len(next(r for r in rows if r['id']=='a')['matches']),2)

    def test_area_roundtrip_and_revisions(self):
        with self.c:
            new=importer.append(self.c,'a','assistant','Second',self.child)
            for i,mid in enumerate([self.fork,self.new,new]):
                path=self.home/str(i)
                path.write_bytes(b'fixture')
                self.c.execute("INSERT INTO attachments VALUES(?,'a',?,'ref.png',?,'image/png',7,'local')",(str(i),mid,str(path)))
        selected=dict(kind='attachment',id='1',rect=[.1,.2,.3,.4])
        value=dict(files=[selected],picture=True,editSelection=selected)
        self.request('save',key='chat:a:v',value=value)
        self.assertEqual(self.request('restore')['chat:a:v']['editSelection'],selected)
        tree=self.request('revisions',chat='a')
        self.assertEqual({r['id']:r['parent'] for r in tree},{'0':None,'1':None,'2':'0'})

    def test_review_belongs_to_queue_origin_after_window_close(self):
        job=dict(_tracked=True,_desktop=False,_taskDesktop=True,_mixed=True,
                 searchPlan=dict(version=102,wait=True))
        with self.assertRaises(ValueError):
            research_plan.api(job,dict(version=102,queries=['cycle lanes'],_desktop=False))
        research_plan.api(job,dict(version=102,queries=['cycle lanes'],_desktop=True))
        self.assertEqual(job['_revisedQueries'],['cycle lanes'])

    def test_private_file_review_before_public_query(self):
        for local in (True,False):
            job=dict(_tracked=True,_desktop=True)
            data=dict(web='on',mode='research',files=[dict(name='DoNotSend.txt')])
            def approve():
                for _ in range(300):
                    if job.get('searchPlan'):break
                    time.sleep(.005)
                research_plan.api(job,dict(version=102,local=local,queries=['cycle lane measurements'],_desktop=True))
            thread=threading.Thread(target=approve,daemon=True)
            with patch.object(chat,'preferences',return_value={'web':'on'}), \
                 patch.object(research_plan,'suggest',return_value=['draft']), \
                 patch.object(research_reader,'collect_round',return_value=[]) as collect:
                thread.start()
                chat.prepare_web(self.c,'b',self.other,data,job)
                thread.join(2)
                self.assertEqual(collect.call_count,int(not local))
                if not local:
                    self.assertEqual(collect.call_args.args[0],['cycle lane measurements'])
                    self.assertTrue(job['web']['withFiles'])
                else:self.assertNotIn('query',job['web'])


class Results(unittest.TestCase):
    def test_proof_overrules_unsupported_success(self):
        body=dict(messages=[dict(role='system',content='system')],tools=[dict(function=dict(name='desktop_command'))])
        job=dict(_tracked=True)
        data=dict(_orchestrate=True,text='Repair and run the test suite',mode='coding')
        with patch.object(inquiry,'_object',return_value=dict(goals=[dict(proof='tests',label='Test changes')])):
            goal_loop.begin(data,job,body)
        with patch.object(inquiry,'_object',return_value=dict(checks=[dict(status='reviewed',detail='untrusted')])):
            for result,expected in [('Exit 1\n1 failed','failed'),('Exit 0\n1 skipped','unverified'),
                                    ('Exit 0\n2 passed','reviewed')]:
                orchestrator.record(job,'desktop_command',result)
                retry=goal_loop.assess(job,'Success',[],data,body,can_retry=True)
                self.assertEqual(retry,expected!='reviewed')
                self.assertEqual(job['objectives'][0]['status'],expected)
            self.assertNotIn('untrusted',json.dumps(body))
            self.assertEqual(len(job['assessments']),3)

    def test_final_edit_sees_the_same_private_quote_as_the_first_review(self):
        import online_research as web
        job=dict(effort='high',_comparison='Private file value 1234',web=dict(rounds=1))
        with patch.object(web.features,'config',return_value=dict(model='qwen4-test')), \
             patch.object(web.features,'stream',return_value=('KEEP',[])) as run:
            web._final_pass('Compare documents','Answer',job)
            self.assertIn(job['_comparison'],run.call_args.args[0]['messages'][1]['content'])
            self.assertNotIn('1234',json.dumps(job['web']))

    def test_declined_action_not_retried(self):
        job=dict(objectives=[dict(label='inspect',proof='inspection')])
        orchestrator.record(job,'desktop_command','The user declined this action.')
        with patch.object(inquiry,'_object',return_value=dict(checks=[dict(status='failed')])):
            self.assertFalse(goal_loop.assess(job,'No',[],{},dict(messages=[]),can_retry=True))

    def test_python_smoke_checks_only_when_permitted(self):
        fence=chr(96)*3
        text=fence+'python\nassert 2+2==5\n'+fence
        with patch.object(goal_loop.localtools,'run_python',side_effect=RuntimeError('mismatch')) as run:
            self.assertEqual(goal_loop.snippets(text,False),(None,''))
            self.assertEqual(goal_loop.snippets(text,True)[0],'failed')
            run.assert_called_once()
