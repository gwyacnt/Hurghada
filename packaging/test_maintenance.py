"""All archives, services and workloads here are synthetic and local."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import install
import maintenance as m
import planning
import video


class Maintenance(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask,os.umask(0o077))
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(Path,'home',return_value=self.home))
        self.enterContext(patch.dict(os.environ, {'LOCALAI_ARCHIVE':str(self.home/'archive')}))
        self.archive=self.home/'private.zip'
        self.root=self.home/'source'
        self.data=self.root/'data'
        self.dest=self.home/'destination'
        for base in (self.root,self.dest):
            for folder in ('generated','uploads','workflows','updates'):
                (base/'data'/folder).mkdir(parents=True)
            (base/'data/engine.key').write_text(base.name)
            (base/'data/updates/publisher.pem').write_text('trusted')
            (base/'.qwen-desk-kit').write_text('1\n')

    def make(self):
        photo=self.data/'generated/photo.png'
        photo.write_bytes(b'picture')
        file=self.home/'archive/private/plan.pdf'
        file.parent.mkdir(parents=True)
        file.write_bytes(b'project')
        (self.data/'uploads/notes').write_bytes(b'draft')
        (self.root/'search_providers.json').write_text('[]')
        (self.data/'workflows'/('a'*24+'.json')).write_text('{}')
        (self.data/'workflows'/('a'*24+'.enabled')).write_text('do not reactivate')
        db=self.enterContext(contextlib.closing(sqlite3.connect(self.root/m.DB)))
        db.executescript('''PRAGMA journal_mode=WAL;
             CREATE TABLE chats(id TEXT);
             CREATE TABLE messages(text TEXT);
             CREATE TABLE attachments(path TEXT);
             CREATE TABLE files(path TEXT);
             CREATE TABLE pending(path TEXT);
             CREATE TABLE desktop_override(mode TEXT);
             CREATE TABLE project_roots(id TEXT);
             CREATE TABLE linked_sources(root TEXT,source TEXT);
             CREATE TABLE knowledge(id TEXT);
             CREATE TRIGGER unlink_contents BEFORE DELETE ON project_roots BEGIN
              DELETE FROM knowledge WHERE id IN (SELECT source FROM linked_sources WHERE root=OLD.id);
             END;
             INSERT INTO project_roots VALUES('folder');
             INSERT INTO linked_sources VALUES('folder','snapshot');
             INSERT INTO knowledge VALUES('snapshot');
             CREATE TABLE local_tasks(state TEXT,desktop INTEGER,access TEXT);
             CREATE TABLE preferences(id TEXT,value TEXT);
             INSERT INTO messages VALUES('message');
             INSERT INTO preferences VALUES('theme','dark');
             INSERT INTO desktop_override VALUES('full');
             INSERT INTO local_tasks VALUES('queued',1,'full');''')
        with db:
            db.execute("INSERT INTO attachments VALUES(?)",(str(photo),))
            db.execute("INSERT INTO files VALUES(?)",(str(file),))
            db.execute("INSERT INTO pending VALUES(?)",(str(self.data/'uploads/notes'),))
        m.backup(self.root,self.archive)

    def test_roundtrip(self):
        self.make()
        with zipfile.ZipFile(self.archive) as z:
            self.assertFalse(any(n.endswith(('.pem','.enabled','.key')) for n in z.namelist()))
        self.assertEqual(self.archive.stat().st_mode & 0o777,0o600)
        (self.dest/m.DB).write_text('previous')
        m.restore(self.dest,self.archive)
        previous,=self.dest.glob('before-restore-*')
        self.assertEqual((previous/m.DB).read_text(),'previous')
        self.assertEqual((self.dest/'data/engine.key').read_text(),self.dest.name)
        self.assertEqual((self.dest/'search_providers.json').read_text(),'[]')
        self.assertTrue((self.dest/'data/workflows'/('a'*24+'.json')).is_file())
        with m.database(self.dest/m.DB) as c:
            for table,content in [('attachments',b'picture'),('files',b'project'),('pending',b'draft')]:
                path=Path(c.execute('SELECT path FROM '+table).fetchone()[0])
                self.assertTrue(path.is_relative_to(self.dest/'data'))
                self.assertEqual(path.read_bytes(),content)
            self.assertEqual(c.execute('SELECT * FROM preferences').fetchall(),[('theme','dark')])
            self.assertEqual(c.execute('SELECT * FROM messages').fetchall(),[('message',)])
            self.assertEqual(c.execute('SELECT * FROM desktop_override').fetchall(),[])
            self.assertEqual(c.execute('SELECT * FROM linked_sources').fetchall(),[])
            self.assertEqual(c.execute('SELECT * FROM project_roots').fetchall(),[])
            self.assertEqual(c.execute('SELECT * FROM knowledge').fetchall(),[('snapshot',)])
            self.assertEqual(c.execute('SELECT * FROM local_tasks').fetchall(),[('paused',1,'off')])

    def test_restore_backup_before_rename(self):
        with patch.object(m,'FORMAT','hurghada-data/1'):
            self.make()
        m.restore(self.dest,self.archive)
        with m.database(self.dest/m.DB) as c:
            self.assertEqual(c.execute('SELECT * FROM messages').fetchall(),[('message',)])

    def test_no_overwrite_or_links(self):
        self.make()
        with self.assertRaises(FileExistsError):m.backup(self.root,self.archive)
        (self.data/'uploads/bad').symlink_to(self.home/'archive/private/plan.pdf')
        with self.assertRaises(ValueError):m.backup(self.root,self.home/'bad.zip')
        self.assertFalse((self.home/'bad.zip').exists())

    def test_reject_unsafe_and_corrupt_before_mutating(self):
        self.make()
        for path in ('data/updates/publisher.pem','../pwn','data/generated/../../pwn',
                     'data/workflows/shell.enabled','/tmp/path','data/imported//pwn'):
            self.assertFalse(m.safe(path))
        (self.dest/m.DB).write_text('before')
        with zipfile.ZipFile(self.archive) as z, zipfile.ZipFile(self.home/'broken.zip','w') as new:
            for name in z.namelist():
                new.writestr(name,b'bad' if name.endswith('.png') else z.read(name))
        with self.assertRaises(ValueError):m.restore(self.dest,self.home/'broken.zip')
        self.assertEqual((self.dest/m.DB).read_text(),'before')
        with zipfile.ZipFile(self.archive,'a') as z:z.writestr('../outside','bad')
        with self.assertRaises(ValueError):m.restore(self.dest,self.archive)
        self.assertFalse((self.dest/'outside').exists())
        self.assertEqual((self.dest/m.DB).read_text(),'before')

    def test_rollback_on_restore_failure(self):
        self.make()
        (self.dest/m.DB).write_text('before')
        (self.dest/'data/uploads').rmdir()
        (self.dest/'data/uploads').symlink_to(self.home)
        with self.assertRaises(ValueError):m.restore(self.dest,self.archive)
        self.assertEqual((self.dest/m.DB).read_text(),'before')

    def test_template_upgrade(self):
        for legacy in (b'Hurghada',b'Local AI'):
            for name in install.INTEGRATION:
                new=install.templates(self.dest,name)[0]
                self.assertIn(b'Zawty',new)
                previous=new.replace(b'Zawty',legacy)
                target=install.integration_path(name)
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(previous)
                (self.dest/name).write_bytes(previous)
            install.check_integration(self.dest,False)
            for name in install.INTEGRATION:
                (self.dest/name).write_bytes(install.templates(self.dest,name)[0])
            install.migrate_templates(self.dest)
            for name in install.INTEGRATION:
                self.assertEqual(install.integration_path(name).read_bytes(),(self.dest/name).read_bytes())
        target.write_bytes(previous+b'changes')
        with self.assertRaises(SystemExit):install.check_integration(self.dest,False)
        self.assertTrue(target.read_bytes().endswith(b'changes'))

    def test_repair_media_keeps_unexpected_bytes(self):
        damaged=self.home/'model'
        damaged.write_bytes(b'bad')
        damaged.with_suffix('.part').write_bytes(b'good')
        args=(damaged,4,hashlib.sha256(b'good').hexdigest(),'https://example.invalid')
        with self.assertRaises(SystemExit):video.fetch(*args)
        video.fetch(*args,repair=True)
        self.assertEqual(damaged.read_bytes(),b'good')
        previous,=self.home.glob('model.damaged-*')
        self.assertEqual(previous.read_bytes(),b'bad')

    def test_targeted_repair_does_not_download_other_assets(self):
        with patch.object(install,'check_system'),patch.object(install,'tools') as tools,patch.object(install,'run') as run:
            with patch('sys.argv',['setup','--prefix',str(self.dest),'--repair','tools']):
                install.main()
            tools.assert_called_once_with(self.dest,repair=True)
            run.assert_not_called()

    def test_disk_and_memory(self):
        self.assertEqual(planning.profile(31,15.9),'full')
        self.assertEqual(planning.profile(20,12),'chat')
        mounts=self.home/'mountinfo'
        for name in ('usable','network','blocked'):(self.home/name).mkdir()
        mounts.write_text('\n'.join(f'1 1 1:1 / {self.home}/{name} {opts} - {fs} /dev/xyz rw'
                 for name,opts,fs in [('usable','rw','ext4'),('network','rw','nfs'),('blocked','rw,noexec','btrfs')]))
        choices=planning.volumes(0,mounts)
        self.assertTrue(any(p.parent==self.home/'usable' for _,p in choices))
        self.assertFalse(any(p.parent.name in ('network','blocked') for _,p in choices))
        with patch.object(planning,'available',return_value=2),patch.object(planning,'volumes',return_value=[(260,self.home/'larger')]),patch('builtins.input',return_value='1'):
            self.assertEqual(planning.choose(self.root,247,True),self.home/'larger')

    def test_companion_pinned_and_preserves_earlier_client(self):
        target=self.dest/'android'
        target.mkdir()
        (target/'LocalAI.apk').write_bytes(b'previous')
        with patch.object(install,'fetch') as fetch:
            install.companion(self.dest)
            path,sha,url=fetch.call_args.args
            self.assertEqual(path,target/'Zawty.apk')
            self.assertTrue(url.endswith('/Zawty/releases/download/v0.6.0/Zawty.apk'))
            self.assertRegex(sha,'^[a-f0-9]{64}$')
        self.assertEqual((target/'LocalAI.apk').read_bytes(),b'previous')


if __name__=='__main__':unittest.main()
