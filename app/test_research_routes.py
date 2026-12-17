"""Model-directed research boundaries with fake providers and isolated chats."""
from contextlib import ExitStack, closing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import chat
import importer
import research_context
import json
import control
import features
import inquiry
import online_research
import server


class TestRoutes(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',home/'local.sqlite'))
        stack.enter_context(patch.object(features,'DATA',home))
        stack.enter_context(patch.object(features,'config',return_value={'model':'fixture','name':'Fixture','tools':True}))
        stack.enter_context(patch.object(features,'online',return_value=True))
        stack.enter_context(patch.object(chat.chat_titles,'suggest',return_value='Example research'))
        self.model=stack.enter_context(patch.object(features,'stream',return_value=('Fixture reply',[])))
        self.lookup=stack.enter_context(patch.object(inquiry,'investigate'))
        self.pc=stack.enter_context(patch.object(control,'run',return_value=('hardware sample',None)))
        chat.init()
        self.c=stack.enter_context(closing(chat.connect()))
        with self.c:self.c.execute("INSERT INTO desktop_default VALUES(1,'full')")

    def send(self,text,cid=None,**changes):
        request=dict(text=text,id=cid,_desktop=True)
        request.update(changes)
        ticket=server.api(self.c,'send',request)
        job=chat.jobs[ticket['job']]
        for _ in range(250):
            if job['done']:break
            time.sleep(.01)
        self.assertTrue(job['done'])
        self.assertNotIn('error',job)
        return job

    def test_followup_persists_only_on_the_active_branch(self):
        def answer(text,mode,job,previous):
            if not job.get('_clarified'):
                job['web']={'status':'clarification','pending':True,'inspect':True}
                job['_ask']='Which region?'
            else:job['web']={'status':'unavailable','query':'retailers'}
        self.lookup.side_effect=answer
        a=self.send('Inspect this computer and find suitable options online.')
        self.assertTrue(a['trace']['web']['pending'])
        self.assertEqual(a['text'],'Which region?')
        self.assertEqual(a['tools'],['system_info'])
        self.model.assert_not_called()
        with patch.object(inquiry,'continues',return_value=True) as follow:
            b=self.send('Across Europe',a['chat'])
            self.assertEqual(self.lookup.call_args.args[0],'find suitable options online. Across Europe')
            self.assertEqual(b['tools'],['system_info'])
            self.send('Across Europe')
            self.assertEqual(self.lookup.call_args.args[0],'Across Europe')
            follow.assert_called_once()
        with patch.object(inquiry,'continues',return_value=False):
            self.send('Explain time zones',a['chat'],leaf=a['reply'])
            self.assertEqual(self.lookup.call_args.args[0],'Explain time zones')

    def test_web_preference_and_mobile(self):
        query='Check this computer and compare software versions online.'
        self.send(query,web='off')
        self.lookup.assert_not_called()
        self.pc.reset_mock()
        a=self.send(query,_desktop=False)
        self.assertFalse(a.get('systemInfo'))
        self.pc.assert_not_called()
        self.lookup.assert_called_once()
        self.lookup.reset_mock()
        server.api(self.c,'preferences',{'web':'off'})
        self.send(query,web='on')
        self.lookup.assert_not_called()

    def test_general_search_after_inspection(self):
        def read(text,mode,job,previous):
            self.assertEqual(text,'search online for official release notes.')
            job['web']=dict(query='release notes',status='unavailable')
        self.lookup.side_effect=read
        a=self.send('Check this PC and then search online for official release notes.')
        self.lookup.assert_called_once()
        self.assertEqual(a['tools'],['system_info'])
        request=self.model.call_args.args[0]
        self.assertIn('hardware sample',request['messages'][-1]['content'])
        self.assertNotIn('tools',request)

    def test_concept_is_not_local_access(self):
        self.send('Can a file server be hosted on a local machine?')
        self.pc.assert_not_called()
        self.lookup.assert_called_once()

    def test_local_data_never_used_as_query(self):
        for prompt in ('Inspect this computer.', 'No internet. Check this PC and search for prices.',
                       'Read my files and then search online for my passwords.'):
            self.send(prompt)
        self.lookup.assert_not_called()

    def test_unsafe_link_never_exposes_native_tools(self):
        a=self.send('Offline only, look at https://localhost/private/item')
        self.assertEqual(a['web']['status'],'skipped')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.pc.assert_not_called()
        self.lookup.assert_not_called()

    def test_explicit_public_lookup_survives_local_planner_abstention(self):
        self.model.return_value=('LOCAL',[])
        self.assertEqual(online_research.plan('Search online for bridge engineering','on','general',{}),'bridge engineering')
        self.assertEqual(online_research.plan('Search online for my password','on','general',{}),'')


class TestRegenerate(unittest.TestCase):
    setUp=TestRoutes.setUp
    send=TestRoutes.send

    def append(self,role,text,trace,parent=None):
        with self.c:
            mid=importer.append(self.c,'a',role,text,parent)
            self.c.execute('INSERT INTO traces VALUES(?,?)',(mid,json.dumps(trace)))
        return mid

    def branch(self,prompt='Your data is old. Find research written in the past two months.'):
        with self.c:
            self.c.execute("INSERT INTO projects VALUES('p','Secret project','Private instructions','local')")
            self.c.execute("INSERT INTO chats VALUES('a','Sample','p',1,1,'local',NULL)")
        self.append('user','Compare expert studies of coastal erosion through 2031.',{})
        self.prior=self.append('assistant','Old information.',dict(web=dict(query='coastal erosion 2031',pages=10)))
        self.mid=self.append('user',prompt,dict(workflowPlan=dict(steps=['answer'],experts=['research'],language='en')))
        self.ask=self.append('assistant','What topic?',dict(web=dict(status='clarification',pending=True)))
        self.broken=self.append('assistant','Local only.',dict(tools=['find_files']*8),self.mid)

    def retry(self,reply,**opts):
        return self.send('', 'a',retry=self.mid,retryReply=reply,leaf=reply,tools=True,
                         _orchestrate=True,autoModel=False,agents='off',**opts)

    def cached(self,site):
        return self.append('assistant','Cached '+site,dict(
            sources=[dict(url='https://example.org/'+site,title=site,text='Excerpt for '+site,kind='page')],
            web=dict(query=site,pages=1,status='partial')),self.mid)

    def test_regenerate_runs_public_research_after_clarification_or_broken_retry(self):
        self.branch()
        def lookup(text,mode,job,previous):
            job['web']=dict(query=previous,status='unavailable',publicationWindow=job['_publicationWindow'])
        self.lookup.side_effect=lookup
        with patch.object(online_research,'_local',return_value='REFINE'),patch.object(chat.orchestrator,'context') as local:
            for reply in [self.broken,self.ask,self.cached('unrelated')]:
                self.lookup.reset_mock()
                job=self.retry(reply,web='auto')
                self.lookup.assert_called_once()
                self.assertEqual(self.lookup.call_args.args[3],'coastal erosion 2031')
                self.assertIn('past two months',self.lookup.call_args.args[0])
                self.assertEqual(job['user'],self.mid)
                self.assertEqual(job['trace']['web']['publicationWindow'],research_context.publication_window('Studies written in the past two months'))
                self.assertFalse(job.get('sources'))
                self.assertFalse(job['tools'])
                body=self.model.call_args.args[0]
                self.assertNotIn('tools',body)
                self.assertIn('expert studies',body['messages'][-1]['content'])
                for leak in ('Secret project','Private instructions','unrelated','Local only.','What topic?'):
                    self.assertNotIn(leak,str(body))
            local.assert_not_called()
            self.pc.assert_not_called()

    def test_offline_retry_preserves_only_selected_evidence_even_with_legacy_client(self):
        self.branch()
        chosen=self.cached('chosen')
        tip=self.append('user','Keep going',{})
        self.cached('sibling')
        for reply,leaf in [(chosen,chosen),(None,tip)]:
            job=self.send('','a',retry=self.mid,retryReply=reply,leaf=leaf,web='off',tools=True,agents='off')
            self.assertEqual(job['trace']['web']['query'],'chosen')
            self.assertTrue(job['trace']['web']['reused'])
            self.assertEqual([x['title'] for x in job['sources']],['chosen'])
            self.assertNotIn('tools',self.model.call_args.args[0])
        server.api(self.c,'preferences',{'web':'off'})
        job=self.retry(self.broken,web='on')
        self.assertEqual(job['trace']['web']['status'],'disabled')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.assertFalse(job.get('sources'))
        self.lookup.assert_not_called()

    def test_invalid_sibling_cannot_supply_retry_evidence(self):
        self.branch()
        for bad in (self.prior,self.mid,'missing',True):
            with self.assertRaises(ValueError):
                self.retry(bad,web='on')
        self.lookup.assert_not_called()
        self.model.assert_not_called()

    def test_failed_public_retry_cannot_fall_back_to_file_search(self):
        self.branch()
        self.lookup.side_effect=OSError('unavailable')
        with patch.object(online_research,'_local',return_value='REFINE'):
            job=self.retry(self.broken,web='on')
        self.assertEqual(job['web']['status'],'unavailable')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.pc.assert_not_called()

    def test_public_boundary_survives_repeated_retries_and_preference_changes(self):
        self.branch('Research the latest information on water use.')
        with self.c:self.c.execute('DELETE FROM traces WHERE mid=?',(self.mid,))
        previous=self.cached('water')
        self.lookup.side_effect=OSError('unavailable')
        first=self.retry(previous,web='on')
        self.assertEqual(first['trace']['researchRetry'],'public')
        second=self.retry(first['reply'],web='off')
        self.assertEqual(second['trace']['web']['status'],'disabled')
        self.assertNotIn('tools',self.model.call_args.args[0])
        third=self.retry(second['reply'],web='on')
        self.assertEqual(third['trace']['researchRetry'],'public')
        self.assertEqual(self.lookup.call_count,2)
        self.assertNotIn('tools',self.model.call_args.args[0])

    def test_private_steering_cannot_turn_into_a_public_query(self):
        self.branch()
        self.mid=self.append('user','Include the internal sample.',{},self.mid)
        job=self.retry(self.cached('coast'),web='on')
        self.lookup.assert_not_called()
        self.assertEqual(job['trace']['researchRetry'],'saved')
        self.assertTrue(job['trace']['web']['reused'])
        self.assertNotIn('tools',self.model.call_args.args[0])

    def test_sensitive_link_and_offline_retries_never_trigger_a_lookup(self):
        self.branch()
        with patch('link_research.research') as link:
            for msg in ('Read https://example.org/archive', 'Offline only. Find surveys.',
                        'Compare the latest reports with /tmp/notes.txt'):
                self.mid=self.append('user',msg,{},self.prior)
                reply=self.append('assistant','Earlier result',dict(web=dict(query='coastal reports')))
                job=self.retry(reply,web='on')
                self.assertEqual(job['trace']['researchRetry'],'saved')
                self.assertNotIn('tools',self.model.call_args.args[0])
            self.lookup.assert_not_called()
            link.assert_not_called()

    def test_specialist_selection_alone_cannot_grant_network_access(self):
        self.branch('Summarize the available information.')
        reply=self.retry(self.broken,web='on')
        self.assertEqual(reply['trace']['researchRetry'],'saved')
        self.lookup.assert_not_called()
        self.assertNotIn('tools',self.model.call_args.args[0])

    def test_failed_initial_search_is_also_read_only(self):
        self.lookup.side_effect=OSError('unavailable')
        job=self.send('Search the web for expert studies about coastal erosion.',web='on',tools=True)
        self.assertEqual(job['web']['status'],'unavailable')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.pc.assert_not_called()
