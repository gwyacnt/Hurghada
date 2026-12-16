"""Regression tests for local privacy, conversation continuity, and queued tool use."""
import unittest, tempfile, contextlib, time, json, os
from pathlib import Path
from unittest.mock import patch
import chat, importer, features as f, server

class Stream:
    status_code=200
    def __init__(self,*chunks): self.chunks=chunks
    def __enter__(self):return self
    def __exit__(self,*_):pass
    def iter_lines(self,**_):return iter(self.chunks)
def line(content,finish=None):
    return b'data: '+json.dumps({'choices':[{'delta':{'content':content},'finish_reason':finish}]}).encode()

class Case(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.temp=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',self.temp/'local.sqlite'))
        stack.enter_context(patch.object(f,'DATA',self.temp))
        stack.enter_context(patch.object(f,'config',return_value={'name':'Fixture','model':'fake','context':8192,'tools':True,'vision':False}))
        chat.init();self.c=stack.enter_context(contextlib.closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO projects VALUES('p','Example','Keep the response short.','local')")
            self.c.execute("INSERT INTO chats VALUES('a','Sample','p',1,1,'local',NULL)")
            self.mid=importer.append(self.c,'a','user','This is a test.')
    def test_long_branch(self):
        with self.c:
            old=importer.append(self.c,'a','assistant','The Cedarfield label is AMBER-840.',self.mid)
            importer.append(self.c,'a','assistant','Cedarfield sibling must never appear',self.mid)
            target=old
            for i in range(16):
                target=importer.append(self.c,'a','user' if i%2==0 else 'assistant','recent discussion '*150,target)
            mid=importer.append(self.c,'a','user','Remind me of the Cedarfield label.',target)
        job={}
        body,_,_=chat.build_context(self.c,'a',mid,{},job)
        self.assertTrue(job['recall'] and job['windowed'])
        encoded=json.dumps(body['messages'])
        self.assertIn('AMBER-840',encoded)
        self.assertNotIn('sibling',encoded)
        self.assertLess(len(encoded),17000)
        with patch.object(chat.control,'state',return_value={'mode':'full'}):
            secure,_,_=chat.build_context(self.c,'a',mid,{'_desktop':True},{})
            self.assertNotIn('AMBER-840',json.dumps(secure['messages']))

    def test_engine_listener_owner(self):
        import io
        for user,expect in [(os.getuid(),True),(os.getuid()+1,False)]:
            row=f'0: 0100007F:494E 00000000:0000 0A 0 0 0 {user} 0 0'
            with patch('builtins.open',return_value=io.StringIO(row)):
                self.assertEqual(f.own_engine_port(),expect)
        with patch.object(f,'own_engine_port',return_value=False):
            self.assertFalse(f.online())

    def test_reference_warning(self):
        items=[{'role':'user','content':'Ticket IR-8135.'},{'role':'assistant','content':'example KJ-812'}]
        self.assertEqual(chat.reference_checks(items,'Use IR-81.'),[['IR-81','IR-8135']])
        self.assertEqual(chat.reference_checks(items,'Use IR-8135 and KJ-8.'),[])
        items.append({'role':'user','content':[{'type':'text','text':'IR-8100'}]})
        self.assertEqual(chat.reference_checks(items,'Use IR-81.'),[])
        self.assertEqual(chat.reference_checks(items,'Use IR-810.'),[['IR-810','IR-8100']])
    def test_usage_across_tools(self):
        job={}
        info=b'data: {"choices":[],"usage":{"prompt_tokens":42,"completion_tokens":9}}'
        with patch.object(f,'engine_request',return_value=Stream(line('text','stop'),info,b'data: [DONE]')) as engine:
            f.stream({'stream':True},job);f.stream({'stream':True},job)
            self.assertTrue(engine.call_args.args[-1]['stream_options']['include_usage'])
        self.assertEqual(job['usage'],{'input':84,'output':18,'requests':2})
    def test_reasoning_settings(self):
        config={'model':'qwen4-35b','tools':True,'context':16384,'extra_body':{'chat_template_kwargs':{'enable_thinking':False}}}
        with patch.object(f,'config',return_value=config):
            for level in ['low','high','off']:
                server.choice(self.c,{'effort':level})
                body,*_=chat.build_context(self.c,'a',self.mid,{},{})
                if level=='off':
                    self.assertFalse(body['chat_template_kwargs']['enable_thinking'])
                    self.assertNotIn('reasoning_effort',body)
                else:
                    self.assertEqual(body['reasoning_effort'],level)
                    self.assertNotIn('chat_template_kwargs',body)
                    self.assertEqual(body['max_tokens'],8192)
                    self.assertEqual(body['reasoning_budget_tokens'],3072 if level=='low' else 4096)
            self.assertEqual(server.choice(self.c,{'effort':'invalid'})['effort'],'off')
        self.assertNotIn('reasoning_effort',chat.build_context(self.c,'a',self.mid,{},{})[0])
    def test_limit(self):
        job={}
        with patch.object(f,'engine_request',return_value=Stream(line('text'),line('', 'length'),b'data: [DONE]')):
            self.assertEqual(f.stream({},job),('text',[]))
        self.assertTrue(job['truncated'])
    def test_eof(self):
        with patch.object(f,'engine_request',return_value=Stream(line('partial'))):
            with self.assertRaisesRegex(ValueError,'closed'):f.stream({},{})
    def test_notes_and_project(self):
        server.choice(self.c,{'memory':'Keep a unit test note.'})
        body,files,project=chat.build_context(self.c,'a',self.mid,{'tools':False},{})
        self.assertEqual(project,'p')
        self.assertNotIn('tools',body)
        self.assertIn('unit test note',body['messages'][0]['content'])
        self.assertIn('Keep the response short.',body['messages'][0]['content'])
    def test_inferred_match_is_not_added(self):
        folder=self.temp/'uploads';folder.mkdir()
        (folder/'report').write_text('must not appear')
        with self.c:self.c.execute("INSERT INTO attachments VALUES('fake','a',?,'report.txt',?,'text/plain',10,'codex-name-match')",(self.mid,str(folder/'report')))
        body,files,pid=chat.build_context(self.c,'a',self.mid,{},{})
        self.assertFalse(files)
        self.assertNotIn('must not appear',json.dumps(body))
    def test_retry_respects_original_sources(self):
        with self.c:self.c.execute('INSERT INTO traces VALUES(?,?)',(self.mid,json.dumps({'sources':'original excerpt'})))
        d={'id':'a','retry':self.mid,'sources':'unrelated draft excerpt','picture':True}
        with patch.object(f,'online',return_value=True),patch.object(f,'stream',return_value=('Answer',[])) as st:
            ticket=chat.begin(self.c,d)
            job=chat.jobs[ticket['job']]
            for _ in range(100):
                if job['done']:break
                time.sleep(.02)
            self.assertTrue(job['done']);self.assertNotIn('error',job)
            sent=json.dumps(st.call_args.args[0])
            self.assertIn('original excerpt',sent)
            self.assertNotIn('unrelated draft',sent)
    def test_invalid_activation(self):
        with self.assertRaises(ValueError):server.api(self.c,'schedule',{'enabled':'false','id':'none'})
    def test_file_boundaries(self):
        folder=self.temp/'uploads';folder.mkdir()
        private=self.temp/'web.key';private.write_text('fixture')
        (folder/'link').symlink_to(private)
        for p in (private,folder/'link'):
            with self.assertRaises(ValueError):f.allowed_file(p)
    def test_markdown_is_inert(self):
        text='<script>alert(1)</script> ![demo](https://example.com/image.jpg) [test](javascript:void(0))'
        html=server.MD.render(text)
        for fragment in ('<script>','<img','href="javascript:'):self.assertNotIn(fragment,html)
if __name__=='__main__':unittest.main()
