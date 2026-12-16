"""Integration boundaries for explanations, references and interrupted replies."""
import contextlib,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
import answering,chat,features as f,server,importer,technical_refs
from test_workspace import Stream,line

class AnswerTests(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',home/'workspace.sqlite'))
        stack.enter_context(patch.object(f,'DATA',home))
        stack.enter_context(patch.object(f,'config',return_value={'model':'qwen4-local','context':16384,'name':'Fixture','tools':True}))
        stack.enter_context(patch.object(f,'online',return_value=True))
        self.search=stack.enter_context(patch.object(f,'research',side_effect=AssertionError('No automatic searches')))
        chat.init();self.c=stack.enter_context(contextlib.closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO chats VALUES('a','Sample',NULL,1,1,'local',NULL)")
            self.mid=importer.append(self.c,'a','user','How does a Python virtual environment work?')
    def send(self,data,answer):
        with patch.object(f,'stream',return_value=(answer,[])) as model:
            ticket=chat.begin(self.c,dict(id='a',**data))
            j=chat.jobs[ticket['job']]
            for _ in range(150):
                if j['done']:break
                time.sleep(.02)
            self.assertTrue(j['done']);self.assertNotIn('error',j)
            return j,model.call_args.args[0]
    def test_request_budget(self):
        for limit in [None,240,65536]:
            job={}
            options={'max_tokens':limit} if limit else {}
            body,_,_=chat.build_context(self.c,'a',self.mid,options,job)
            self.assertEqual(body['max_tokens'],240 if limit==240 else 8192)
            self.assertEqual(body['reasoning_budget_tokens'],180 if limit==240 else 512)
            self.assertIn('flow',body['messages'][0]['content'])
            self.assertIn('venv',body['messages'][-1]['content'])
            self.assertTrue(job['sources'])
        self.search.assert_not_called()
        self.assertTrue(answering.explanation('Can you explain why only my server needs an adapter?','general'))
        self.assertFalse(answering.explanation('Can you explain it? Return only JSON.','general'))
        self.assertFalse(answering.explanation('Explain this patch','coding'))
    def test_clickable_after_reopen(self):
        j,_=self.send({'retry':self.mid},'Example [1]. Also [5].\n\n```flow\nProject -> Environment -> Installer\n```')
        with contextlib.closing(chat.connect()) as other:
            info=server.api(other,'detail',{'id':'a'})
        last=info['messages'][-1]
        self.assertEqual(last['id'],j['reply'])
        self.assertEqual(last['trace']['sources'][0]['kind'],'offline')
        self.assertEqual(last['html'].count('class="citation"'),1)
        self.assertIn('class="local-flowchart"',last['html'])
        self.assertNotIn('<script>',server.render_answer('```flow\nA -> <script>alert(1)</script>\n```'))
        self.assertIn('<code',server.render_answer('```bash\nA -> B\n```'))
        self.search.assert_not_called()
    def test_search_snapshot_priority_and_retry(self):
        rows=[{'title':'Primary','url':'https://example.com/doc','kind':'offline','text':'A private fixture.'}]
        j,body=self.send({'text':'Explain a virtual environment.','sources':rows,'_desktop':True},'A note [1].')
        self.assertEqual(j['trace']['sources'][0]['kind'],'search')
        self.assertIn('private fixture',body['messages'][-1]['content'])
        j2,body2=self.send({'retry':j['user'],'sources':'ignore draft'},'Second [1]')
        self.assertEqual(j2['trace']['sources'],j['trace']['sources'])
        j3,body3=self.send({'text':'What were those sources?'},'Another [1]')
        self.assertEqual(j3['trace']['sources'],j['trace']['sources'])
        self.assertNotIn('ignore draft',str(body2))
    def test_continue_is_branch_and_tool_free(self):
        refs=technical_refs.select_sources('Python virtual environment')
        with self.c:
            old=importer.append(self.c,'a','assistant','The environment contains a separate')
            self.c.execute("insert into traces values(?,?)",(old,json.dumps({'truncated':True,'sources':refs})))
        j,body=self.send({'continue':old,'_desktop':True,'tools':True,'picture':True,'_resume':'spoof'},'package directory.')
        self.assertNotIn('tools',body)
        self.assertNotIn('spoof',str(body))
        self.assertEqual(j['trace']['continuedFrom'],old)
        self.assertEqual(j['trace']['sources'],refs)
        self.assertEqual(j['user'],self.mid)
        self.assertEqual(j['text'],'The environment contains a separate package directory.')
        self.assertEqual(len(chat.detail(self.c,{'id':'a'})['leaves']),2)
        self.assertEqual(importer.history(self.c,'a',old)[-1]['content'],'The environment contains a separate')
        with self.assertRaises(ValueError):chat.begin(self.c,{'id':'a','continue':j['reply']})
        with self.assertRaises(ValueError):chat.begin(self.c,{'id':'b','continue':old})
    def test_repeat_and_eof(self):
        with self.assertRaises(ValueError):answering.join_continuation('same','same')
        self.assertEqual(answering.join_continuation('Start. The original interruption','The original interruption ends.'),'Start. The original interruption ends.')
        job={}
        with patch.object(f,'engine_request',return_value=Stream(line('cut'),b'data: [DONE]')):
            f.stream({},job)
        self.assertTrue(job['truncated'])
        self.assertTrue(answering.risk_notice('A change to /etc/sudoers.d/config'))
        self.assertFalse(answering.risk_notice('sudo apt install package'))
    def test_address_normalization(self):
        refs=technical_refs.select_sources('Wake on LAN')
        original=[{'role':'user','content':'Ethernet 02-AA-00-CC-04-FF'}]
        address='02:AA:00:CC:04:FF'
        for form in ['02:AA-00-CC-04-FF','02-AA-00-CC-04-FF']:
            reply,notice=answering.check_addresses(original,'wakeonlan '+form,refs)
            self.assertEqual(reply,'wakeonlan '+address)
            self.assertIn('standardized',notice)
        unknown='wakeonlan 02-AA-00-CC-04-FE'
        reply,notice=answering.check_addresses(original,unknown,refs)
        self.assertEqual(reply,unknown)
        self.assertIn('absent',notice)
        self.assertEqual(answering.check_addresses(original,unknown,[]),(unknown,''))
        self.assertEqual(answering.check_addresses(original,'Windows shows 02-AA-00-CC-04-FF',refs),('Windows shows 02-AA-00-CC-04-FF',''))
    def test_address_check_on_sqlite_rows(self):
        with self.c:
            mid=importer.append(self.c,'a','user','How does Wake on LAN work for 02-00-00-01-00-02?')
        j,_=self.send({'retry':mid},'Run wakeonlan 02:00-00-01-00-02 [2].')
        self.assertIn('standardized',j['trace']['addressNotice'])
        self.assertEqual(j['text'],'Run wakeonlan 02:00:00:01:00:02 [2].')
