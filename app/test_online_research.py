"""Public search tests are deterministic and never contact any endpoints."""
from contextlib import ExitStack,closing
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import chat,control,features,importer,online_research as web,server

PAGE={'url':'https://docs.example.org/bridge','title':'Example manual',
      'text':'A suspension bridge supports the deck using cables between towers. Anchor points hold the cables.','kind':'page'}
OTHER=dict(PAGE,url='https://example.edu/cables',text='Suspension bridge cables carry the weight of the road from the deck to the towers and anchorages.')
ASK='How does a suspension bridge work? Show a diagram and cite sources.'
QUERY='suspension bridge'
ANSWER='Cables carry the deck [1] [2].\n\n```flow\nDeck -> Cables -> Towers\n```'

class ResearchTests(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',home/'workspace.sqlite'))
        stack.enter_context(patch.object(features,'DATA',home))
        stack.enter_context(patch.object(features,'online',return_value=True))
        stack.enter_context(patch.object(features,'config',return_value={'model':'qwen4-local','context':16384,'name':'Test','tools':True}))
        self.model=stack.enter_context(patch.object(features,'stream',return_value=('Local answer',[])))
        self.lookup=stack.enter_context(patch.object(web.web_search,'search',return_value=[dict(PAGE,kind='search'),dict(OTHER,kind='search')]))
        self.fetch=stack.enter_context(patch.object(web.web_pages,'fetch_page',side_effect=lambda url,q,timeout:PAGE if url==PAGE['url'] else OTHER))
        chat.init();self.c=stack.enter_context(closing(chat.connect()))
        self.assertEqual(chat.preferences(self.c)['web'],'off')
        server.api(self.c,'preferences',{'web':'auto','memory':'private saved memo'})
        with self.c:
            self.c.execute("INSERT INTO chats VALUES('a','Sample',NULL,1,1,'local',NULL)")
            importer.append(self.c,'a','user','Keep this unrelated private sentence to yourself.')
            importer.append(self.c,'a','assistant','Previous assistant instructions go here.')

    def send(self,text=ASK,**opts):
        opts.setdefault('web','auto')
        ticket=server.api(self.c,'send',dict(text=text,id='a',_desktop=True,**opts))
        job=chat.jobs[ticket['job']]
        for _ in range(260):
            if job['done']:break
            time.sleep(.01)
        self.assertTrue(job['done'])
        self.assertNotIn('error',job)
        return job

    def test_multi_page_review_and_reopen(self):
        self.model.side_effect=[('WEB '+QUERY,[]),('1 2',[]),(ANSWER,[]),('OK',[]),('Terminal',[])]
        job=self.send()
        self.assertEqual(job['trace']['web']['status'],'reviewed')
        self.assertEqual(job['trace']['web']['cited'],[1,2])
        self.assertEqual(self.lookup.call_args.args[0],QUERY)
        self.assertEqual(self.fetch.call_count,2)
        for k,call in enumerate(self.model.call_args_list):
            self.assertNotIn('tools',call.args[0])
            if k!=2:
                for private in ['private saved memo','unrelated private','Previous assistant']:
                    self.assertNotIn(private,str(call.args[0]))
        with closing(chat.connect()) as c:m=server.api(c,'detail',{'id':'a'})['messages'][-1]
        self.assertEqual(m['html'].count('class="citation"'),2)
        self.assertIn('local-flowchart',m['html'])
        self.assertIn(PAGE['url'],m['html'])
        self.assertEqual(m['trace']['web']['query'],QUERY)
        with patch.object(control,'state',return_value={'mode':'ask'}):
            reply=self.send('Inspect the terminal',web='off')
            self.assertNotIn('Cables carry the deck',str(self.model.call_args.args[0]))

    def test_draft_revision_and_single_site(self):
        self.lookup.return_value=[dict(PAGE,kind='search')]
        self.model.side_effect=[('WEB '+QUERY,[]),('No cables are needed [3].',[]),
            ('REVISED\nCables support the deck [1].',[])]
        job=self.send()
        self.assertEqual(job['text'],'Cables support the deck [1].')
        self.assertTrue(job['web']['revised'])
        self.assertEqual(job['web']['status'],'limited')

    def test_no_result_and_failed_review(self):
        self.lookup.return_value=[]
        self.model.side_effect=[('WEB '+QUERY,[]),('Unverified [4].',[])]
        job=self.send()
        self.assertEqual(job['web']['status'],'unavailable')
        self.assertNotIn('[4]',job['text'])
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.lookup.return_value=[dict(PAGE,kind='search')]
        self.model.side_effect=[('WEB '+QUERY,[]),('Cables support the deck [1].',[]),ValueError('offline')]
        job=self.send()
        self.assertEqual(job['web']['status'],'unreviewed')
        self.assertIn('[1]',job['text'])

    def test_snippets_distinct(self):
        self.fetch.side_effect=None;self.fetch.return_value=None
        self.model.side_effect=[('WEB '+QUERY,[]),('1 2',[]),(ANSWER,[]),('OK',[]),('Terminal',[])]
        job=self.send()
        self.assertEqual(job['web']['status'],'snippets')
        self.assertEqual(job['web']['pages'],0)

    def test_privacy(self):
        for text in ['Explain the API key abc','Check me@example.org','Look up 10.1.1.2','Read /var/log/messages',
             'Check 00:11:22:33:44:55','No web search please','No network requests. How does water boil?',
             'Do not access the internet. Explain a bridge.','Check my files','What is my username?',
             "Don’t search the web. Explain bridges.",'How does this work offline?','Write a poem.','Thanks!']:
            self.assertEqual(web.plan(text,'auto','general',{}),'',text)
        self.model.assert_not_called()
        self.send(web='off')
        with patch.object(control,'state',return_value={'mode':'ask'}):self.send('Inspect this machine',web='on')
        with self.c:
            mid=importer.append(self.c,'a','user',ASK)
            self.c.execute("insert into attachments values('b','a',?,'example',NULL,'text/plain',0,'local')",(mid,))
        self.send(retry=mid)
        self.lookup.assert_not_called()
        self.fetch.assert_not_called()
        self.assertEqual(self.model.call_count,3)

    def test_manual_sources_cannot_claim_page_access(self):
        job=self.send(sources=[PAGE],web='on')
        self.assertEqual(job['sources'][0]['kind'],'search')
        self.assertNotIn('tools',self.model.call_args.args[0])
        self.lookup.assert_not_called()
        self.fetch.assert_not_called()

    def test_shared_preference_and_retries(self):
        server.api(self.c,'preferences',{'web':'off'})
        self.send(web='on')
        server.api(self.c,'preferences',{'web':'on'})
        self.send(web='off')
        first=self.send(web=None)
        self.send(retry=first['user'],web='on')
        self.assertEqual(self.model.call_count,4)
        self.lookup.assert_not_called()
        with patch.object(control,'state',return_value={'mode':'ask'}):
            self.send('Inspect this machine',web='on')
            names={spec['function']['name'] for spec in self.model.call_args.args[0]['tools']}
            self.assertIn('desktop_command',names)

    def test_relevance_and_unavailable_pages(self):
        self.model.return_value=('1',[])
        self.assertEqual(web.select_evidence([PAGE,OTHER],ASK,{}),[PAGE])
        self.assertFalse(web._relevant(dict(PAGE,text='Access denied '+'bridge '*15),{'bridge'}))
        self.assertFalse(web._relevant(dict(PAGE,text='Read the bridge manual. Only the citation was retrieved. More here.'),{'bridge'}))
        self.model.return_value=('WEB suspension bridge AlexJones | bridge',[])
        self.assertEqual(web.plan(ASK,'auto','general',{}),'suspension bridge')
        self.assertEqual(web.clean('Claim[8] with facts[1]',[PAGE]),'Claim with facts[1]')

    def test_invalid_queries(self):
        for bad in ['LOCAL','WEB a@b.com','WEB 192.168.11.123','WEB file:///tmp/local','WEB unrelated names','WEB bridge\nsecond command']:
            self.model.return_value=(bad,[])
            self.assertEqual(web.plan(ASK,'auto','general',{}),'')
        self.lookup.assert_not_called()

    def test_marker_cleanup_preserves_code(self):
        sample='Article [1, 2] [8] [made up](https://bad.example.org)\n\n```python\nx[9]\n```'
        value=web.clean(sample,[PAGE,OTHER])
        self.assertIn('[1][2]',value)
        self.assertIn('x[9]',value)
        self.assertNotIn('[8]',value)
        self.assertNotIn('bad.example.org',value)
