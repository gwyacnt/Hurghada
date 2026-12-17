"""Model-directed research boundaries with fake providers and isolated chats."""
from contextlib import ExitStack, closing
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import chat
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
