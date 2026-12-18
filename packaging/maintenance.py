"""Private, portable snapshot of user data. Never replay services or shell commands."""
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import zipfile


FORMAT = 'zawty-data/1'
DB = 'data/local.sqlite'
MEDIA = ('uploads', 'generated', 'imported')
FOLDERS = (*MEDIA, 'fonts', 'workflows')
FILES = (DB, 'search_providers.json')
REPLACE = (*FILES, DB+'-wal', DB+'-shm', DB+'-journal', *('data/'+p for p in FOLDERS))


def require(ok, message='Invalid or damaged Zawty backup.'):
    if not ok:
        raise ValueError(message)


def safe(name):
    if name in FILES:
        return True
    if not name or Path(name).as_posix() != name or '\\' in name or '..' in Path(name).parts:
        return False
    if name.startswith('data/workflows/'):
        return bool(re.fullmatch(r'data/workflows/[a-f0-9]{24}\.json',name))
    return any(name.startswith('data/'+folder+'/') for folder in (*MEDIA, 'fonts'))


def regular(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid(), 'Expected a local owned file at '+str(path))


def copy_hash(source, dest):
    digest=hashlib.sha256()
    while data:=source.read(1024**2):
        dest.write(data)
        digest.update(data)
    return digest.hexdigest()


def database(path):
    conn=sqlite3.connect(path.as_uri()+'?mode=rw',uri=True)
    conn.execute('PRAGMA trusted_schema=OFF')
    return closing(conn)


