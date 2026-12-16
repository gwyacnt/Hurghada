"""Portable synthetic tests for the desktop projection → ChatGPT export upgrade.

No real chats, credentials, user paths, private files, services or model required.
Run from the application directory with python3 -m unittest test_history_upgrade.
"""
import contextlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

import importer
import sync_history


def projection(text='Recent response'):
    return {
        'id': 'example-chat',
        'kind': 'chatgpt',
        'title': 'Example',
        'updatedAt': 100,
        'createdAt': 10,
        'turns': [{
            'id': 'u',
            'startedAt': 90,
            'completedAt': 100,
            'messages': [
                {'role': 'user', 'id': 'u', 'text': 'Follow this'},
                {'role': 'assistant', 'id': 'a', 'text': text[:20000]},
            ],
        }],
        'truncated': int(len(text) > 20000),
    }


def exported(text='Recent response', aliases=False):
    user, answer = ('x', 'y') if aliases else ('u', 'a')
    conv = {
        'id': 'example-chat',
        'title': 'Example',
        'create_time': 10,
        'update_time': 100,
        'mapping': {},
        'current_node': answer,
    }

    def add(key, parent, role, content, stamp):
        conv['mapping'][key] = {
            'parent': parent,
            'message': {
                'author': {'role': role},
                'create_time': stamp,
                'content': {'parts': [content]},
            },
        }

    add('first', None, 'user', 'First request', 10)
    add('next', 'first', 'assistant', 'Earlier answer', 20)
    add(user, 'next', 'user', 'Follow this', 90)
    add(answer, user, 'assistant', text, 100)
    add('alternate', user, 'assistant', 'Other branch', 99)
    return conv


class DesktopUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / 'example.sqlite'
        self.c = importer.connect(self.db)
        self.addCleanup(lambda: self.c.close())
        self.cid = 'example-chat'

    def restart(self):
        self.c.close()
        self.c = importer.connect(self.db)

    def history(self, leaf=None):
        return importer.history(self.c, self.cid, leaf)

    def stage(self, record):
        with self.c:
            return sync_history.desktop(self.c, record, 'work', {})

    def export(self, conversations):
        path = self.root / 'conversations.json'
        path.write_text(json.dumps(conversations), encoding='utf-8')
        return importer.import_export(self.c, path)

    def upgrade(self, aliases=False, clipped=False):
        text = 'X'*23000 if clipped else 'Recent response'
        record = projection(text)
        self.assertEqual(self.stage(record), 'imported')
        status = importer.coverage(self.c, self.cid)
        self.assertEqual(status['clipped'], int(clipped))
        self.assertEqual(status['status'], 'partial' if clipped else 'recent')
        with self.c:
            importer.append(self.c, self.cid, 'user', 'Local follow-up')
            last = importer.append(self.c, self.cid, 'assistant', 'Local result')
        self.restart()
        self.assertEqual(len(self.history()), 4)
        for _ in range(2):
            stats = self.export([exported(text, aliases)])
            self.assertEqual(stats['messages'], 7)
            self.assertEqual(stats['exported'], 1)
            self.assertEqual(stats['work'], 1)
            self.assertEqual(stats['clipped'], 0)
            self.restart()
            self.assertEqual(
                [r['content'] for r in self.history()],
                ['First request', 'Earlier answer', 'Follow this', text, 'Local follow-up', 'Local result'],
            )
            self.assertEqual(self.history()[-1]['id'], last)
            branch = self.c.execute("SELECT id FROM messages WHERE content='Other branch'").fetchone()[0]
            self.assertEqual([r['content'] for r in self.history(branch)],
                             ['First request', 'Earlier answer', 'Follow this', 'Other branch'])
            self.assertEqual(self.stage(record), 'export')
            self.assertTrue(sync_history.validate(self.c))

    def test_native_node_ids(self):
        self.upgrade()

    def test_different_node_ids(self):
        self.upgrade(aliases=True)

    def test_clipped_message_with_native_ids(self):
        self.upgrade(clipped=True)

    def test_clipped_message_with_different_ids(self):
        self.upgrade(aliases=True, clipped=True)

    def test_title_and_empty_projection_are_not_chats(self):
        record = projection()
        record['turns'] = []
        record['preview'] = 'A preview cannot replace the conversation.'
        with self.c:
            self.c.execute('INSERT INTO catalog(id,title) VALUES(?,?)', (self.cid, 'Title only'))
        self.assertEqual(self.stage(record), 'empty')
        self.assertEqual(importer.stats(self.c)['catalog'], 1)
        self.assertEqual(importer.stats(self.c)['chats'], 0)
        self.assertEqual(self.stage(projection()), 'imported')
        self.assertEqual(importer.stats(self.c)['catalog'], 0)
        self.assertEqual(self.stage(projection()), 'unchanged')
        self.assertEqual(len(self.history()), 2)

    def test_export_is_not_replaced_by_a_shorter_projection(self):
        self.export([exported()])
        self.assertEqual(self.stage(projection()), 'export')
        self.assertEqual(len(self.history()), 4)
        self.assertEqual(importer.coverage(self.c, self.cid)['status'], 'export')

    def test_interrupted_upgrade_rolls_back(self):
        self.stage(projection())
        before = [dict(r) for r in self.history()]
        path = self.root / 'export.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('conversations-0001.json', json.dumps([exported()]))
            archive.writestr('conversations-0002.json', 'not valid json')
        with self.assertRaises(ValueError):
            importer.import_export(self.c, path)
        self.restart()
        self.assertEqual(before, [dict(r) for r in self.history()])
        self.assertEqual(importer.coverage(self.c, self.cid)['status'], 'recent')

    def test_hidden_and_tool_messages_are_excluded(self):
        record = projection()
        record['turns'][0]['messages'].extend([
            {'role': 'assistant', 'phase': 'analysis', 'id': 'extra1', 'text': 'hidden'},
            {'role': 'tool', 'id': 'extra2', 'text': 'hidden'},
            {'role': 'system', 'id': 'extra3', 'text': 'hidden'},
            {'role': 'user', 'id': 'extra4', 'text': '<environment_context>hidden</environment_context>'},
        ])
        self.stage(record)
        self.assertEqual([r['content'] for r in self.history()], ['Follow this', 'Recent response'])

    def test_unverified_attachment_paths_stay_unavailable(self):
        record = projection()
        record['attachments'] = [{'name': 'demo.txt', 'path': '/untrusted-path/demo.txt'}]
        self.stage(record)
        self.assertEqual(importer.stats(self.c)['missing_attachments'], 1)
        self.assertIsNone(self.c.execute('SELECT path FROM attachments').fetchone()[0])

    def test_backup_captures_wal(self):
        self.stage(projection())
        with self.c:
            importer.append(self.c, self.cid, 'user', 'Saved to the WAL')
        snapshot = sync_history.backup(self.db)
        self.assertFalse(snapshot.stat().st_mode & 0o077)
        with importer.readonly(snapshot) as old:
            self.assertEqual(importer.history(old, self.cid)[-1]['content'], 'Saved to the WAL')
            self.assertTrue(sync_history.validate(old))


