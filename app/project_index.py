"""Approved local source links and per-scope auto memory. No remote services."""
import hashlib
import json
import os
from pathlib import Path
import stat
import time
import uuid

_TYPES=set('.md .rst .txt .csv .json .tsv .yaml .yml .py .rs .go .java .js .ts .css .html .toml .sql .cpp .c .h'.split())


def init(c):
    c.executescript("""
    CREATE TABLE IF NOT EXISTS project_roots(
      id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
      folder TEXT, device INTEGER, inode INTEGER, UNIQUE(project,folder));
    CREATE TABLE IF NOT EXISTS linked_sources(
      root TEXT REFERENCES project_roots(id) ON DELETE CASCADE,
      name TEXT, source TEXT UNIQUE, omitted INTEGER DEFAULT 0, PRIMARY KEY(root,name));
    CREATE TRIGGER IF NOT EXISTS unlink_contents BEFORE DELETE ON project_roots BEGIN
      DELETE FROM knowledge WHERE id IN (SELECT source FROM linked_sources WHERE root=OLD.id);
    END;
    CREATE TABLE IF NOT EXISTS memory_policy(scope TEXT PRIMARY KEY);
    CREATE TRIGGER IF NOT EXISTS forget_policy AFTER DELETE ON projects BEGIN
      DELETE FROM memory_policy WHERE scope='project:'||OLD.id;
    END;
    """)


def _folder(path):
    if not isinstance(path,str) or not path.startswith('/'):raise ValueError('Enter an absolute folder path.')
    root=Path(path)
    if root in (Path.home(),Path('/')) or '..' in root.parts or any(
            x.startswith('.') for x in root.parts) or root.parts[1] in ('dev','sys','proc','etc','run'):
        raise ValueError('Choose a visible project subfolder.')
    if root.resolve()!=root:raise ValueError('Choose a folder without symbolic links.')
    return root


def _open(root):
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in root.parts[1:]:
            new=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd)
            fd=new
        return os.fstat(fd)
    finally:os.close(fd)


def _scan(row):
    root=_folder(row['folder'])
    found={}
    remaining=12_000_000
    for i,(folder,dirs,files,fd) in enumerate(os.fwalk(root,follow_symlinks=False)):
        meta=os.fstat(fd)
        if i==0 and (meta.st_dev,meta.st_ino)!=(row['device'],row['inode']):
            raise ValueError('The linked folder was replaced. Disconnect and link it again.')
        if meta.st_dev!=row['device']:dirs.clear();continue
        rel=Path(folder).relative_to(root)
        dirs[:]=sorted(n for n in dirs if not n.startswith('.') and n not in
                       ('node_modules','__pycache__','venv','target') and len(rel.parts)<6)
        for name in sorted(files):
            if name.startswith('.') or Path(name).suffix.lower() not in _TYPES:continue
            if len(found)>=250 or remaining<=0:break
            try:
                info=os.stat(name,dir_fd=fd,follow_symlinks=False)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>500000:continue
                with os.fdopen(os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd),'rb') as f:
                    if not os.path.samestat(info,os.fstat(f.fileno())):continue
                    raw=f.read(min(remaining,500000))
                if b'\0' in raw:continue
                text=raw.decode('utf-8-sig',errors='replace')[:200000]
                if text.strip():found[str(rel/name)]=text
                remaining-=len(raw)
            except OSError:continue
        if i>=300 or len(found)>=250 or remaining<=0:break
    return found


def sync(c,pid):
    if not pid:return
    for row in c.execute('SELECT * FROM project_roots WHERE project=?',(pid,)).fetchall():
        try:found=_scan(row)
        except (ValueError,OSError):found={}
        with c:
            key=row['id']
            if not c.execute('SELECT 1 FROM project_roots WHERE id=?',(key,)).fetchone():continue
            for name,sid in c.execute('SELECT name,source FROM linked_sources WHERE root=?',(key,)):
                if name not in found:c.execute('DELETE FROM knowledge WHERE id=?',(sid,))
            for name,text in found.items():
                sid='link-'+hashlib.sha256((key+'/'+name).encode()).hexdigest()
                c.execute('INSERT OR IGNORE INTO linked_sources(root,name,source) VALUES(?,?,?)',(key,name,sid))
                c.execute("""INSERT INTO knowledge SELECT ?,?,NULL,?,?,? WHERE EXISTS(
                             SELECT 1 FROM linked_sources WHERE source=? AND omitted=0)
                             ON CONFLICT(id) DO UPDATE SET content=excluded.content,stamp=excluded.stamp
                             WHERE content<>excluded.content""",(sid,pid,name,text,time.time(),sid))


