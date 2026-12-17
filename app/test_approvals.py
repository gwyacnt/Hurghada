"""Authenticated review tests using synthetic jobs, in-memory HTTP and no host commands."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from PIL import Image

import approvals
import chat
import control
import features as f
import importer
import local_references
import mobile
from test_video_api import request, server


class InlineReview(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = self.home/'data'
        (data/'uploads').mkdir(parents=True)
        self.enterContext(patch.multiple(f, DATA=data, ROOT=self.home, GENERATED=data/'generated'))
        self.enterContext(patch.multiple(chat, DB=data/'test.sqlite', jobs={}, lock=threading.Lock()))
        self.enterContext(patch.multiple(control, REVISION=7, _DRAFTS={}))
        self.enterContext(patch.object(approvals, '_manual', {}))
        self.enterContext(patch.object(server, 'SESSION', 'desktop-fixture'))
        self.enterContext(patch.multiple(mobile, SESSIONS={}, IDLE=Mock(armed=False)))
        self.enterContext(patch.object(control, 'confirm', side_effect=AssertionError('unexpected native dialog')))
        self.shell = self.enterContext(patch.object(control, 'run_regular', return_value='Done'))
        self.admin = self.enterContext(patch.object(control, 'run_admin', return_value='Admin'))
        self.screen = self.enterContext(patch.object(control, 'screenshot', return_value='preview'))
        chat.init()
        self.db = self.enterContext(closing(chat.connect()))
        self.image = self.home/'fixture.png'
        Image.new('RGB', (12, 12), 'red').save(self.image)
        with self.db:
            self.db.execute("INSERT INTO desktop_default VALUES(1,'ask')")
            self.db.execute("INSERT INTO chats VALUES('chat','Fixture',NULL,1,1,'local',NULL)")
            mid = importer.append(self.db, 'chat', 'user', 'Edit ' + str(self.image))
        self.job = chat.jobs['j'] = dict(id='j', chat='chat', user=mid, _desktop=True, done=False)
        self.pool = self.enterContext(ThreadPoolExecutor(max_workers=1))
        self.addCleanup(self.job.update, cancel=True)

    def api(self, key, **params):
        return server.api(self.db, key, {'_desktop':True, **params})

    def submit(self, name='desktop_command', **args):
        def work():
            with closing(chat.connect()) as c:
                ticket = control.state(c, 'chat')['mode'], control.revision()
                return control.run(c, 'chat', name, args, ticket=ticket, job=self.job)
        return self.pool.submit(work)

    def card(self, key='j'):
        until = time.monotonic() + 2
        while time.monotonic() < until:
            row = self.api('job', id=key)
            if row.get('permission'):
                return row['permission']
            if row.get('done'):
                break
            time.sleep(.005)
        self.fail('Missing inline review')

    def test_command_is_exact_one_use_and_desktop_only(self):
        cmd = "printf '%s' private_fixture"
        future = self.submit(command=cmd)
        card = self.card()
        self.assertEqual(card['command'], cmd)
        self.assertEqual(self.api('job', id='j')['command'], cmd)
        self.shell.assert_not_called()
        payload = dict(id='j', token=card['token'], allow=True)
        for override in ({'id':'other'}, {'token':'stale'}, {'token':[]}, {'allow':1},
                         {'allow':'yes'}, {'_desktop':False}, {'_desktop':1}):
            with self.assertRaises(ValueError):
                self.api('permission', **{**payload, **override})
        self.assertEqual(card, self.card())
        # Exercise the real phone handler. A forged _desktop marker is ignored.
        phone = mobile.handler(server.Handler, dict(url='https://phone.example', token='fixture'), testing=True)
        status, headers, _ = request('/mobile/session', handler=phone, method='POST', body={},
                                     headers=['Authorization: Bearer fixture'])
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie'].split(';')[0]
        def post(handler, cookie, route, body):
            return request('/api/'+route, handler=handler, cookie=cookie, method='POST',
                           headers=['X-Local-AI: desktop', 'Origin: '+handler.expected_origin], body=body)
        status, _, data = post(phone, cookie, 'job', {'id':'j', '_desktop':True})
        self.assertEqual(status, 200)
        self.assertNotIn('private_fixture', data.decode())
        self.assertNotIn(card['token'], data.decode())
        self.assertEqual(post(phone, cookie, 'permission', dict(payload, _desktop=True))[0], 403)
        self.assertEqual(post(server.Handler, '', 'permission', payload)[0], 403)
        self.shell.assert_not_called()
        self.assertEqual(post(server.Handler, 'localai_session=desktop-fixture', 'permission', payload)[0], 200)
        with self.assertRaises(ValueError):
            self.api('permission', **payload)
        self.assertEqual(future.result(2), ('Done', None))
        self.shell.assert_called_once_with(cmd)
        self.assertNotIn('private_fixture', repr(self.job))
        self.assertNotIn(card['token'], repr(self.job))

    def test_python_and_admin_show_exact_input_and_require_independent_consent(self):
        future = self.submit('desktop_python', code='print(22)')
        card = self.card()
        self.assertIn('print(22)', card['command'])
        self.api('permission', id='j', token=card['token'], allow=True)
        self.assertEqual(future.result(2), ('Done', None))
        self.shell.assert_called_once_with(card['command'])
        future = self.submit(command='example', admin=True)
        admin = self.card()
        self.assertIn('administrator', admin['title'].lower())
        with self.assertRaises(ValueError):
            self.api('permission', id='j', token=card['token'], allow=True)
        self.api('permission', id='j', token=admin['token'], allow=False)
        self.assertIn('declined', future.result(2)[0])
        self.admin.assert_not_called()

    def test_screen_and_image_import_wait_for_approval(self):
        future = self.submit('desktop_view')
        card = self.card()
        self.assertNotIn('command', card)
        self.screen.assert_not_called()
        self.api('permission', id='j', token=card['token'], allow=True)
        self.assertEqual(future.result(2)[1], 'preview')
        self.screen.assert_called_once()
        def copy():
            with closing(chat.connect()) as c:
                return local_references.import_images(c, 'chat', self.job['user'],
                    dict(_desktop=True, _accessRevision=control.revision()), [self.image], self.job)
        future = self.pool.submit(copy)
        card = self.card()
        self.assertIn(str(self.image), card['description'])
        self.assertNotIn(str(self.image), repr(self.api('job', id='j', _desktop=False)))
        self.assertFalse(list((f.DATA/'uploads').iterdir()))
        self.api('permission', id='j', token=card['token'], allow=True)
        [path] = future.result(2)
        self.assertEqual(path.parent, f.DATA/'uploads')

    def test_revocation_while_the_screen_picker_is_open_suppresses_capture(self):
        def revoke():
            control.invalidate()
            return 'private screenshot'
        self.screen.side_effect = revoke
        future = self.submit('desktop_view')
        card = self.card()
        self.api('permission', id='j', token=card['token'], allow=True)
        self.assertEqual(future.result(2), ('Access expired.', None))

    def test_full_shows_live_command_only_during_execution(self):
        with self.db:
            self.db.execute("UPDATE desktop_default SET mode='full'")
        seen = []
        def run(command):
            seen.append(self.api('job', id='j'))
            return 'Done'
        self.shell.side_effect = run
        self.assertEqual(self.submit(command='example').result(2), ('Done', None))
        self.assertEqual(seen[0]['command'], 'example')
        self.assertNotIn('permission', seen[0])
        self.assertNotIn('command', self.api('job', id='j'))

    def test_expiry_revocation_and_cancel_fail_closed(self):
        with patch.object(approvals, 'SECONDS', .01):
            with self.assertRaises(ValueError):
                self.submit(command='one').result(2)
        future = self.submit(command='two')
        card = self.card()
        control.invalidate()
        with self.assertRaises(ValueError):
            self.api('permission', id='j', token=card['token'], allow=True)
        with self.assertRaises(ValueError):
            future.result(2)
        future = self.submit(command='three')
        card = self.card()
        self.assertNotIn('permission', self.api('stop', id='j'))
        with self.assertRaises(ValueError):
            self.api('permission', id='j', token=card['token'], allow=True)
        with self.assertRaises(InterruptedError):
            future.result(2)
        self.shell.assert_not_called()
        self.assertNotIn('_command', self.job)
        self.assertNotIn('_permission', self.job)

    def test_full_access_challenge_bound_to_settings_and_revision(self):
        data = dict(id='chat', mode='full', inlineReview=True)
        card = self.api('desktop', **data)['permission']
        self.assertEqual(self.api('desktop', id='chat')['mode'], 'ask')
        with self.assertRaises(ValueError):
            self.api('desktop', defaultMode='full', inlineReview=True, permissionToken=card['token'], allow=True)
        card = self.api('desktop', **data)['permission']
        control.invalidate()
        with self.assertRaises(ValueError):
            self.api('desktop', **data, permissionToken=card['token'], allow=True)
        card = self.api('desktop', **data)['permission']
        self.assertTrue(self.api('desktop', **data, permissionToken=card['token'], allow=False)['denied'])
        self.assertEqual(self.api('desktop', id='chat')['mode'], 'ask')
        card = self.api('desktop', **data)['permission']
        self.assertEqual(self.api('desktop', **data, permissionToken=card['token'], allow=True)['mode'], 'full')
        with self.assertRaises(ValueError):
            self.api('desktop', **data, permissionToken=card['token'], allow=True)
        self.assertEqual(self.api('desktop')['mode'], 'ask')

    def test_manual_python_challenge_binds_exact_code(self):
        data = dict(id='chat', execution='ask', inlineReview=True, code='print(123)')
        with self.assertRaises(ValueError):
            self.api('python', **data, _desktop=False)
        card = self.api('python', **data)['permission']
        self.assertEqual(card['command'], data['code'])
        with self.assertRaises(ValueError):
            self.api('python', **dict(data, code='print(456)'), permissionToken=card['token'], allow=True)
        self.shell.assert_not_called()
        card = self.api('python', **data)['permission']
        self.assertNotIn(data['code'], repr(approvals._manual))
        self.assertEqual(self.api('python', **data, permissionToken=card['token'], allow=True)['output'], 'Done')
        self.shell.assert_called_once()
        self.assertIn(data['code'], self.shell.call_args.args[0])

    def test_full_draft_challenge_has_no_side_effects_until_granted(self):
        data = dict(draft=True, mode='full', inlineReview=True)
        card = self.api('desktop', **data)['permission']
        self.assertFalse(control._DRAFTS)
        response = self.api('desktop', **data, permissionToken=card['token'], allow=True)
        draft = self.api('desktop', draft=True, desktopDraft=response['desktopDraft'])
        self.assertEqual(draft['mode'], 'full')
        self.assertEqual(self.api('desktop')['mode'], 'ask')
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM chats").fetchone()[0], 1)

    def test_admin_requires_exact_reviewed_bytes_and_os_authentication(self):
        script = self.home/'fixture.sh'
        content = b'fixture'
        digest = hashlib.sha256(content).hexdigest()
        with patch.object(control.subprocess, 'run') as run, patch('builtins.print'), patch(
                'builtins.input', side_effect=AssertionError('unexpected second consent')):
            script.write_bytes(b'changed')
            control.terminal_review(script, digest=digest)
            run.assert_not_called()
            script.write_bytes(content)
            control.terminal_review(script, digest=digest)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][:3], ['/usr/bin/sudo', '-k', '--'])
            self.assertEqual(run.call_args.kwargs['input'], content)

    def test_chat_command_is_not_saved_in_history_or_workflow(self):
        command = 'echo private_command_fixture'
        call = {'id':'fixture', 'type':'function', 'function':{
            'name':'desktop_command', 'arguments':json.dumps({'command':command})}}
        self.enterContext(patch.object(f, 'config', return_value=dict(name='Local', model='fixture', tools=True)))
        self.enterContext(patch.object(f, 'online', return_value=True))
        self.enterContext(patch.object(f, 'stream', side_effect=[('', [call]), ('Complete.', [])]))
        self.enterContext(patch.object(chat.chat_titles, 'suggest', return_value='Fixture'))
        self.enterContext(patch.object(chat, 'prepare_web', return_value=None))
        self.enterContext(patch.object(chat.context_fit, 'fit'))
        ticket = self.api('send', text='Run the test command.', textOnly=True, agents='off',
                          _orchestrate=True, web='off', autoModel=False)
        key = ticket['job']
        job = chat.jobs[key]
        try:
            card = self.card(key)
            self.assertEqual(card['command'], command)
            self.shell.assert_not_called()
            self.api('permission', id=key, token=card['token'], allow=True)
            self.assertTrue(chat.lock.acquire(timeout=3))
            chat.lock.release()
            self.assertNotIn('error', job)
            self.assertEqual(job['text'], 'Complete.')
            self.shell.assert_called_once_with(command)
            trace = self.api('detail', id=ticket['chat'])
            self.assertEqual(trace['messages'][-1]['trace']['tools'], ['desktop_command'])
            for item in (trace, self.api('job', id=key), self.api('job', id=key, _desktop=False)):
                self.assertNotIn('private_command_fixture', json.dumps(item))
                self.assertNotIn(card['token'], json.dumps(item))
        finally:
            job['cancel'] = True
            if chat.lock.acquire(timeout=2):
                chat.lock.release()

    def test_auto_model_toggle_requires_a_bool(self):
        with patch.object(chat, 'begin', return_value={}) as begin:
            for enabled in (False, True):
                self.api('send', text='Hello', autoModel=enabled)
                self.assertIs(begin.call_args.args[1]['autoModel'], enabled)
            for invalid in (0, 1, None, 'true', {}):
                with self.assertRaises(ValueError):
                    self.api('send', text='Hello', autoModel=invalid)


if __name__ == '__main__':
    unittest.main()