def tables(c):
    require(c.execute('PRAGMA quick_check').fetchall()==[('ok',)],'Database integrity check failed.')
    found={row[0] for row in c.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    require({'chats','messages','attachments','files'}<=found,'Unrecognized conversation database.')
    return found


def references(root,c,known):
    # Bundle only indexed files inside the two existing archive import roots,
    # never arbitrary paths a transcript or a generated answer may mention.
    config=root/'data/import-sources.json'
    settings={}
    if config.exists():
        regular(config)
        settings=json.loads(config.read_bytes())
    def option(key,default):
        return Path(os.getenv('LOCALAI_'+key.upper()) or settings.get(key) or default).expanduser().resolve()
    allowed=(option('archive',root/'AI-Archive')/'private',
             option('openwebui',Path.home()/'open-webui-data/webui.db').parent/'uploads')
    extra={}
    for table in ('attachments','files','pending'):
        if table not in known:
            continue
        paths=c.execute(f"SELECT DISTINCT path FROM {table} WHERE path IS NOT NULL AND path<>''").fetchall()
        for (old,) in paths:
            p=Path(old)
            if p.is_relative_to(root/'data'):
                if not p.is_file():
                    print('Warning: an indexed local file was already missing.',flush=True)
                continue
            if (not p.is_absolute() or p.is_symlink() or not p.is_file()
                    or not any(p.resolve().is_relative_to(base) for base in allowed)):
                print('Warning: an external attachment is missing or outside the managed archive.',flush=True)
                continue
            name='data/imported/archived-'+hashlib.sha256(os.fsencode(old)).hexdigest()+p.suffix
            extra[name]=p
            c.execute(f'UPDATE {table} SET path=? WHERE path=?',(str(root/name),old))
    return extra


def inventory(root,db):
    regular(root/DB)
    with closing(sqlite3.connect((root/DB).as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(db)) as snap:
        src.backup(snap)
        snap.execute('PRAGMA trusted_schema=OFF')
        snap.execute('PRAGMA journal_mode=DELETE')
        with snap:
            extra=references(root,snap,tables(snap))
    files={DB:db}
    config=root/'search_providers.json'
    if os.path.lexists(config):
        files[config.name]=config
    for folder in FOLDERS:
        directory=root/'data'/folder
        if not os.path.lexists(directory):
            continue
        require(directory.is_dir() and not directory.is_symlink(),'Unexpected data directory link.')
        def fail(exc):
            raise exc
        for parent,dirs,names in directory.walk(on_error=fail):
            for item in names:
                p=parent/item
                name=str(p.relative_to(root))
                if safe(name):
                    files[name]=p
    require(not files.keys() & extra.keys(),'Duplicate imported media path.')
    return files|extra


def backup(root,dest):
    require(not dest.resolve().is_relative_to(root),'Save the backup outside the installation.')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        files=inventory(root,Path(tmp)/'snapshot.sqlite')
        for path in files.values():
            regular(path)
        total=sum(p.stat().st_size for p in files.values())
        require(shutil.disk_usage(dest.parent).free > total+2**20,'Not enough backup space.')
        with tempfile.NamedTemporaryFile(dir=dest.parent) as out:
            hashes={}
            with zipfile.ZipFile(out,'w',allowZip64=True) as z:
                for name,p in sorted(files.items()):
                    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
                    with os.fdopen(fd,'rb') as src,z.open(name,'w',force_zip64=True) as stream:
                        hashes[name]=copy_hash(src,stream)
                z.writestr('inventory.json',json.dumps(dict(format=FORMAT,root=str(root),files=hashes)))
            out.flush()
            os.fsync(out.fileno())
            os.link(out.name,dest)  # exclusive publish, no partial archive visible
    print(f'Backed up {len(files)} files to {dest}. Keep this unencrypted file private.')


def prepare(root,src,stage):
    regular(src)
    with zipfile.ZipFile(src) as z:
        names=z.namelist()
        require(len(names)==len(set(names)) and DB in names and 'inventory.json' in names)
        require(all(i.compress_type==zipfile.ZIP_STORED and not i.flag_bits & 1 for i in z.infolist()))
        require(z.getinfo('inventory.json').file_size < 128*2**20)
        meta=json.loads(z.read('inventory.json'))
        require(meta['format'] in (FORMAT, 'hurghada-data/1') and set(meta['files'])==set(names)-{'inventory.json'})
        old=Path(meta['root'])
        require(old.is_absolute() and '..' not in old.parts)
        require(shutil.disk_usage(root).free > sum(i.file_size for i in z.infolist())+2**20,'Not enough restore space.')
        for name,expected in meta['files'].items():
            require(safe(name))
            path=stage/name
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with z.open(name) as stream, path.open('xb') as out:
                require(copy_hash(stream,out)==expected)
    for folder in FOLDERS:
        (stage/'data'/folder).mkdir(mode=0o700,exist_ok=True)
    with database(stage/DB) as c,c:
        known=tables(c)
        # Rebase managed files without replacing user-authored text.
        for table in ('attachments','files','pending'):
            if table not in known:
                continue
            start=str(old/'data')+'/'
            c.execute(f'UPDATE {table} SET path=?||substr(path,?) WHERE substr(path,1,?)=?',
                       (str(root/'data')+'/',len(start)+1,len(start),start))
        # Keep imported knowledge snapshots but never restore automatic folder
        # access on a different machine. Deleting the links first preserves them.
        for table in ('linked_sources','project_roots','desktop_default','desktop_override','local_connectors','workflow_active','release_state'):
            if table in known:
                c.execute(f'DELETE FROM {table}')
        if 'local_tasks' in known:
            c.execute("UPDATE local_tasks SET state='paused',access='off' WHERE state IN ('running','queued','paused')")
        c.commit()
        tables(c)


def restore(root,source):
    require(not any((root/'data/workflows').glob('*.enabled')),'Disable active schedules before restoring.')
    require(not any((root/'data/updates'/name).exists() for name in ('rollback.pending','armed.json','source.zip')),
            'Finish recovery or remove staged updates before restoring.')
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage=Path(tmp)
        prepare(root,source,stage)
        saved=Path(tempfile.mkdtemp(prefix='before-restore-',dir=root))
        (saved/'data').mkdir(mode=0o700)
        moved=[]
        print('Keeping previous data in',saved,flush=True)
        try:
            for name in REPLACE:
                cur=root/name
                if cur.is_symlink():
                    raise ValueError('Refusing to replace linked data.')
                if cur.exists():
                    cur.rename(saved/name)
                moved.append(name)
                if (stage/name).exists():
                    (stage/name).rename(cur)
        except BaseException:
            for name in reversed(moved):
                if (root/name).exists():
                    (root/name).rename(stage/name)
                if (saved/name).exists():
                    (saved/name).rename(root/name)
            raise
    print('Restored local data. Review desktop permissions, connectors and schedules before re-enabling them.')


@contextmanager
def offline(root):
    require(os.getuid()!=0 and not root.is_symlink() and root.stat().st_uid==os.getuid()
            and not root.stat().st_mode & 0o077 and not (root/'data').is_symlink(),'Use a private installation.')
    fd=os.open(root/'data/turn.gate', os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as gate:
        fcntl.flock(gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        status=subprocess.run(['systemctl','--user','is-active','local-ai.service'],text=True,capture_output=True,timeout=10)
        require(status.stdout.strip() in ('inactive','failed','unknown'),
                'Close Zawty and run systemctl --user stop local-ai.service before maintenance.')
        yield


if __name__=='__main__':
    os.umask(0o077)
    command,folder,path=sys.argv[1:]
    try:
        with offline(Path(folder)):
            {'backup':backup,'restore':restore}[command](Path(folder),Path(path))
        print('To start Zawty, run systemctl --user start local-ai.service')
    except (OSError,ValueError,TypeError,KeyError,zipfile.BadZipFile,sqlite3.Error) as e:
        raise SystemExit('Maintenance stopped. '+str(e))