class StandaloneCodexTest(unittest.TestCase):
    def setUp(self):
        import sqlite3
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.profile = self.root / 'profile'
        self.profile.mkdir()
        self.out = self.root / 'private' / 'history.sqlite'
        self.state = self.profile / 'state_7.sqlite'
        self.history_index = self.profile / 'thread_history_3.sqlite'
        with contextlib.closing(sqlite3.connect(self.state)) as db:
            db.executescript("""
                CREATE TABLE threads(id TEXT PRIMARY KEY, source TEXT, title TEXT,
                   created_at INTEGER, updated_at INTEGER, archived INTEGER, is_pinned INTEGER,
                   project_id TEXT, agent_role TEXT);
                CREATE TABLE thread_spawn_edges(child_thread_id TEXT);
                CREATE TABLE projects(id TEXT,name TEXT);
                INSERT INTO projects VALUES('project1','Project');
                INSERT INTO threads VALUES('direct','cli','Direct title',10,20,1,1,'project1',NULL);
                INSERT INTO threads VALUES('spawn','vscode','Spawned title',10,20,0,0,NULL,NULL);
                INSERT INTO threads VALUES('role','vscode','Agent title',10,20,0,0,NULL,'reviewer');
                INSERT INTO threads VALUES('automated','exec','Automated title',10,20,0,0,NULL,NULL);
                INSERT INTO threads VALUES('background','subagent','Helper title',10,20,0,0,NULL,NULL);
                INSERT INTO thread_spawn_edges VALUES('spawn');
            """)
        with contextlib.closing(sqlite3.connect(self.history_index)) as db:
            db.execute("""CREATE TABLE thread_items(thread_id TEXT, item_id TEXT, item_type TEXT,
                         item_json TEXT, created_at_ms INTEGER, rollout_ordinal INTEGER)""")
            db.commit()
        for ident in ('direct', 'spawn', 'role', 'automated', 'background'):
            self.item(ident, 1, 'userMessage', content=[{'type':'text','text':'Question'}])
        self.item('direct', 2, 'agentMessage', text='Not public', phase='analysis')
        self.item('direct', 3, 'commandExecution', text='Not public')
        self.item('direct', 4, 'reasoning', text='Not public')
        self.item('direct', 5, 'agentMessage', text='Visible answer', phase='final_answer')

    def item(self, tid, ordinal, kind, **payload):
        import sqlite3
        with contextlib.closing(sqlite3.connect(self.history_index)) as db:
            content=json.dumps(dict(payload,type=kind))
            db.execute('INSERT INTO thread_items VALUES(?,?,?,?,?,?)',
                       (tid, str(ordinal), kind, content, 1600000000000+1000*ordinal, ordinal))
            db.commit()

    def cli(self, *args, db=None, expect=0):
        import os
        import subprocess
        import sys
        command=[sys.executable,'-B',str(Path(sync_history.__file__).resolve()),
                 '--db',str(db or self.out),'--stage',str(self.root/'no-inventory'),*args]
        env=dict(os.environ,CODEX_HOME=str(self.profile),LOCALAI_ARCHIVE=str(self.root/'no-archive'))
        result=subprocess.run(command,capture_output=True,text=True,env=env,timeout=20)
        self.assertEqual(result.returncode,expect,result.stderr)
        self.assertNotIn('Direct title',result.stdout)
        self.assertNotIn('Visible answer',result.stdout)
        return result.stdout

    def test_codex_only_preview_and_incremental_import(self):
        before=(self.state.read_bytes(), self.history_index.read_bytes())
        self.assertEqual(json.loads(self.cli('--codex'))['eligible_direct_codex_chats'],1)
        self.assertFalse(self.out.exists())
        self.cli('--codex','--apply')
        self.assertEqual(before,(self.state.read_bytes(), self.history_index.read_bytes()))
        with contextlib.closing(importer.connect(self.out)) as c:
            self.assertEqual(importer.stats(c)['chats'],1)
            self.assertEqual(importer.stats(c)['messages'],2)
            self.assertEqual([x['content'] for x in importer.history(c,'direct')],['Question','Visible answer'])
            self.assertEqual(c.execute('SELECT name FROM projects').fetchone()[0],'Project')
            self.assertEqual(tuple(c.execute('SELECT archived,pinned FROM chat_flags').fetchone()),(1,1))
            self.assertEqual(importer.history(c,'direct')[0]['created'],1600000001)
            with c:
                last=importer.append(c,'direct','user','Local reply')
        self.item('direct', 6, 'userMessage', content=[{'type':'text','text':'New original question'}])
        self.item('direct', 7, 'agentMessage', text='New original answer', phase='final_answer')
        for _ in range(2):
            self.cli('--codex','--apply','--codex-home',str(self.profile))
            with importer.readonly(self.out) as c:
                self.assertEqual(importer.stats(c)['messages'],5)
                self.assertEqual(importer.history(c,'direct')[-1]['id'],last)
                branch=c.execute("SELECT id FROM messages WHERE content='New original answer'").fetchone()[0]
                self.assertEqual([x['content'] for x in importer.history(c,'direct',branch)],
                                 ['Question','Visible answer','New original question','New original answer'])
                self.assertTrue(sync_history.validate(c))

    def test_no_writes_to_original_index_or_unrelated_database(self):
        before=self.state.read_bytes()
        self.cli('--codex','--apply',db=self.state,expect=2)
        self.assertEqual(self.state.read_bytes(),before)
        other=self.root/'unrelated.sqlite'
        other.write_bytes(before)
        self.cli('--codex','--apply',db=other,expect=2)
        self.assertEqual(other.read_bytes(),before)
        self.assertFalse(self.out.exists())

    def test_missing_source_has_no_effect(self):
        self.cli('--codex','--codex-home',str(self.root/'missing'),'--apply',expect=2)
        self.assertFalse(self.out.exists())

    def test_export_without_history_inventory_or_legacy_archive(self):
        file=self.root/'conversations.json'
        file.write_text(json.dumps([exported()]),encoding='utf-8')
        self.cli('--apply','--export',str(file))
        with importer.readonly(self.out) as c:
            self.assertEqual(importer.stats(c)['exported'],1)
            self.assertEqual(importer.stats(c)['codex'],0)
            self.assertEqual(importer.stats(c)['messages'],5)


if __name__ == '__main__':
    unittest.main()
