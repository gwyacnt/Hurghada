"""Private desktop fixtures. Real offline stdio and WebKit, synthetic HTTPS and models."""
from contextlib import closing
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import approvals
import chat
import control
import extensions as ext
import features
from test_video_api import server
import web_pages


URL = 'https://example.org/items'
PAGE = '''<html><title>A little shop</title><body onload="bad()">
      <script>fetch('https://tracking.example.org')</script>
      <img src="file:///home/hidden" onerror="bad()">
      <details><summary>Prices</summary><p>Blue cotton 12</p></details>
      <a href="/sizes">Sizes</a><a href="javascript:bad()">X</a>
      <a href="https://127.0.0.1/sizes">Internal</a></body></html>'''
CONFIG = {'name': 'Fixture', 'model': 'fixture', 'tools': True}
PREF = {'tools': True, 'web': 'on'}


class Extensions(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = self.home/'data'
        (data/'uploads').mkdir(parents=True)
        self.enterContext(patch.multiple(features, DATA=data, ROOT=self.home, GENERATED=data/'generated'))
        self.enterContext(patch.multiple(chat, DB=data/'test.sqlite', jobs={}, lock=threading.Lock()))
        self.enterContext(patch.multiple(control, REVISION=7, _DRAFTS={}))
        self.enterContext(patch.object(approvals, '_manual', {}))
        chat.init()
        self.c = self.enterContext(closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO desktop_default VALUES(1,'ask')")
            self.c.execute("INSERT INTO chats VALUES('chat','Fixture',NULL,1,1,'local',NULL)")
        self.job = chat.jobs['j'] = dict(id='j', chat='chat', user='fixture', _desktop=True,
                                        _access=('ask', 7), tools=[], done=False)
        self.folder = self.home/'docs'
        self.folder.mkdir()
        (self.folder/'note.txt').write_text('Synthetic fixture')
        self.addCleanup(self.job.update, cancel=True)

    def api(self, **data):
        return server.api(self.c, 'extensions', {'_desktop': True, **data})

    def register(self, script='', enabled=('read_text',)):
        data = dict(action='register', inlineReview=True, name='Demo', script=str(script), folder=str(self.folder))
        first = self.api(**data)['permission']
        self.assertIn(str(self.folder), first['command'])
        profiles = self.api(**data, permissionToken=first['token'], allow=True)['connectors']
        key, profile = next(iter(profiles.items()))
        self.assertEqual(profile['enabled'], [])
        self.api(action='enable', id=key, enabled=list(enabled))
        return key

    def bind(self, text='/mcp Read note.txt', **options):
        return ext.bind(self.c, {'_desktop': True, 'text': text, **options}, self.job, PREF, CONFIG)

    def invoke(self, name, **args):
        return ext.invoke(self.c, self.job, name, args)

    def test_scoped_desktop_permissions(self):
        self.assertFalse(ext.explicit({'text': 'explain /browse'}))
        self.assertFalse(ext.explicit({'text': '/browse https://example.org/', 'voiceTurn': True}))
        self.assertFalse(ext.explicit({'text': '/mcpother'}))
        self.assertTrue(ext.explicit({'text': '\n/BROWSE '}))
        for opts in ({'_desktop': False}, {'_workflow': True}, {'tools': False}, {'files': ['file']},
                     {'retry': 'old'}, {'sources': ['q']}, {'video': True}, {'picture': True}):
            with self.assertRaises(ValueError):
                self.bind(**opts)
        with self.assertRaises(ValueError):
            self.api(action='list', _desktop=False)
        with self.assertRaises(ValueError):
            self.api(action='register', name='Demo', folder=str(self.folder))
        with self.c:
            self.c.execute("UPDATE desktop_default SET mode='off'")
        with patch.object(ext, '_read_script') as read, patch.object(ext, '_workspace') as folder:
            with self.assertRaisesRegex(ValueError, 'desktop access'):
                self.api(action='register', inlineReview=True, name='Demo', folder=str(self.folder))
            read.assert_not_called()
            folder.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'desktop access'):
            self.bind()

    def test_review_binds_server_digest(self):
        script = self.home/'server.py'
        script.write_text('pass')
        data = dict(action='register', inlineReview=True, name='Demo', script=str(script))
        card = self.api(**data)['permission']
        script.write_text('print("different")')
        with patch.object(ext, '_run') as run, self.assertRaises(ValueError):
            self.api(**data, permissionToken=card['token'], allow=True)
        run.assert_not_called()
        self.assertFalse(self.api(action='list')['connectors'])

    def test_real_mcp_selected_tools_only_and_revocation(self):
        key = self.register()
        with self.assertRaises(ValueError):
            self.api(action='enable', id=key, enabled=['desktop_command'])
        tools = self.bind()['tools']
        self.assertEqual(len(tools), 1)
        name = tools[0]['function']['name']
        self.assertEqual(name, 'mcp_' + key + '_read_text')
        with patch.object(approvals, 'ask', return_value=True) as ask:
            self.assertIn('Synthetic fixture', self.invoke(name, path='note.txt'))
            self.assertIn('note.txt', ask.call_args.kwargs['command'])
            self.assertIn('Connector error', self.invoke(name, path='../server.py'))
            self.api(action='remove', id=key)
            with self.assertRaises(ValueError):
                self.invoke(name, path='note.txt')
            self.assertEqual(ask.call_count, 2)
        with self.assertRaises(ValueError):
            self.bind()

    def test_approval_is_always_required_and_rechecked(self):
        key = self.register()
        with self.c:
            self.c.execute("UPDATE desktop_default SET mode='full'")
        self.job['_access'] = ('full', 7)
        name = self.bind()['tools'][0]['function']['name']
        with patch.object(approvals, 'ask', return_value=False), patch.object(ext, '_run') as run:
            self.assertIn('declined', self.invoke(name, path='note.txt'))
            run.assert_not_called()

        def revoke(*args, **kwargs):
            self.api(action='enable', id=key, enabled=[])
            return True

        with patch.object(approvals, 'ask', side_effect=revoke), self.assertRaises(ValueError):
            self.invoke(name, path='note.txt')

    def test_snapshot_ignores_hidden_and_symlinks(self):
        for folder in ('/', '/tmp', '/tmp/../dev/shm', str(self.home/'..')):
            with self.assertRaises(ValueError):
                ext._workspace(folder)
        (self.folder/'.password').write_text('hidden')
        (self.folder/'outside').symlink_to(self.home/'data', target_is_directory=True)
        (self.folder/'link').symlink_to(self.folder/'note.txt')
        os.mkfifo(self.folder/'pipe')
        target = self.home/'snapshot'
        target.mkdir()
        ext._snapshot(self.folder, target)
        self.assertEqual([p.name for p in target.iterdir()], ['note.txt'])

    def test_standalone_server_is_pinned_and_isolated(self):
        script = self.home/'demo.py'
        script.write_text('''import json, os, sys
for packet in sys.stdin:
    call = json.loads(packet)
    if 'id' not in call: continue
    assert "HOME" in os.environ and os.environ["HOME"] == "/tmp"
    assert not os.path.exists("/home") and not os.path.exists("/run")
    import socket
    try:
        socket.socket()
    except PermissionError:
        pass
    else:
        raise AssertionError("Expected seccomp to block socket creation")
    assert not os.access("/workspace/note.txt", os.W_OK)
    response = {"initialize":{"protocolVersion":"2025-03-26","capabilities":{"tools":{}}},
                "tools/list":{"tools":[{"name":"ping","inputSchema":{"type":"object"}}]},
                "tools/call":{"structuredContent":{"ok":True}}}[call["method"]]
    print(json.dumps({"jsonrpc":"2.0","id":call["id"],"result":response}))
''')
        self.register(script, enabled=['ping'])
        name = self.bind()['tools'][0]['function']['name']
        with patch.object(approvals, 'ask', return_value=True):
            self.assertIn('"ok": true', self.invoke(name))
            script.write_text('pass')
            with self.assertRaisesRegex(ValueError, 'connector changed'):
                self.invoke(name)

    def test_browser_rejects_private_or_unapproved_destinations_before_network(self):
        with patch.object(web_pages, '_get') as get, patch.object(approvals, 'ask', return_value=False) as ask:
            for dest in ('file:///tmp/x', 'http://example.org/', 'https://127.0.0.1', 'https://user@example.org',
                         'https://example.org/?token=test', 'https://machine.home/'):
                with self.assertRaises(ValueError):
                    self.bind('/browse ' + dest)
            with self.assertRaises(ValueError):
                self.bind('/browse ' + URL, web='off')
            with self.assertRaises(ValueError):
                self.bind('/browse ' + URL + ' Do not browse')
            ask.assert_not_called()
            with self.assertRaises(ValueError):
                self.bind('/browse ' + URL)
            get.assert_not_called()
            self.assertEqual(ask.call_args.kwargs['command'], URL)

    def test_disabling_web_during_review_prevents_request(self):
        def disable(*args, **kwargs):
            with self.c:
                self.c.execute("INSERT OR REPLACE INTO preferences VALUES('web', ?)", (json.dumps('off'),))
            return True

        with patch.object(web_pages, '_get') as get, patch.object(approvals, 'ask', side_effect=disable):
            with self.assertRaisesRegex(ValueError, 'disabled'):
                self.bind('/browse ' + URL)
            get.assert_not_called()

    def test_browser_redirect_is_reviewed_and_private_redirect_is_blocked(self):
        with patch.object(web_pages, '_get', side_effect=[('https://example.net/', None), ('https://localhost/', None)]) as get, \
                patch.object(approvals, 'ask', return_value=True) as ask, self.assertRaises(ValueError):
            self.bind('/browse ' + URL)
        self.assertEqual([call.kwargs['command'] for call in ask.call_args_list], [URL, 'https://example.net/'])
        self.assertEqual(get.call_count, 2)

    def test_foreign_markup_is_not_loaded(self):
        html, links = ext._inert_document(URL, PAGE)
        self.assertEqual(links, ['https://example.org/sizes'])
        for unsafe in ('<img', '127.0.0.1', 'onload', 'bad()', 'fetch(', '<script', 'href='):
            self.assertNotIn(unsafe, html)

    @unittest.skipUnless(os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY'), 'requires graphical session')
    def test_real_webkit_and_link_navigation(self):
        with patch.object(web_pages, '_get', return_value=('text/html', PAGE)) as get, \
                patch.object(approvals, 'ask', return_value=True) as ask:
            body = self.bind('/browse ' + URL + ' question private text')
            self.assertIn('Blue cotton', str(body))
            self.assertIn('Sizes', str(body))
            self.assertEqual({tool['function']['name'] for tool in body['tools']}, {'browser_find', 'browser_follow'})
            self.assertIn('Blue cotton', self.invoke('browser_find', text='cotton'))
            with self.assertRaises(ValueError):
                self.invoke('browser_follow', link=1, url='https://example.org/user-input')
            with self.assertRaises(ValueError):
                self.invoke('browser_follow', link=999)
            self.invoke('browser_follow', link=1)
            self.assertEqual([call.args[0] for call in get.call_args_list], [URL, 'https://example.org/sizes'])
            self.assertNotIn('private text', str(get.call_args_list))
            self.assertEqual(ask.call_count, 2)
            self.assertEqual(len(self.job['sources']), 2)

    def test_real_chat_approval_and_tool_dispatch(self):
        key = self.register()
        call = {'id': 'fixture', 'type': 'function', 'function': {
            'name': 'mcp_' + key + '_read_text', 'arguments': '{"path":"note.txt"}'}}
        self.enterContext(patch.object(features, 'config', return_value=CONFIG))
        self.enterContext(patch.object(features, 'online', return_value=True))
        self.enterContext(patch.object(chat.chat_titles, 'suggest', return_value='Fixture'))
        self.enterContext(patch.object(chat.predictions, 'suggest', return_value=''))
        self.enterContext(patch.object(chat.context_fit, 'fit'))
        search = self.enterContext(patch.object(chat, 'prepare_web'))
        stream = self.enterContext(patch.object(features, 'stream', side_effect=[('', [call]), ('Complete.', [])]))
        ticket = server.api(self.c, 'send', dict(text='/mcp Read note.txt', _desktop=True, _orchestrate=True,
                                                 web='on', autoModel=False))
        job = chat.jobs[ticket['job']]
        try:
            until = time.monotonic() + 4
            while not job.get('done') and time.monotonic() < until:
                card = approvals.snapshot(job).get('permission')
                if card:
                    self.assertIn('note.txt', card['command'])
                    server.api(self.c, 'permission', dict(_desktop=True, id=ticket['job'], token=card['token'], allow=True))
                    break
                time.sleep(.005)
            self.assertTrue(chat.lock.acquire(timeout=4))
            chat.lock.release()
            self.assertNotIn('error', job)
            search.assert_not_called()
            self.assertEqual(job['trace']['tools'], ['local_connector'])
            self.assertTrue(job['trace']['extensionUsed'])
            self.assertIn('Synthetic fixture', str(stream.call_args.args[0]['messages']))
            self.assertNotIn(str(self.folder), json.dumps(job['trace']))
        finally:
            job['cancel'] = True
            if chat.lock.acquire(timeout=2):
                chat.lock.release()


if __name__ == '__main__':
    unittest.main()