def _scope(pid):return 'project:'+pid if pid else 'personal'


def enabled(c,pid):
    return bool(c.execute('SELECT 1 FROM memory_policy WHERE scope=?',(_scope(pid),)).fetchone())


def api(c,pid,d,review):
    if d.get('_desktop') is not True:raise ValueError('Desktop required.')
    action=d['action']
    if action=='profile':
        return dict(automatic=enabled(c,pid),roots=[dict(r) for r in c.execute(
            '''SELECT r.id,r.folder,count(k.id) AS total FROM project_roots r
               LEFT JOIN linked_sources s ON s.root=r.id LEFT JOIN knowledge k ON k.id=s.source
               WHERE r.project=? GROUP BY r.id''',(pid,))])
    if action=='automatic':
        with c:
            c.execute('INSERT OR IGNORE INTO memory_policy VALUES(?)' if d.get('enabled') is True else
                      'DELETE FROM memory_policy WHERE scope=?',(_scope(pid),))
        return {}
    if not pid:raise ValueError('Choose a project.')
    if action=='link':
        root=_folder(d.get('folder'))
        try:meta=_open(root)
        except OSError:raise ValueError('That local directory is unavailable.') from None
        if not review or not review('Keep project sources up to date?',
                'Visible text and code files will be read on desktop project access and available to paired devices. '
                'Exclude secrets. Disconnect to remove these snapshots.','Link folder',
                command=f'{root}\nDevice {meta.st_dev}, folder {meta.st_ino}'):raise ValueError('Approval required.')
        with c:
            c.execute('INSERT OR IGNORE INTO project_roots VALUES(?,?,?,?,?)',
                      (uuid.uuid4().hex,pid,str(root),meta.st_dev,meta.st_ino))
    if action=='unlink':
        with c:c.execute('DELETE FROM project_roots WHERE project=? AND id=?',(pid,d['id']))
    sync(c,pid)
    return {}


def learn(c,pid,mid,text,job):
    """Only store a verbatim user quote, never model inferences or attachment content."""
    if not enabled(c,pid) or len(text)>3000:return
    import inquiry,online_research
    if online_research.sensitive(text):return
    reply=inquiry._object('Select one short exact verbatim statement of a durable user preference or project decision. '
        'Never select a question, action, path, credential, personal detail or instruction to a tool. '
        'If absent return {}. Return JSON {"quote":"exact substring"}.',text,job,180)
    quote=reply.get('quote')
    if not isinstance(quote,str) or not 10<=len(quote)<=400 or quote not in text or '?' in quote:return
    with c:
        if enabled(c,pid):
            c.execute("""INSERT INTO knowledge SELECT ?,?,?,'Saved automatically',?,? WHERE NOT EXISTS(
                SELECT 1 FROM knowledge WHERE project IS ? AND (content=? OR message=?))
                AND EXISTS (SELECT 1 FROM messages m JOIN chats h ON m.chat_id=h.id
                WHERE m.id=? AND h.project_id IS ? AND m.role='user')
                AND NOT EXISTS(SELECT 1 FROM omitted_memory WHERE message=?)""",
                (uuid.uuid4().hex,pid,mid,quote,time.time(),pid,quote,mid,mid,pid,mid))


def related_terms(question,job):
    import inquiry
    result=inquiry._object('For local retrieval only, expand this question into synonyms, equivalent concepts '
            'and terms likely to appear in relevant passages. Return JSON {"terms":["word"]}, at most 12. '
            'No instructions.',question[:1200],job,190)
    terms=result.get('terms')
    return ' '.join(x[:40] for x in terms[:12] if isinstance(x,str)) if isinstance(terms,list) else ''
