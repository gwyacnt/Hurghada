"""Shared sidebar state with two SQLite clients, synthetic turns and no inference."""
from base64 import b64decode
from contextlib import closing
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import zipfile

import chat
import features
import importer


class SidebarTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(features, 'DATA', home))
        self.enterContext(patch.object(features, 'GENERATED', home / 'generated'))
        self.uploads = home / 'uploads'
        self.uploads.mkdir()
        features.GENERATED.mkdir()
        self.enterContext(patch.object(chat, '_chat_change', threading.Lock()))
        self.enterContext(patch.object(features, 'config', return_value={'name': 'Fixture'}))
        self.engine = self.enterContext(patch.object(features, 'engine_request',
                                                    side_effect=AssertionError('Unexpected inference')))
        self.enterContext(patch.object(chat, 'DB', home / 'fixture.sqlite'))
        self.enterContext(patch.object(chat, 'jobs', {}))
        self.enterContext(patch.object(chat, 'lock', threading.Lock()))
        # Import with a disposable signing key even when run directly from a clean checkout.
        (home / 'web.key').write_bytes(b'test-only')
        spec = importlib.util.spec_from_file_location('sidebar_server', Path(__file__).with_name('server.py'))
        self.server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.server)
        self.c = self.enterContext(closing(chat.connect()))
        with self.c:
            self.c.execute("INSERT INTO projects VALUES('p','Example','','local')")
            self.c.execute("INSERT INTO chats VALUES('a','Older','p',1,1,'chatgpt',NULL)")
            self.c.execute("INSERT INTO chats VALUES('b','Other',NULL,2,2,'local',NULL)")
            self.c.execute("INSERT INTO chat_flags VALUES('a',0,1)")
            self.user = importer.append(self.c, 'a', 'user', 'Specific keyword')
            self.old = importer.append(self.c, 'a', 'assistant', 'Old reply')
            self.other = importer.append(self.c, 'b', 'user', 'Another prompt')
        chat.init()
        self.phone = self.enterContext(closing(chat.connect()))

    def tearDown(self):
        self.engine.assert_not_called()

    def api(self, key, *, mobile=False, **d):
        return self.server.api(self.phone if mobile else self.c, key, dict(d, _desktop=not mobile))

    def rows(self, **kw):
        return self.api('list', **kw)['chats']

    def run_reply(self, cid='a', *, cancel=False, failure=None):
        job = dict(id=chat.uid(), chat=cid, user=self.user if cid == 'a' else self.other,
                   tools=[], sources=[], done=False, cancel=cancel)
        chat.jobs[job['id']] = job
        self.assertTrue(chat.lock.acquire(False))
        with patch.object(chat, 'prepare_web', return_value='Fixture answer.', side_effect=failure):
            chat.run(job, {'id': cid, 'text': 'Test', 'tools': False})
        self.assertTrue(job['done'])
        if cancel or failure:
            self.assertIn('error', job)
        else:
            self.assertNotIn('error', job)
        return job.get('reply')

    def test_existing_flags_old_history_and_imports_stay_read(self):
        self.assertEqual(self.api('detail', id='a')['pinned'], 1)
        with self.c:
            importer.append(self.c, 'b', 'assistant', 'Imported later')
        chat.init()
        for row in self.rows(mobile=True):
            self.assertIs(row['unread'], False)
            self.assertIsNone(row['unreadReply'])
            self.assertIsNone(row['running'])
        self.assertFalse(self.api('mark_read', id='a', reply=self.old)['marked'])

    def test_pins_are_unique_and_filtered_even_with_many_recent_chats(self):
        with self.c:
            self.c.execute("UPDATE chats SET updated=1 WHERE id='a'")
            self.c.executemany("INSERT INTO chats VALUES(?,?,'p',1,?,'local',NULL)",
                               [(str(i), 'Recent', 10+i) for i in range(250)])
        rows = self.rows()
        self.assertEqual(rows[0]['id'], 'a')
        self.assertEqual(len({r['id'] for r in rows}), len(rows))
        self.assertEqual([r['id'] for r in self.rows(project='p', q='KEYWORD')], ['a'])
        self.assertEqual(self.rows(project='p', q='Other'), [])
        self.assertEqual(len(self.rows(q='recent')), 250)
        before = self.api('sidebar')['revision']
        self.api('edit', mobile=True, id='b', pinned=True)
        self.assertNotEqual(before, self.api('sidebar')['revision'])
        self.assertNotIn('b', [r['id'] for r in self.rows(project='p')])
        self.api('edit', id='a', archived=True)
        chat.init()
        info = self.api('detail', mobile=True, id='a')
        self.assertTrue(info['pinned'] and info['archived'])
        self.assertEqual(self.rows()[-1]['id'], 'a')
        self.api('edit', mobile=True, id='a', pinned=False)
        info = self.api('detail', id='a')
        self.assertFalse(info['pinned'])
        self.assertTrue(info['archived'])
        self.assertEqual((info['title'], info['project_id']), ('Older', 'p'))

    def test_running_status_tracks_jobs_without_inserting_notifications(self):
        initial = self.api('sidebar')
        self.assertIsNone(initial['active'])
        chat.jobs['now'] = dict(id='now', chat='b', done=False, text='Private draft')
        chat.jobs['past'] = dict(id='past', chat='a', done=True)
        current = self.api('sidebar', mobile=True)
        self.assertNotEqual(initial['revision'], current['revision'])
        self.assertEqual(current['active'], 'now')
        self.assertEqual(current['revision'], self.api('list')['revision'])
        self.assertEqual({r['id']: r['running'] for r in self.rows()}, {'a': None, 'b': 'now'})
        self.assertEqual(self.api('detail', id='b')['running'], 'now')
        self.assertNotIn('Private draft', str(current))
        chat.jobs['now']['done'] = True
        self.assertNotEqual(current['revision'], self.api('sidebar')['revision'])
        self.assertFalse(any(r['unread'] or r['running'] for r in self.rows()))

    def test_explicit_read_only_on_matching_reply_across_clients_and_branches(self):
        first = self.run_reply()
        second_chat = self.run_reply('b')
        chat.init()
        listing = self.api('list', mobile=True)
        self.assertEqual({r['id']: r['unreadReply'] for r in listing['chats']}, {'a': first, 'b': second_chat})
        self.assertTrue(all(r['unread'] for r in listing['chats']))
        # Neither background detail reads nor a different branch count as viewing a reply.
        old_branch = self.api('detail', id='a', leaf=self.old)
        self.assertNotIn(first, [m['id'] for m in old_branch['messages']])
        self.assertEqual(old_branch['unreadReply'], first)
        self.assertEqual(self.api('detail', mobile=True, id='a')['unreadReply'], first)
        self.assertEqual(self.api('sidebar')['revision'], listing['revision'])
        newer = self.run_reply()
        revision = self.api('sidebar')['revision']
        self.assertFalse(self.api('mark_read', mobile=True, id='a', reply=first)['marked'])
        self.assertFalse(self.api('mark_read', id='a', reply=second_chat)['marked'])
        self.assertEqual(revision, self.api('sidebar')['revision'])
        self.assertEqual(self.api('detail', id='a')['unreadReply'], newer)
        self.assertEqual(self.api('mark_read', mobile=True, id='a', reply=newer), {'ok': True, 'marked': True})
        self.assertFalse(self.api('mark_read', id='a', reply=newer)['marked'])
        self.assertNotEqual(revision, self.api('sidebar')['revision'])
        self.assertFalse(self.api('detail', id='a')['unread'])
        self.assertTrue(self.api('detail', id='b')['unread'])
        for invalid in ({}, {'id': 'b'}, {'id': 'b', 'reply': []}, {'id': {}, 'reply': second_chat}):
            with self.assertRaises(ValueError):
                self.api('mark_read', **invalid)

    def test_cancel_failure_and_rollback_do_not_create_or_clear_unread(self):
        self.run_reply(cancel=True)
        self.run_reply(failure=ValueError('Fixture failure'))
        self.assertFalse(any(r['unread'] for r in self.rows()))
        reply = self.run_reply()
        self.run_reply(cancel=True)
        self.assertEqual(self.api('detail', id='a')['unreadReply'], reply)
        rev = self.api('sidebar')['revision']
        self.c.execute('DELETE FROM messages WHERE id=?', (reply,))
        self.assertFalse(self.api('detail', id='a')['unread'])
        self.assertTrue(self.api('detail', mobile=True, id='a')['unread'])
        self.c.rollback()
        self.assertEqual(self.api('sidebar')['revision'], rev)
        self.assertTrue(self.api('detail', id='a')['unread'])

    def test_thinking_preference_is_a_strict_shared_boolean(self):
        self.assertNotIn('showThinking', self.api('preferences'))
        for value in (True, False):
            self.api('preferences', showThinking=value)
            for invalid in (0, 1, None, 'false', [], {}):
                self.assertIs(self.api('preferences', mobile=True, showThinking=invalid)['showThinking'], value)
            self.assertIs(self.api('preferences', mobile=True)['showThinking'], value)

    def delete(self, cid, **kw):
        return self.api('delete_chat', id=cid, confirm=True, **kw)

    def attached(self, path, cid='a', mid=None):
        path.write_bytes(b'Private synthetic fixture')
        with self.c:
            chat.add_file(self.c, cid, mid or (self.old if cid == 'a' else self.other), path)
        return path

    def test_delete_demands_confirmation_and_excludes_active_chat(self):
        for invalid in ({}, {'confirm': True}, {'id': 'a'}, {'id': [], 'confirm': True},
                        {'id': 'a', 'confirm': 1}, {'id': 'a', 'confirm': 'true'},
                        {'id': 'a', 'confirm': False}, {'id': 'missing', 'confirm': True}):
            with self.subTest(data=invalid), self.assertRaises(ValueError):
                self.api('delete_chat', **invalid)
        with chat.chat_change(), self.assertRaises(ValueError):
            self.delete('a')
        chat.jobs['run'] = chat.activity.Job(id='run', chat='a', done=False, stage='Preparing')
        with self.assertRaisesRegex(ValueError, 'finish'):
            self.delete('a', mobile=True)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.delete('b'), {'ok': True})
        self.assertEqual(self.api('detail', id='a')['running'], 'run')

    def test_delete_workflow_in_another_process_and_after_exit(self):
        with patch.object(features, 'online', return_value=True), patch.object(chat.threading, 'Thread'):
            ticket = chat.begin(self.c, {'_workflow': True, 'text': 'Scheduled fixture'})
        chat.lock.release()
        chat.jobs.clear()  # The serving process cannot inspect jobs in a separate worker.
        cid = ticket['chat']
        self.assertTrue(self.api('sidebar', watch=cid)['exists'])
        self.assertTrue(self.api('detail', id=cid)['scheduled'])
        self.assertTrue(next(r for r in self.rows() if r['id']==cid)['scheduled'])
        with self.assertRaisesRegex(ValueError, 'finish'):
            self.delete(cid)
        with self.c:
            self.c.execute("UPDATE workflow_active SET pid=-1 WHERE chat_id=?", (cid,))
        self.assertFalse(self.api('detail', id=cid)['scheduled'])
        self.delete(cid)
        self.assertFalse(self.api('sidebar', watch=cid)['exists'])
        self.assertIsNone(self.c.execute("SELECT * FROM workflow_active").fetchone())

    def test_remove_title_cannot_delete_a_chat_after_import(self):
        with self.c:
            self.c.execute("INSERT INTO catalog VALUES('empty','Example','p',1,1)")
            self.c.execute("INSERT INTO project_members VALUES('empty','chatgpt','p')")
        before = self.api('sidebar')['revision']
        with self.assertRaises(ValueError):
            self.api('remove_title', id='empty')
        self.api('remove_title', mobile=True, id='empty', confirm=True)
        self.assertNotEqual(before, self.api('sidebar')['revision'])
        self.assertFalse(self.api('list')['missing'])
        self.assertIsNone(self.c.execute("SELECT * FROM project_members WHERE chat_id='empty'").fetchone())
        with self.assertRaises(ValueError):
            self.api('remove_title', id='a', confirm=True)
        self.assertEqual(self.api('detail', id='a')['leaf'], self.old)

    def test_paired_phone_routes_through_private_https(self):
        import re
        import secrets
        import requests
        import mobile
        java = Path(__file__).parent / 'android/src/org/localai/companion/Loopback.java'
        pattern = re.search(r'path\.matches\("(/api/[^"]+)"', java.read_text()).group(1)
        folder = features.DATA
        conf = {'url': 'https://127.0.0.1:0', 'token': secrets.token_hex(32)}
        mobile.cert(folder, '127.0.0.1')
        handler = mobile.handler(self.server.Handler, conf, True)
        with mobile.SecureServer(('127.0.0.1', 0), handler, folder, True) as httpd, requests.Session() as session:
            host = conf['url'] = 'https://127.0.0.1:' + str(httpd.server_address[1])
            httpd.RequestHandlerClass = mobile.handler(self.server.Handler, conf, True)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            session.verify = str(folder / 'cert.pem')
            session.trust_env = False
            try:
                auth = {'Authorization': 'Bearer ' + conf['token']}
                self.assertTrue(session.post(host+'/mobile/session', headers=auth, json={}, timeout=4).ok)
                js = session.get(host+'/ui.js', timeout=4).text
                def call(endpoint, **data):
                    route = '/api/' + endpoint
                    self.assertRegex(route, '^' + pattern + '$')
                    self.assertIn("'" + endpoint + "'", js)
                    resp = session.post(host+route, headers={'X-Local-AI':'desktop','Origin':host},
                                        json=data, timeout=4)
                    self.assertTrue(resp.ok, endpoint)
                    return resp.json()
                with patch.object(mobile.IDLE, 'touch') as touch:
                    self.assertTrue(call('sidebar', watch='a')['exists'])
                    touch.assert_not_called()
                with self.c:
                    self.c.execute("INSERT INTO chat_unread VALUES('a',?)", (self.old,))
                    self.c.execute("INSERT INTO catalog VALUES('empty','Example','p',1,1)")
                self.assertTrue(call('mark_read', id='a', reply=self.old)['marked'])
                self.assertTrue(call('edit', id='b', pinned=True)['ok'])
                self.assertTrue(call('remove_title', id='empty', confirm=True)['ok'])
                self.assertTrue(call('delete_chat', id='a', confirm=True)['ok'])
                rows = call('list')['chats']
                self.assertEqual([(r['id'],r['pinned']) for r in rows], [('b',1)])
            finally:
                httpd.shutdown()

    def test_authenticated_phone_and_desktop_route_only(self):
        for mobile, cid in ((False, 'a'), (True, 'b')):
            payload = json.dumps({'id': cid, 'confirm': True}).encode()
            request = Mock(path='/api/delete_chat', mobile=mobile, expected_origin='fixture', expected_host='host')
            request.headers = {'Host': 'host', 'Origin': 'fixture', 'X-Local-AI': 'desktop',
                               'Content-Length': str(len(payload))}
            request.authenticated.return_value = False
            self.server.Handler.do_POST(request)
            request.denied.assert_called_once()
            self.assertEqual(self.api('detail', id=cid)['id'], cid)
            request.authenticated.return_value = True
            request.rfile = io.BytesIO(payload)
            self.server.Handler.do_POST(request)
            request.send.assert_called_once_with({'ok': True})
        self.assertFalse(self.rows())

    def test_delete_all_branches_cascades_and_clears_search_and_cached_job(self):
        reply = self.run_reply()
        job = next(iter(chat.jobs))
        other = self.run_reply('b')
        with self.c:
            self.c.execute("INSERT INTO desktop_override VALUES('a','ask')")
            self.c.execute("INSERT INTO project_members VALUES('a','chatgpt','p')")
            self.c.execute("INSERT INTO catalog VALUES('a','Older','p',1,1)")
            self.c.execute("INSERT INTO history_items VALUES('a','item',?,0,0)", (self.user,))
            self.c.execute("INSERT INTO history_aliases VALUES('a','export',?)", (self.old,))
            importer.set_coverage(self.c, 'a', 'chatgpt', 'partial', 1, 2, 0, 0)
        self.assertEqual(len(self.api('detail', id='a')['leaves']), 2)
        rev = self.api('sidebar')['revision']
        self.assertEqual(self.delete('a', mobile=True), {'ok': True})
        self.assertNotEqual(self.api('sidebar')['revision'], rev)
        self.assertFalse(self.rows(q='keyword'))
        self.assertFalse(self.api('list', project='p')['missing'])
        for key, ident in [('job', job), ('detail', 'a'), ('document', reply)]:
            with self.assertRaises(ValueError):
                self.api(key, id=ident)
        self.assertEqual(self.api('detail', id='b')['unreadReply'], other)
        for table in ('messages', 'attachments', 'chat_flags', 'chat_unread', 'desktop_override', 'project_members',
                      'history_items', 'history_aliases', 'history_coverage'):
            self.assertIsNone(self.c.execute(f"SELECT 1 FROM {table} WHERE chat_id='a'").fetchone(), table)
        self.assertIsNone(self.c.execute("SELECT 1 FROM traces WHERE mid=?", (reply,)).fetchone())
        self.assertTrue(self.c.execute("SELECT 1 FROM projects WHERE id='p'").fetchone())
        self.assertFalse(self.c.execute('PRAGMA foreign_key_check').fetchall())

    def test_cleanup_of_private_uploads_generated_files_and_gallery(self):
        directory = features.GENERATED
        assets = [self.attached(path) for path in (
            self.uploads / chat.uid(), self.uploads / ('a'*32),
            self.uploads / ('Photo-' + 'b'*32 + '.jpg'),
            directory / ('Image-' + 'e'*20 + '.png'),
            directory / 'Illustration-55aabbcc.png', directory / 'Report-123456abcdef.docx',
            directory / ('Video-' + 'c'*32 + '.mp4'))]
        poster = assets[-1].with_suffix('.jpg')
        poster.write_bytes(b'poster')
        self.assertEqual(len(self.api('creations')['items']), 4)
        self.delete('a')
        self.assertFalse(self.api('creations')['items'])
        for path in assets + [poster]:
            self.assertFalse(path.exists(), path.name)

    def test_portrait_cleanup_requires_exact_name_and_last_reference(self):
        directory = features.GENERATED
        portrait = self.attached(directory / ('Image-' + 'a'*32 + '.png'))
        lookalikes = [self.attached(directory / ('Image-' + suffix + '.png'))
                      for suffix in ('b'*21, 'c'*31, 'd'*33, 'z'*32)]
        with self.c:
            # A follow-up can reuse a previous result in this chat or another.
            follow = importer.append(self.c, 'a', 'user', 'Refine the lighting')
            chat.add_file(self.c, 'a', follow, portrait)
            chat.add_file(self.c, 'b', self.other, portrait)
        self.delete('a')
        self.assertTrue(portrait.is_file())
        self.delete('b')
        self.assertFalse(portrait.exists())
        for path in lookalikes:
            self.assertTrue(path.is_file(), path.name)

    def imported_png(self, *chat_ids):
        # A fixed one-pixel PNG. Let the actual ZIP importer resolve each distinct
        # attachment and deduplicate its private copy by the SHA-256 of the bytes.
        png = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        originals = features.DATA / 'originals'
        originals.mkdir()
        original = originals / 'pixel.png'
        original.write_bytes(png)
        archive = originals / 'chat-export.zip'
        chats = []
        with zipfile.ZipFile(archive, 'w') as z:
            for i, cid in enumerate(chat_ids):
                ref = f'file-{i}'
                z.write(original, f'assets/{ref}-pixel.png')
                chats.append({'id': cid, 'title': 'Archive fixture', 'messages': [
                    {'id': 'first', 'role': 'user', 'content': 'Fixture image',
                     'metadata': {'attachments': [{'id': ref, 'name': 'pixel.png'}]}}]})
            z.writestr('conversations.json', json.dumps(chats))
        archive_bytes = archive.read_bytes()
        self.addCleanup(lambda: self.assertEqual(original.read_bytes(), png))
        self.addCleanup(lambda: self.assertEqual(archive.read_bytes(), archive_bytes))
        self.assertEqual(importer.import_export(self.c, archive)['imported'], len(chat_ids))
        saved = features.DATA / 'imported' / hashlib.sha256(png).hexdigest()
        self.assertEqual(saved.read_bytes(), png)
        rows = self.c.execute("SELECT chat_id,path,mime FROM attachments WHERE source='chatgpt'").fetchall()
        self.assertCountEqual([tuple(r) for r in rows], [(cid, str(saved), 'image/png') for cid in chat_ids])
        return saved

    def test_imported_png_removed_after_its_last_reference_only(self):
        saved = self.imported_png('export-first', 'export-second')
        self.delete('export-first', mobile=True)
        self.assertEqual(hashlib.sha256(saved.read_bytes()).hexdigest(), saved.name)
        self.assertTrue(self.api('detail', id='export-second')['messages'][0]['attachments'][0]['available'])
        self.delete('export-second')
        self.assertFalse(saved.exists())

    def test_mismatched_hash_is_preserved_even_if_file_size_is_unchanged(self):
        saved = self.imported_png('export-chat')
        image = saved.read_bytes()
        replacement = image[:-1] + bytes([image[-1] ^ 1])
        saved.write_bytes(replacement)
        self.delete('export-chat')
        chat.init()
        self.assertEqual(saved.read_bytes(), replacement)

    def test_library_alias_without_extension_preserves_video_poster(self):
        clip = self.attached(features.GENERATED / ('Video-' + 'd'*32 + '.mp4'))
        poster = clip.with_suffix('.jpg')
        poster.write_bytes(b'Private poster')
        alias = self.uploads / 'shared'
        alias.symlink_to(clip)
        with self.c:
            self.c.execute("INSERT INTO files(id,path) VALUES('alias',?)", (str(alias),))
        self.delete('a')
        self.assertTrue(poster.is_file() and clip.is_file() and alias.is_file())

    def test_missing_video_does_not_leave_private_poster_behind(self):
        clip = self.attached(features.GENERATED / ('Video-' + 'd'*32 + '.mp4'))
        poster = clip.with_suffix('.jpg')
        poster.write_bytes(b'Private poster')
        with self.c:
            chat.add_file(self.c, 'b', self.other, clip)
        clip.unlink()
        self.delete('a')
        self.assertTrue(poster.exists())
        self.delete('b')
        self.assertFalse(poster.exists())

    def test_all_image_branches_are_protected_until_active_job_finishes(self):
        with self.c:
            sibling = importer.append(self.c, 'a', 'assistant', 'Other branch', self.user)
        images = [self.attached(features.GENERATED / ('Image-' + char*20 + '.png'), mid=mid)
                  for char, mid in [('a', self.old), ('b', sibling), ('c', sibling)]]
        self.assertEqual(len(self.api('creations')['items']), len(images))
        chat.jobs['active'] = chat.activity.Job(id='active', chat='a', done=False, stage='Preparing')
        with self.assertRaisesRegex(ValueError, 'finish'):
            self.delete('a', mobile=True)
        chat.init()
        self.assertTrue(all(path.is_file() for path in images))
        chat.jobs['active']['done'] = True
        self.delete('a')
        self.assertFalse(any(path.exists() for path in images))
        self.assertFalse(self.api('creations')['items'])

    def test_shared_library_drafts_aliases_and_external_files_are_retained(self):
        directory = features.GENERATED
        clip = self.attached(directory / ('Video-' + 'e'*32 + '.mp4'))
        poster = clip.with_suffix('.jpg')
        poster.write_bytes(b'poster')
        pending = self.attached(self.uploads / chat.uid())
        library = self.attached(directory / 'Illustration-11bb33dd.png')
        alias = self.uploads / 'library-link'
        alias.symlink_to(library)
        unknown = self.attached(directory / 'Keep-me.pdf')
        hard = self.attached(self.uploads / chat.uid())
        os.link(hard, self.uploads / 'hard-link')
        external = self.attached(features.DATA / chat.uid())
        symlink = self.uploads / chat.uid()
        symlink.symlink_to(external)
        imported = features.DATA / 'imported'
        imported.mkdir()
        original = self.attached(imported / ('f'*64))
        with self.c:
            chat.add_file(self.c, 'b', self.other, clip)
            chat.add_file(self.c, 'a', self.old, symlink)
            self.c.execute("INSERT INTO pending VALUES('pending','draft',?,'text/plain',1,1)", (str(pending),))
            self.c.execute("INSERT INTO files(id,path) VALUES('library',?)", (str(alias),))
        self.delete('a')
        for path in (clip, poster, pending, library, alias, unknown, hard, external, symlink, original):
            self.assertTrue(path.exists(), path.name)
        self.assertTrue(symlink.is_symlink())
        self.assertTrue(self.c.execute('SELECT 1 FROM pending').fetchone())
        self.delete('b')
        self.assertFalse(clip.exists())
        self.assertFalse(poster.exists())
        self.assertTrue(library.exists())

    def test_reject_symlinked_directory_and_replaced_assets(self):
        real = features.DATA / 'outside'
        self.uploads.rename(real)
        self.uploads.symlink_to(real, target_is_directory=True)
        external = self.attached(self.uploads / chat.uid())
        changed = self.attached(features.GENERATED / 'Illustration-01020304.png')
        changed.write_bytes(b'new')
        self.delete('a')
        self.assertTrue(external.exists())
        self.assertEqual(changed.read_bytes(), b'new')

    def test_failed_delete_preserves_chat_files_and_job_until_commit(self):
        reply = self.run_reply()
        asset = self.attached(self.uploads / chat.uid())
        self.c.execute("CREATE TRIGGER blocked BEFORE DELETE ON chats BEGIN SELECT RAISE(ABORT,'abort'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.delete('a')
        self.assertTrue(asset.exists())
        self.assertEqual(self.api('detail', id='a')['unreadReply'], reply)
        self.assertTrue(chat.jobs)
        self.c.execute("DROP TRIGGER blocked")
        self.c.execute('PRAGMA foreign_keys=OFF')
        with self.assertRaises(ValueError):
            self.delete('a')
        self.c.execute('PRAGMA foreign_keys=ON')
        with patch.object(chat.os, 'unlink', side_effect=PermissionError()):
            self.assertEqual(self.delete('a'), {'ok': True, 'cleanupPending': True})
        self.assertTrue(asset.exists())
        self.assertFalse(chat.jobs)
        self.assertFalse(self.api('sidebar', watch='a')['exists'])
        chat.init()
        self.assertFalse(asset.exists())

    def test_retry_rechecks_references_after_an_archive_is_reimported(self):
        saved = self.imported_png('export-chat')
        with patch.object(chat.os, 'unlink', side_effect=PermissionError()):
            self.assertEqual(self.delete('export-chat'), {'ok': True, 'cleanupPending': True})
        self.assertTrue(saved.exists())
        importer.import_export(self.c, features.DATA / 'originals' / 'chat-export.zip')
        chat.init()
        self.assertEqual(hashlib.sha256(saved.read_bytes()).hexdigest(), saved.name)
        self.delete('export-chat')
        self.assertFalse(saved.exists())

    def test_retry_preserves_new_reference_and_replacement_at_old_path(self):
        shared = self.attached(self.uploads / chat.uid())
        replaced = self.attached(features.GENERATED / 'Illustration-abcdef12.png')
        with patch.object(chat.os, 'unlink', side_effect=PermissionError()):
            self.assertEqual(self.delete('a'), {'ok': True, 'cleanupPending': True})
        with self.c:
            chat.add_file(self.c, 'b', self.other, shared)
        replacement = features.GENERATED / 'replacement.tmp'
        content = b'x' * replaced.stat().st_size
        replacement.write_bytes(content)
        replacement.replace(replaced)
        chat.init()
        self.assertTrue(shared.is_file())
        self.assertEqual(replaced.read_bytes(), content)
        self.delete('b')
        self.assertFalse(shared.exists())
        self.assertEqual(replaced.read_bytes(), content)

    def test_manual_reimport_restores_source_without_local_continuation(self):
        source = features.DATA / 'conversations.json'
        payload = json.dumps([{'id': 'imported', 'title': 'Fixture', 'messages': [
            {'id': 'first', 'role': 'user', 'content': 'Import content'}]}])
        source.write_text(payload)
        importer.import_export(self.c, source)
        with self.c:
            importer.append(self.c, 'imported', 'assistant', 'Local continuation')
        self.delete('imported')
        self.assertEqual(source.read_text(), payload)
        self.assertFalse(self.rows(q='Import content'))
        importer.import_export(self.c, source)
        data = self.api('detail', id='imported')
        self.assertEqual([m['content'] for m in data['messages']], ['Import content'])
        self.assertFalse(data['unread'])
