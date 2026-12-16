"""Offline regression tests. All writes are confined to a temporary test directory."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import zipfile

import importer as imp


def node(parent, role, content, created=10, **extra):
    return {'parent':parent,'message':{'author':{'role':role},'create_time':created,
        'content':{'parts': content if isinstance(content,list) else [content]},**extra}}


def conversation(cid='alpha'):
    return {'id':cid, 'title':'Imported test', 'create_time':5, 'update_time':15, 'current_node':'B',
        'mapping':{
            'root':{'parent':None,'message':None},
            's':node('root','system','Hidden system instructions'),
            'user':node('s','user','Which path?'),
            'A':node('user','assistant','Left',11),
            'hidden':node('user','assistant','Unpublished',11,metadata={'is_visually_hidden_from_conversation':True}),
            'B':node('hidden','assistant','Right',12)}}


class ImporterTest(unittest.TestCase):
    def setUp(self):
        scratch = imp.HERE.parent/'work/importer'
        scratch.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.root = Path(self.tmp.name)
        self.db = self.root/'test.sqlite'
        self.c = imp.connect(self.db)

    def tearDown(self):
        self.c.close()
        self.tmp.cleanup()

    def restart(self):
        self.c.close()
        self.c = imp.connect(self.db)

    def load(self, obj):
        f = self.root/'upload'
        f.write_text(json.dumps(obj),encoding='utf-8')
        return imp.import_export(self.c,f)

    def test_split_reimport_resumes_local_reply_after_restart(self):
        self.c.execute("INSERT INTO catalog(id,title) VALUES('alpha','Waiting')")
        self.c.commit()
        first = conversation()
        second = conversation('beta')
        second['project_id'] = 'p'
        second['is_archived'] = True
        z = self.root/'upload'
        with zipfile.ZipFile(z,'w') as archive:
            archive.writestr('folder/conversations-001.json',json.dumps([first]))
            archive.writestr('folder/conversations_002.json',json.dumps({'conversations':[second,first]}))
            archive.writestr('folder/projects.json',json.dumps([{'id':'p','title':'Example','conversation_ids':['alpha']}]))
        stats = imp.import_export(self.c,z)
        self.assertEqual((stats['catalog'],stats['chats'],stats['imported'],stats['messages']),(0,2,2,6))
        self.assertEqual(self.c.execute("SELECT archived FROM chat_flags WHERE chat_id='beta'").fetchone()[0],1)
        self.assertEqual(self.c.execute("SELECT count(*) FROM chats WHERE project_id='p'").fetchone()[0],2)
        self.assertEqual(self.c.execute("SELECT created,updated FROM chats WHERE id='alpha'").fetchone()[:],(5,15))
        self.assertEqual([x['content'] for x in imp.history(self.c,'alpha')],['Which path?','Right'])
        left = self.c.execute("SELECT id FROM messages WHERE chat_id='alpha' AND content='Left'").fetchone()[0]
        self.assertEqual(imp.history(self.c,'beta',left),[])
        with self.c:
            imp.append(self.c,'alpha','user','Follow up',left)
            last = imp.append(self.c,'alpha','assistant','Saved')
        self.restart()
        self.assertEqual([x['content'] for x in imp.history(self.c,'alpha')],['Which path?','Left','Follow up','Saved'])
        self.assertEqual(imp.import_export(self.c,z)['messages'],8)
        self.restart()
        self.assertEqual(imp.history(self.c,'alpha')[-1]['id'],last)
        with self.assertRaises(ValueError):
            imp.append(self.c,'beta','user','No cross-chat branches',last)

    def test_files_only_from_structured_references(self):
        obj = conversation()
        obj['mapping']['user'] = node('s','user',['See image',{'asset_pointer':'file-service://file-A'}],
            metadata={'attachments':[{'id':'file-A','name':'photo.png'},{'id':'file-Q','name':'absent.txt'}]})
        z = self.root/'photos.zip'
        with zipfile.ZipFile(z,'w') as archive:
            archive.writestr('conversations.json',json.dumps(obj))
            archive.writestr('nested/file-A-photo.png',b'png bytes')
            archive.writestr('../file-Q-absent.txt',b'must not be used')
            archive.writestr('unrelated.txt',b'must not be copied')
        s = imp.import_export(self.c,z)
        self.assertEqual((s['attachments'],s['missing_attachments']),(2,1))
        file = self.c.execute('SELECT * FROM attachments WHERE path IS NOT NULL').fetchone()
        self.assertEqual(file['name'],'photo.png')
        self.assertEqual(Path(file['path']).read_bytes(),b'png bytes')
        self.assertEqual(file['mime'],'image/png')
        self.assertEqual(len(list((self.root/'imported').iterdir())),1)
        self.assertEqual(self.load(obj)['missing_attachments'],1)
        self.assertEqual(self.c.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_catalog_match_and_project_alias(self):
        self.c.execute("INSERT INTO projects VALUES('canonical','Project name','','archive')")
        self.c.execute("INSERT INTO project_aliases VALUES('g-p-alias','canonical')")
        self.c.execute("INSERT INTO catalog VALUES('alpha','Original','canonical',1,3)")
        self.c.commit()
        obj = conversation()
        obj['gizmo_id'] = 'g-p-alias'
        self.assertEqual(self.load(obj)['projects'],1)
        self.assertEqual(self.c.execute('SELECT project_id FROM chats').fetchone()[0],'canonical')
        self.assertEqual(self.c.execute('SELECT name FROM projects').fetchone()[0],'Project name')

    def test_invalid_export_rolls_back(self):
        self.load(conversation())
        f = self.root/'bad.json'
        f.write_text('['+json.dumps(conversation('beta'))+', {')
        with self.assertRaises(ValueError):
            imp.import_export(self.c,f)
        self.assertEqual(imp.stats(self.c)['chats'],1)
        with self.assertRaises(ValueError):
            self.load({'id':'invalid','title':'No messages'})
        self.assertEqual(imp.stats(self.c)['messages'],3)

    def test_shard_boundary_and_new_export_content(self):
        obj = conversation()
        obj['mapping']['A']['message']['content']['parts'] = ['X'*(imp.MIB+100)]
        self.load([obj,conversation('beta')])
        self.assertEqual(imp.stats(self.c)['chats'],2)
        with self.c:
            imp.append(self.c,'alpha','user','Keep my local branch')
        obj['mapping']['C'] = node('B','user','Later import',20)
        obj['update_time'] = 30
        obj['current_node'] = 'C'
        self.load([obj])
        self.assertEqual(imp.history(self.c,'alpha')[-1]['content'],'Keep my local branch')
        self.assertEqual(self.c.execute("SELECT count(*) FROM messages WHERE content='Later import'").fetchone()[0],1)

    def test_bad_second_shard_rolls_back_copied_media(self):
        obj = conversation()
        obj['mapping']['user'] = node('s','user','Keep this locally',metadata={'attachments':[{'id':'file-A'}]})
        z = self.root/'partially-bad.zip'
        with zipfile.ZipFile(z,'w') as archive:
            archive.writestr('conversations-0.json',json.dumps(obj))
            archive.writestr('file-A.bin',b'non-text content')
            archive.writestr('conversations-1.json','broken')
        with self.assertRaises(ValueError):
            imp.import_export(self.c,z)
        self.assertEqual(imp.stats(self.c)['chats'],0)
        self.assertEqual(list((self.root/'imported').iterdir()),[])

    def test_unsupported_records_and_ambiguous_names(self):
        obj = conversation()
        obj['mapping']['user'] = node('s','user','Uploaded',metadata={'attachments':[{'name':'one.bin'},{'name':'two.bin'}]})
        z = self.root/'binary.zip'
        with zipfile.ZipFile(z,'w') as archive:
            archive.writestr('conversations.json',json.dumps([{'id':'missing','title':'Not a transcript'},obj]))
            archive.writestr('a/one.bin',b'one')
            archive.writestr('b/one.bin',b'different copy')
            archive.writestr('two.bin',bytes(range(256)))
        stats = imp.import_export(self.c,z)
        self.assertEqual((stats['chats'],stats['skipped'],stats['missing_attachments']),(1,1,1))
        self.assertTrue(stats['warnings'])
        saved = self.c.execute('SELECT * FROM attachments WHERE path IS NOT NULL').fetchone()
        self.assertEqual(Path(saved['path']).read_bytes(),bytes(range(256)))
        self.assertEqual(saved['mime'],'application/octet-stream')

    def test_ordered_messages_dates_and_cycle_guards(self):
        self.load({'id':'plain','created_at':'2026-01-01T00:00:00Z','messages':[
            {'role':'user','content':'One'},{'role':'assistant','content':'Two'}]})
        rows = imp.history(self.c,'plain')
        self.assertEqual([x['content'] for x in rows],['One','Two'])
        self.assertEqual(rows[0]['created'],1767225600)
        with self.c:
            self.c.execute('UPDATE messages SET parent_id=? WHERE id=?',(rows[1]['id'],rows[0]['id']))
        self.assertEqual(len(imp.history(self.c,'plain')),2)

if __name__ == '__main__':
    unittest.main()
