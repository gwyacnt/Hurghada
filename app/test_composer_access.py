"""Desktop draft approvals and chat titles, isolated from the real engine and database."""
from contextlib import closing
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import chat
import control
import features
import importer
import server


class ComposerAccessTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(chat, 'DB', Path(folder) / 'fixture.sqlite'))
        self.enterContext(patch.object(chat, 'lock', threading.Lock()))
        self.enterContext(patch.object(chat, 'jobs', {}))
        self.enterContext(patch.object(control, '_DRAFTS', {}))
        self.enterContext(patch.object(control, 'REVISION', 0))
        self.enterContext(patch.object(features, 'online', return_value=True))
        self.confirm = self.enterContext(patch.object(control, 'confirm', return_value=True))
        self.enterContext(patch.object(chat.threading, 'Thread'))  # No inference or desktop tools.
        chat.init()
        self.c = self.enterContext(closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO projects VALUES('p','Example','','local')")

    def access(self, **args):
        return server.api(self.c, 'desktop', {'_desktop': True, 'draft': True, **args})

    def send(self, **args):
        try:
            return server.api(self.c, 'send', {'_desktop': True, 'text': 'First message', **args})['chat']
        finally:
            # The mocked worker normally releases this after the answer.
            if chat.lock.locked():
                chat.lock.release()

    def title(self, cid):
        return self.c.execute('SELECT title FROM chats WHERE id=?', (cid,)).fetchone()[0]

    def empty(self):
        self.assertEqual(self.c.execute('SELECT count(*) FROM chats').fetchone()[0], 0)
        self.assertEqual(self.c.execute('SELECT count(*) FROM desktop_override').fetchone()[0], 0)

    def test_approval_is_transient_then_attached_atomically(self):
        response = self.access(mode='full', project='p')
        token = response['desktopDraft']
        self.assertTrue(token and response['override'])
        self.confirm.assert_called_once()
        self.assertEqual(self.access(desktopDraft=token, project='p')['mode'], 'full')
        self.empty()
        self.assertEqual(self.access()['mode'], 'off')
        self.assertFalse(server.api(self.c, 'list', {})['chats'])
        text = '  Explain\n  this   subject ' + 'in detail ' * 10
        cid = self.send(text=text, desktopDraft=token, project='p')
        self.assertLessEqual(len(self.title(cid)), 74)
        self.assertTrue(self.title(cid).startswith('Explain this subject'))
        self.assertTrue(self.title(cid).endswith(('detail…', 'in…')))
        with closing(chat.connect()) as other:
            self.assertEqual(control.state(other, cid)['mode'], 'full')
            self.assertEqual(other.execute('SELECT project_id FROM chats').fetchone()[0], 'p')
        with self.assertRaises(ValueError):
            self.send(desktopDraft=token, project='p')
        self.assertEqual(self.c.execute('SELECT count(*) FROM chats').fetchone()[0], 1)

    def test_cancelled_confirmation_creates_nothing(self):
        self.confirm.return_value = False
        with self.assertRaises(ValueError):
            self.access(mode='full')
        self.empty()
        self.assertFalse(control._DRAFTS)
        token = self.access(mode='ask')['desktopDraft']
        with self.assertRaises(ValueError):
            self.access(desktopDraft=token, mode='full')
        self.assertEqual(self.access(desktopDraft=token)['mode'], 'ask')

    def test_invalid_entitlements_mobile_and_wrong_project_fail_closed(self):
        token = self.access(mode='ask')['desktopDraft']
        for options in ({'desktopDraft': 'full'}, {'desktopDraft': {'mode': 'full'}},
                        {'desktopDraft': token, 'project': 'p'}, {'desktopDraft': token, 'id': 'existing'},
                        {'desktopDraft': token, '_desktop': False}, {'desktopDraft': token, '_desktop': 1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.send(**options)
        with self.assertRaises(ValueError):
            self.access(_desktop=False, mode='full')
        with self.assertRaises(ValueError):
            chat.begin(self.c, {'_desktop': True, 'text': 'Message', 'desktopDraft': token,
                                '_approvedDraft': {'mode': 'full'}})
        self.empty()
        cid = self.send(_approvedDraft={'mode': 'full'}, mode='full', access='full')
        self.assertEqual(control.state(self.c, cid)['mode'], 'off')
        self.confirm.assert_not_called()

    def test_failed_send_keeps_draft_but_no_chat(self):
        token = self.access(mode='ask')['desktopDraft']
        with self.assertRaises(ValueError):
            self.send(desktopDraft=token, files=[{'kind': 'invalid'}])
        self.empty()
        cid = self.send(desktopDraft=token)
        self.assertEqual(control.state(self.c, cid)['mode'], 'ask')

    def test_reset_close_and_default_are_independent(self):
        token = self.access(mode='off')['desktopDraft']
        self.access(desktopDraft=token, defaultMode='ask')
        self.assertEqual(self.access()['mode'], 'ask')
        self.assertEqual(self.access(desktopDraft=token)['mode'], 'off')
        reset = self.access(desktopDraft=token, mode='default')
        self.assertFalse(reset['desktopDraft'])
        self.assertEqual(reset['mode'], 'ask')
        with self.assertRaises(ValueError):
            self.send(desktopDraft=token)
        token = self.access(mode='full')['desktopDraft']
        control.clear_drafts()
        with self.assertRaises(ValueError):
            self.send(desktopDraft=token)
        self.empty()

    def test_manual_python_uses_the_same_approved_draft(self):
        token = self.access(mode='ask')['desktopDraft']
        request = dict(_desktop=True, desktopDraft=token, execution='ask', code='print(2+2)')
        with patch.object(control, 'run_regular', return_value='4') as run:
            self.assertEqual(server.api(self.c, 'python', request)['output'], '4')
            run.assert_called_once()
            self.confirm.assert_called_once()
            for params in ({'execution': 'full'}, {'_desktop': False}, {'desktopDraft': 'unknown'}):
                with self.assertRaises(ValueError):
                    server.api(self.c, 'python', {**request, **params})
            run.assert_called_once()
        self.empty()

    def test_legacy_empty_local_chat_gets_one_real_title(self):
        for i, placeholder in enumerate(('', 'New chat', 'Desktop session')):
            cid = str(i)
            with self.c:
                self.c.execute("INSERT INTO chats VALUES(?,?,NULL,1,1,'local',NULL)", (cid, placeholder))
                self.c.execute("INSERT INTO desktop_override VALUES(?,'ask')", (cid,))
            self.send(id=cid, text='A short\n  first message')
            self.send(id=cid, text='Different follow-up')
            self.assertEqual(self.title(cid), 'A short first message')
            self.assertEqual(control.state(self.c, cid)['mode'], 'ask')

    def test_preserve_manual_imported_and_populated_titles(self):
        for cid, title, source in [('a', 'User title', 'local'), ('b', 'Desktop session', 'chatgpt'),
                                   ('c', 'New chat', 'local')]:
            with self.c:
                self.c.execute("INSERT INTO chats VALUES(?,?,NULL,1,1,?,NULL)", (cid, title, source))
                if cid == 'c':
                    importer.append(self.c, cid, 'user', 'An existing message')
            self.send(id=cid)
            self.assertEqual(self.title(cid), title)


if __name__ == '__main__':
    unittest.main()
