"""Desktop authorization and host tools, with every external action replaced by a test double."""
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import chat, control, features, importer, server


class HostTests(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        home=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(chat,'DB',home/'workspace.sqlite'))
        stack.enter_context(patch.object(features,'DATA',home))
        stack.enter_context(patch.object(features,'config',return_value={'model':'qwen4-test','context':16384,'name':'Test','tools':True}))
        self.confirm=stack.enter_context(patch.object(control,'confirm',return_value=True))
        self.shell=stack.enter_context(patch.object(control,'run_regular',return_value='OK'))
        self.admin=stack.enter_context(patch.object(control,'run_admin',return_value='admin'))
        self.photo=stack.enter_context(patch.object(control,'screenshot',return_value='photo'))
        chat.init()
        self.c=stack.enter_context(contextlib.closing(chat.connect()))
        with self.c:
            for cid in ('a','b'):
                self.c.execute("INSERT INTO chats VALUES(?,?,NULL,1,1,'local',NULL)",(cid,cid))
            self.mid=importer.append(self.c,'a','user','Inspect this computer.')
    def choose(self,**params):
        return server.api(self.c,'desktop',dict(_desktop=True,**params))
    def action(self,tool='desktop_command',command='id',**kw):
        ticket=kw.pop('ticket',(control.state(self.c,'a')['mode'],control.revision()))
        return control.run(self.c,'a',tool,dict(command=command,**kw),ticket=ticket)[0]
    def offered(self,**args):
        d={'_desktop':True,'tools':True,**args}
        body=chat.build_context(self.c,'a',self.mid,d,{})[0]
        return {t['function']['name'] for t in body.get('tools',[])}

    def test_denial_and_defaults(self):
        self.assertEqual(self.choose()['mode'],'off')
        self.confirm.return_value=False
        for data in ({'mode':'full'},{'defaultMode':'full'},{'mode':'full','id':'a'}):
            with self.assertRaises(ValueError):self.choose(**data)
        self.assertEqual(2,self.c.execute('SELECT count(*) FROM chats').fetchone()[0])
        self.assertEqual(self.choose(id='a')['mode'],'off')
        with self.assertRaises(ValueError):self.action()
        self.shell.assert_not_called()
        self.choose(defaultMode='ask')
        self.assertIn('declined',self.action(admin=True))
        self.admin.assert_not_called()

    def test_persistence_overrides_and_reset(self):
        self.choose(defaultMode='ask')
        self.choose(id='a',mode='full')
        self.assertEqual(self.choose(id='b')['mode'],'ask')
        with contextlib.closing(chat.connect()) as other:
            control.invalidate()
            self.assertEqual(control.state(other,'a')['mode'],'full')
        self.choose(defaultMode='off')
        self.assertEqual(self.choose(id='a')['mode'],'full')
        self.assertEqual(self.choose(id='a',mode='default')['mode'],'off')
        self.choose(defaultMode='full')
        self.assertEqual(self.choose(id='b')['mode'],'full')
        self.assertEqual(self.choose(id='b',mode='off')['mode'],'off')
        self.assertEqual(self.choose(id='a')['mode'],'full')

    def test_full_no_app_review(self):
        self.choose(id='a',mode='full')
        self.confirm.assert_called_once()
        self.confirm.reset_mock()
        self.assertEqual(self.action(),'OK')
        self.assertEqual(self.action('desktop_python',code='print(2+2)'),'OK')
        self.assertIn('print(2+2)',self.shell.call_args.args[0])
        self.assertEqual(self.action(admin=True),'admin')
        self.admin.assert_called_once_with('id',full=True)
        self.action('desktop_view')
        self.confirm.assert_not_called()
        self.photo.assert_called_once()
        for invalid in ('','x'*12001,'bad\x00'):
            with self.assertRaises(ValueError):self.action(command=invalid)

    def test_full_uses_os_authentication(self):
        with tempfile.TemporaryDirectory() as td,patch('builtins.input',side_effect=AssertionError('app prompt')),patch('builtins.print'),patch.object(control.subprocess,'run') as run:
            script=Path(td)/'request.sh';script.write_text('id')
            run.return_value.returncode=0
            control.terminal_review(script,full=True)
            self.assertEqual(run.call_args.args[0][:2],['/usr/bin/sudo','--'])
            self.assertEqual(run.call_args.kwargs['input'],b'id')

    def test_revocation_and_cancel(self):
        self.choose(defaultMode='ask')
        def revoke(*args):
            self.choose(id='a',mode='off')
            return True
        self.confirm.side_effect=revoke
        self.assertIn('expired',self.action())
        self.confirm.side_effect=None
        self.choose(id='a',mode='full')
        old=('full',control.revision())
        self.choose(id='a',mode='ask')
        with self.assertRaises(ValueError):self.action(ticket=old)
        with self.assertRaises(ValueError):
            control.run(self.c,'a','desktop_command',{'command':'id'},ticket=('ask',control.revision()),cancelled=lambda:True)
        self.shell.assert_not_called()

    def test_phone_source_and_tool_boundaries(self):
        self.choose(defaultMode='full')
        direct={'system_info','desktop_command','desktop_python','desktop_view'}
        self.assertTrue(direct<=self.offered())
        self.assertNotIn('python',self.offered())
        self.assertFalse(direct & self.offered(_desktop=False))
        self.assertFalse(direct & self.offered(tools=False))
        self.assertFalse(direct & self.offered(_resume='prior'))
        self.assertFalse(direct & self.offered(sources=[{'url':'https://example.org/doc'}]))
        self.assertNotIn('desktop_command',self.offered(retry=self.mid))
        self.choose(id='a',mode='off')
        server.api(self.c,'preferences',{'defaultMode':'full','mode':'full','_desktop':False})
        self.assertEqual(self.choose(id='a')['mode'],'off')
        with self.assertRaises(ValueError):server.api(self.c,'desktop',{'id':'a','mode':'full','_desktop':False})

    def test_live_readings_not_from_sandbox(self):
        self.choose(defaultMode='ask')
        with self.c:
            mid=importer.append(self.c,'a','user','Show my hardware specifications.')
        job={}
        with patch('host_specs.snapshot',return_value='Synthetic host reading') as info:
            body=chat.build_context(self.c,'a',mid,{'_desktop':True},job)[0]
        info.assert_called_once()
        self.assertIn('Synthetic host reading',body['messages'][-1]['content'])
        self.assertEqual(job['tools'],['system_info'])
        self.confirm.assert_not_called()
        self.assertNotIn('python',[t['function']['name'] for t in body['tools']])

    def test_manual_python_obeys_displayed_mode_and_origin(self):
        self.choose(id='a',mode='full')
        self.confirm.reset_mock()
        data=dict(_desktop=True,id='a',execution='full',code='print(2+2)')
        self.assertEqual(server.api(self.c,'python',data)['output'],'OK')
        self.confirm.assert_not_called()
        with self.assertRaises(ValueError):server.api(self.c,'python',dict(data,_desktop=False))
        self.choose(id='a',mode='ask')
        with self.assertRaises(ValueError):server.api(self.c,'python',data)
        self.confirm.return_value=False
        self.assertIn('declined',server.api(self.c,'python',dict(data,execution='ask'))['output'])
        self.shell.assert_called_once()

    def test_per_chat_delete_does_not_transfer_access(self):
        j=self.choose(mode='full')
        self.assertTrue(j['override'])
        with self.c:self.c.execute('DELETE FROM chats WHERE id=?',(j['id'],))
        self.assertFalse(control.state(self.c,j['id'])['override'])
