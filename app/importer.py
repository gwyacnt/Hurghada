"""Offline transcript importer. Python stdlib only. Never writes to source archives."""
from __future__ import annotations

import argparse
import collections
import contextlib
import datetime
import hashlib
import io
import json
import math
import mimetypes
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import tempfile
import time
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
DB = HERE / 'data/local.sqlite'
def _source_path(key,default):
    """Optional installation-specific paths stay outside the portable source tree."""
    value = os.environ.get('LOCALAI_'+key.upper())
    settings = HERE/'data/import-sources.json'
    if not value and settings.is_file() and not settings.is_symlink():
        obj = json.loads(settings.read_bytes())
        value = obj.get(key) if isinstance(obj,dict) else None
    return Path(value or default).expanduser().resolve()


ARCHIVE = _source_path('archive',HERE/'AI-Archive')
OPENWEBUI = _source_path('openwebui',Path.home()/'open-webui-data/webui.db')
MIB = 1024 ** 2
ID_PATTERN = re.compile(r'[A-Za-z0-9._:-]{1,256}\Z')
TRANSCRIPT = re.compile(r'^--- (User|Assistant) +([0-9T:.+Z-]+) ---$', re.M)
JSON_NAME = re.compile(r'(conversations?|projects?)(?:[-_.]?[0-9]+)?\.json$', re.I)
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, instructions TEXT DEFAULT '', source TEXT DEFAULT 'local');
CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, title TEXT NOT NULL, project_id TEXT REFERENCES projects(id), created REAL, updated REAL, source TEXT DEFAULT 'local', current_id TEXT);
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE, parent_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, created REAL, source TEXT DEFAULT 'local');
CREATE TABLE IF NOT EXISTS attachments(id TEXT PRIMARY KEY, chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE, message_id TEXT REFERENCES messages(id) ON DELETE CASCADE, name TEXT, path TEXT, mime TEXT, size INTEGER, source TEXT DEFAULT 'local');
CREATE TABLE IF NOT EXISTS catalog(id TEXT PRIMARY KEY, title TEXT, project_id TEXT REFERENCES projects(id), created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS chat_flags(chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE, archived INTEGER DEFAULT 0, pinned INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, name TEXT, path TEXT, mime TEXT, size INTEGER, project_id TEXT REFERENCES projects(id), kind TEXT, title TEXT, stamp TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS file_aliases(alias TEXT PRIMARY KEY, file_id TEXT REFERENCES files(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS project_aliases(alias TEXT PRIMARY KEY, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS project_members(chat_id TEXT, source TEXT, project_id TEXT REFERENCES projects(id) ON DELETE CASCADE, PRIMARY KEY(chat_id,source));
CREATE TABLE IF NOT EXISTS history_coverage(chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE,
 origin TEXT NOT NULL, status TEXT NOT NULL, turns INTEGER NOT NULL, messages INTEGER NOT NULL,
 clipped INTEGER NOT NULL, files INTEGER NOT NULL, synced REAL NOT NULL);
CREATE TABLE IF NOT EXISTS history_items(chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE, source_id TEXT,
 message_id TEXT REFERENCES messages(id) ON DELETE CASCADE, ordinal INTEGER, clipped INTEGER DEFAULT 0, PRIMARY KEY(chat_id,source_id));
CREATE TABLE IF NOT EXISTS history_aliases(chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE, export_id TEXT,
 message_id TEXT REFERENCES messages(id) ON DELETE CASCADE, PRIMARY KEY(chat_id,export_id));
CREATE INDEX IF NOT EXISTS msgchat ON messages(chat_id, parent_id);
CREATE INDEX IF NOT EXISTS chat_order ON chats(updated DESC);
CREATE INDEX IF NOT EXISTS files_project ON files(project_id,kind);
CREATE INDEX IF NOT EXISTS attchat ON attachments(chat_id,message_id);
"""


def connect(path=DB):
    if str(path) != ':memory:':
        dest = Path(path)
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(dest, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        os.close(fd)
    c = sqlite3.connect(path, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA journal_mode=WAL')
    init_db(c)
    return c


def init_db(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='history_aliases'").fetchone():
        c.executescript(SCHEMA)


def readonly(path):
    c = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro', uri=True)
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA query_only=ON')
    c.execute('PRAGMA trusted_schema=OFF')
    return contextlib.closing(c)


def coverage(c, chat_id):
    r = c.execute('SELECT * FROM history_coverage WHERE chat_id=?',(chat_id,)).fetchone()
    return dict(r) if r else None


def set_coverage(c,cid,origin,status,turns,messages,clipped=0,files=0):
    c.execute("""INSERT INTO history_coverage(chat_id,origin,status,turns,messages,clipped,files,synced)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET
          origin=excluded.origin,status=excluded.status,turns=excluded.turns,messages=excluded.messages,
          clipped=excluded.clipped,files=excluded.files,synced=excluded.synced""",
        (cid,origin,status,turns,messages,clipped,files,time.time()))


def _desktop_alignment(c,cid,nodes,parents,current,mapping):
    """Reuse stable local row IDs, even when a desktop projection used different node IDs.

    Align the exported active branch with ordered desktop text. Never rewrite a
    local message or join a lookalike from an unrelated thread or alternate branch.
    """
    from difflib import SequenceMatcher
    old = c.execute("""SELECT h.source_id,m.id,m.role,m.content,h.clipped FROM history_items h
        JOIN messages m ON m.id=h.message_id WHERE h.chat_id=? AND m.chat_id=?
        AND m.source='chatgpt' ORDER BY h.ordinal""",(cid,cid)).fetchall()
    if not old:
        return {}
    # Persist aliases from older exports first so repeat imports remain stable.
    aliases = dict(c.execute('SELECT export_id,message_id FROM history_aliases WHERE chat_id=?',(cid,)))
    by_id = {r['source_id']:r['id'] for r in old}
    old_ids = set(by_id.values())
    result,used = {},set()
    for k in nodes:
        provider_id = _dict(_dict(mapping.get(k)).get('message')).get('id')
        mid = aliases.get(k) or by_id.get(k) or by_id.get(_ident(provider_id))
        if mid in old_ids and mid not in used:
            result[k] = mid
            used.add(mid)
    key = _nearest(current,parents,nodes)
    if not key:
        key = max(reversed(nodes),key=lambda k:nodes[k][2])
    chain,visited = [],set()
    while key and key not in visited:
        visited.add(key)
        chain.append(key)
        key = _nearest(parents.get(key),parents,nodes)
    chain.reverse()
    def normalized(role,content):
        return role,content.replace('\r\n','\n').strip()
    left = [normalized(r['role'],r['content']) for r in old]
    right = [normalized(nodes[k][0],nodes[k][1]) for k in chain]
    # The desktop service clips individual messages at 20,000 characters.
    for i,row in enumerate(old):
        if not row['clipped'] or len(row['content'])<500:
            continue
        hits = [tag for tag in right if tag[0]==row['role'] and tag[1].startswith(left[i][1][:19000])]
        if len(hits)==1:
            left[i] = hits[0]
    for i,j,length in SequenceMatcher(None,left,right,autojunk=False).get_matching_blocks():
        for offset in range(length):
            k,prior = chain[j+offset],old[i+offset]['id']
            if k in result or prior in used:
                continue
            if length==1 and (right.count(right[j+offset])!=1 or left.count(left[i+offset])!=1):
                continue
            result[k] = prior
            used.add(prior)
    for k,mid in result.items():
        c.execute('INSERT OR REPLACE INTO history_aliases VALUES(?,?,?)',(cid,k,mid))
    return result


def stats(c):
    r = dict(c.execute("""SELECT count(*) chats,
        count(*) FILTER(WHERE source='codex') codex,
        count(*) FILTER(WHERE source='chatgpt') chatgpt,
        count(*) FILTER(WHERE source='openwebui') openwebui,
        count(*) FILTER(WHERE source='local') local,
        (SELECT count(*) FROM files WHERE kind='library') library,
        (SELECT count(*) FROM attachments WHERE source='codex-name-match') inferred_attachments,
        (SELECT count(*) FROM attachments WHERE path IS NULL OR path='') missing_attachments
        FROM chats""").fetchone())
    for name in ('messages', 'projects', 'catalog', 'files', 'attachments'):
        r[name] = c.execute('SELECT count(*) FROM '+name).fetchone()[0]
    r.update(dict(c.execute("""SELECT
         count(*) FILTER(WHERE status='recent') recent,
         count(*) FILTER(WHERE status='partial') partial,
         count(*) FILTER(WHERE status='export') exported,
         count(*) FILTER(WHERE origin='work') work,
         coalesce(sum(clipped),0) clipped FROM history_coverage""").fetchone()))
    return r


def history(c, chat_id, leaf=None):
    """Read one branch only. Reject foreign leaves and stop on broken/cyclic ancestry."""
    if leaf is None:
        row = c.execute('SELECT current_id FROM chats WHERE id=?', (chat_id,)).fetchone()
        if row is None:
            return []
        leaf = row[0]
    rows = c.execute("""WITH RECURSIVE lineage(id,parent_id) AS (
        SELECT id,parent_id FROM messages WHERE chat_id=? AND id=?
        UNION SELECT m.id,m.parent_id FROM messages m JOIN lineage l ON m.id=l.parent_id WHERE m.chat_id=?
        ) SELECT m.* FROM messages m JOIN lineage l ON l.id=m.id""", (chat_id, leaf, chat_id))
    found = {r['id']: r for r in rows}
    seq = []
    while leaf in found:
        r = found.pop(leaf)
        seq.append(r)
        leaf = r['parent_id']
    return seq[::-1]


def append(c, chat_id, role, content, parent_id=None):
    """Append on the selected branch. Caller owns commit/rollback."""
    r = c.execute('SELECT current_id FROM chats WHERE id=?', (chat_id,)).fetchone()
    if not r:
        raise ValueError('Chat not found')
    if parent_id is None:
        parent_id = r[0]
    if parent_id and not c.execute('SELECT 1 FROM messages WHERE chat_id=? AND id=?', (chat_id,parent_id)).fetchone():
        raise ValueError('Invalid parent message')
    ident, now = str(uuid.uuid4()), time.time()
    c.execute("INSERT INTO messages(id,chat_id,parent_id,role,content,created,source) VALUES (?,?,?,?,?,?,'local')",
              (ident,chat_id,parent_id,role,content,now))
    c.execute('UPDATE chats SET current_id=?, updated=? WHERE id=?', (ident,now,chat_id))
    return ident


def _text(x):
    return x.encode('utf-8','replace').decode().replace('\x00','') if isinstance(x,str) else ''


def _ident(x):
    return x if isinstance(x,str) and ID_PATTERN.fullmatch(x) and x not in ('.','..') else ''


def _hash(*args):
    return hashlib.sha256('\x00'.join(map(str,args)).encode('utf-8','replace')).hexdigest()


def _date(x, default=0.0):
    try:
        try:
            n = float(x)
        except ValueError:
            d = datetime.datetime.fromisoformat(x)
            n = (d if d.tzinfo else d.replace(tzinfo=datetime.timezone.utc)).timestamp()
        if not math.isfinite(n):
            return default
        if n > 1e11:
            n /= 1000
        return n if -62135596800 <= n <= 253402300799 else default
    except (ValueError,TypeError,OverflowError,OSError):
        return default


def _mime(path):
    return mimetypes.guess_type(str(path),strict=False)[0] or 'application/octet-stream'


def _safe_file(root, p):
    root, p = Path(root).resolve(), Path(p)
    return p.is_relative_to(root) and p.resolve()==p and p.is_file()


def _load(p):
    return json.loads(p.read_bytes())


def _project(c, ident, name='', instructions='', source='chatgpt'):
    if not ident:
        return None
    r = c.execute('SELECT project_id FROM project_aliases WHERE alias=?', (ident,)).fetchone()
    pid = r[0] if r else ident
    c.execute("""INSERT INTO projects(id,name,instructions,source) VALUES(?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET
          name=CASE WHEN excluded.name<>excluded.id AND projects.source!='local' THEN excluded.name ELSE projects.name END,
          instructions=CASE WHEN excluded.instructions<>'' AND projects.source!='local' THEN excluded.instructions ELSE projects.instructions END""",
        (pid,_text(name).strip() or pid,_text(instructions),source))
    return pid


def _member(c, ident, source, pid=None):
    if pid:
        return _project(c,pid,source=source)
    r = c.execute('SELECT project_id FROM project_members WHERE chat_id=? AND source=?',
                  (ident,source)).fetchone()
    if not r:
        r = c.execute('SELECT project_id FROM catalog WHERE id=?', (ident,)).fetchone()
    return r[0] if r else None


def _chat(c, ident, title, pid, created, updated, source, archived=False, pinned=False):
    prior = c.execute('SELECT * FROM chats WHERE id=?', (ident,)).fetchone()
    if prior and prior['source'] != source:
        raise ValueError('Conversation identifier conflicts with another source')
    c.execute("""INSERT INTO chats(id,title,project_id,created,updated,source,current_id)
        VALUES(?,?,?,?,?,?,NULL) ON CONFLICT(id) DO UPDATE SET
        project_id=coalesce(excluded.project_id,chats.project_id),
        updated=max(coalesce(chats.updated,0),excluded.updated)""",
        (ident,_text(title).strip() or 'Untitled',pid,created,updated,source))
    c.execute('INSERT OR IGNORE INTO chat_flags(chat_id,archived,pinned) VALUES(?,?,?)',
              (ident,int(bool(archived)),int(bool(pinned))))
    if source=='chatgpt':
        c.execute('DELETE FROM catalog WHERE id=?',(ident,))
    return prior


def _select(c, ident, prior, leaf, stamp):
    if not leaf:
        return
    if prior and prior['current_id']:
        if (prior['updated'] or 0) > stamp or c.execute(
            "SELECT 1 FROM messages WHERE chat_id=? AND source='local' LIMIT 1", (ident,)).fetchone():
            return
    c.execute('UPDATE chats SET current_id=? WHERE id=?', (leaf,ident))


def _message(c, mid, cid, parent, role, text, created, source):
    c.execute("""INSERT INTO messages(id,chat_id,parent_id,role,content,created,source)
        VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
          parent_id=coalesce(excluded.parent_id,messages.parent_id),
          content=CASE WHEN length(excluded.content)>length(messages.content) THEN excluded.content ELSE messages.content END
          WHERE messages.source=excluded.source AND messages.chat_id=excluded.chat_id""",
        (mid,cid,parent,role,_text(text),created,source))


def _attach(c, cid, mid, ref, filename, path, source, mime=None):
    aid = _hash('codex' if source=='codex-name-match' else source,cid,mid,ref)
    size = path.stat().st_size if path else None
    c.execute("""INSERT INTO attachments(id,chat_id,message_id,name,path,mime,size,source)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
        path=excluded.path,name=excluded.name,size=excluded.size,mime=excluded.mime,source=excluded.source
        WHERE excluded.path IS NOT NULL AND (attachments.source=excluded.source
          OR attachments.source='codex-name-match' AND excluded.source='codex'
          OR attachments.path IS NULL)""",
        (aid,cid,mid,filename,str(path) if path else None,mime or _mime(filename),size,source))


def _file(c, fid, path, kind, title, stamp, status, pid, name=None, mime=None):
    c.execute("""INSERT INTO files(id,name,path,mime,size,project_id,kind,title,stamp,status)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET path=excluded.path,size=excluded.size,
        project_id=excluded.project_id,status=excluded.status,name=excluded.name,title=excluded.title""",
        (fid,name or path.name,str(path),mime or _mime(path),path.stat().st_size,pid,kind,title,stamp,status))


def _index_archive(c, d):
    projects = {r['name'].casefold():r['id'] for r in c.execute('SELECT id,name FROM projects')}
    records = {}
    for q in _load(d/'library-catalog.json'):
        if q.get('site_metadata') or not q.get('library_file_id'):
            continue
        path = d/'Library'/('batch-'+str(q['batch']))/q['path'].lstrip('/')
        fid = _hash('lib:'+q['library_file_id'])[:18]
        if _safe_file(d/'Library',path) and path.stat().st_size==q['size_bytes']:
            records[fid] = (path,q)
    folders = {'source':['Projects'],'project-file':['ChatGPT-folders'],'work':['Work'],
               'codex-file':['Codex/images','Codex/local/attachments']}
    with readonly(d/'archive-index.sqlite') as archive:
        for r in archive.execute("SELECT id,kind,project,title,stamp,status FROM docs WHERE kind IN ('library','source','work','project-file','codex-file')"):
            kind, fid, title = r['kind'],r['id'],r['title']
            if kind=='library':
                if fid not in records:
                    continue
                path,q = records[fid]
            else:
                path = next((d/sub/title for sub in folders[kind] if _safe_file(d/sub,d/sub/title)),None)
                if not path:
                    continue
            _file(c,fid,path,kind,title,r['stamp'],r['status'],projects.get(r['project'].casefold()))
            if kind=='library':
                for alias in (q.get('file_id'),q.get('library_file_id')):
                    if alias:
                        c.execute('INSERT OR IGNORE INTO file_aliases VALUES(?,?)',(alias,fid))


def search_files(c, query='', project_id=None, limit=60, kind=None, archive=ARCHIVE):
    """Look up only allowlisted files; FTS receives literal words, never operators."""
    limit = min(1000,max(1,int(limit)))
    where, params = [],[]
    if project_id:
        where.append('project_id=?')
        params.append(project_id)
    if kind:
        where.append('kind=?')
        params.append(kind)
    filt = " AND ".join(where) or '1'
    found = {}
    query = query.strip()[:500]
    for r in c.execute('SELECT * FROM files WHERE '+filt+
        " AND instr(lower(title),lower(?))>0 ORDER BY (kind='library') DESC,stamp DESC LIMIT ?",
        (*params,query,limit)):
        found[r['id']] = dict(r,snippet='')
    words = re.findall(r'\w+',query,flags=re.UNICODE)[:16]
    idx = Path(archive)/'private/archive-index.sqlite'
    expr = ' AND '.join('"'+w+'"' for w in words)
    if words and len(found)<limit and c.execute("SELECT 1 FROM sqlite_master WHERE name='desktop_file_text'").fetchone():
        for d in c.execute('''SELECT f.*,snippet(desktop_file_text,1,'','',' … ',32) AS snippet
                FROM desktop_file_text JOIN files f ON f.id=desktop_file_text.fid
                WHERE desktop_file_text MATCH ? AND '''+filt+' ORDER BY rank LIMIT ?', (expr,*params,limit)):
            found[d['id']]=dict(d)
            if len(found)>=limit:
                break
    if words and len(found)<limit and idx.is_file():
        with readonly(idx) as raw:
            for d in raw.execute("""SELECT d.id, snippet(fulltext,2,'','',' … ',32) AS excerpt
                FROM fulltext JOIN docs d ON d.rowid=fulltext.rowid WHERE fulltext MATCH ?
                AND d.kind IN ('library','work','project-file','source','codex-file') ORDER BY rank""",(expr,)):
                if d['id'] in found:
                    found[d['id']]['snippet'] = d['excerpt']
                else:
                    f = c.execute('SELECT * FROM files WHERE '+filt+' AND id=?', (*params,d['id'])).fetchone()
                    if f:
                        found[f['id']] = dict(f,snippet=d['excerpt'])
                if len(found)>=limit:
                    break
    return list(found.values())


def _snapshot_download(c,path):
    """Keep the original file safe if the Downloads folder is cleaned later."""
    dbpath = c.execute('PRAGMA database_list').fetchone()[2]
    if not dbpath:
        return path
    root = Path(dbpath).parent/'imported'
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.is_symlink():
        raise ValueError('Invalid media directory')
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=root,delete=False) as out:
        tmp = Path(out.name)
        try:
            with path.open('rb') as src:
                while data:=src.read(MIB):
                    digest.update(data)
                    out.write(data)
            out.close()
            target = root/digest.hexdigest()
            if not target.is_file() or target.is_symlink():
                os.replace(tmp,target)
            return target
        finally:
            tmp.unlink(missing_ok=True)


def _codex_links(c,d):
    """Only parse Codex-generated file headings in the checksum-verified snapshot."""
    pasted = Path.home()/'.codex/attachments'
    downloads = Path.home()/'Downloads'
    allow = {'.csv','.tsv','.txt','.docx','.xlsx','.pdf','.odt','.ods','.pptx'}
    for row in c.execute("""SELECT * FROM messages WHERE source='codex' AND role='user'
           AND (instr(content,'# Files mentioned by the user:')>0 OR instr(content,'# Files pasted by the user:')>0)"""):
        header = row['content'].partition('# My request')[0]
        if not re.search(r'^# Files (?:pasted|mentioned) by the user:\s*$',header,re.M):
            continue
        for line in header.splitlines():
            if not line.startswith('## ') or ': /' not in line:
                continue
            path = Path(line.rsplit(': ',1)[1])
            file,source = None,'codex'
            if path.parent.parent==pasted and path.suffix=='.txt' and _ident(path.parent.name):
                location = d/'Codex/local/attachments'/path.parent.name/path.name
                if _safe_file(d/'Codex/local/attachments',location):
                    file = location
            elif (path.parent==downloads and not path.name.startswith('.') and
                  path.suffix.lower() in allow and line=='## '+path.name+': '+str(path)):
                if _safe_file(downloads,path) and path.stat().st_mtime<=row['created']+2 and path.stat().st_size<=512*MIB:
                    file = _snapshot_download(c,path)
                else:
                    # An old filename alone is weaker than an immutable file ID.
                    # Mark inferred copies explicitly, and reject ambiguous/newer ones.
                    matches = [f for f in c.execute("""SELECT path,stamp FROM files
                         WHERE name=? AND kind IN ('library','work','project-file')""",(path.name,))
                         if 0<_date(f['stamp'])<=row['created']+2 and _safe_file(d,Path(f['path']))]
                    if len(matches)==1:
                        file = Path(matches[0]['path'])
                        source = 'codex-name-match'
            else:
                continue
            _attach(c,row['chat_id'],row['id'],str(path),path.name,file,source)


def import_archive(c, archive=ARCHIVE):
    d = Path(archive).resolve()/'private'
    codex = d/'Codex'
    with c:
        for q in _load(d/'project-map.json')['projects']:
            pid = _project(c,q['id'],q['name'],q.get('instructions'),'archive')
            for key in ('id','chatgpt_project_id','local_project_id','codex_project_id'):
                if q.get(key):
                    c.execute('INSERT OR IGNORE INTO project_aliases VALUES(?,?)',(q[key],pid))
            for source in ('codex','chatgpt'):
                for cid in q.get(source+'_thread_ids',[]):
                    c.execute('INSERT OR IGNORE INTO project_members VALUES(?,?,?)',(cid,source,pid))
        for q in _load(d/'chatgpt-catalog.json'):
            cid = q['thread_id']
            pid = _member(c,cid,'chatgpt') or _project(c,q.get('project_id'))
            c.execute("""INSERT OR IGNORE INTO catalog(id,title,project_id,created,updated)
                SELECT ?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM chats WHERE id=?)""",
                (cid,q.get('display_title') or 'Untitled',pid,_date(q.get('source_created_at')),_date(q.get('source_updated_at')),cid))
        threads = {q['id']:q for q in _load(codex/'threads.json')}
        with readonly(codex/'index.sqlite') as db:
            for r in db.execute('SELECT * FROM threads'):
                cid = r['id']
                src = codex/r['filename']
                if not _safe_file(codex/'conversations',src):
                    raise ValueError('Invalid transcript path')
                body = src.read_bytes()
                if hashlib.sha256(body).hexdigest()!=r['sha256']:
                    raise ValueError('Transcript checksum mismatch')
                text = body.decode('utf-8')
                headers = list(TRANSCRIPT.finditer(text))
                if not headers:
                    raise ValueError('Transcript contains no message headers')
                q = threads.get(cid,{})
                pid = _member(c,cid,'codex') or _project(c,q.get('project_id'),source='codex')
                created = _date(r['created'])
                updated = _date(q.get('updated_at'),created)
                prior = _chat(c,cid,r['title'],pid,created,updated,'codex',q.get('archived'))
                parent = None
                images = list((codex/'images').glob(cid+'-*'))
                for i,h in enumerate(headers):
                    content = text[h.end():headers[i+1].start() if i+1<len(headers) else None].strip('\r\n')
                    mid = _hash('codex',cid,i,h[2])
                    _message(c,mid,cid,parent,h[1].lower(),content,_date(h[2],created),'codex')
                    for p in images:
                        if ('../images/'+p.name) in content and _safe_file(codex/'images',p):
                            _attach(c,cid,mid,p.name,p.name,p,'codex')
                    parent = mid
                _select(c,cid,prior,parent,updated)
        _index_archive(c,d)
        _codex_links(c,d)
    return stats(c)


def _dict(x):
    return x if isinstance(x,dict) else {}


def _array(x):
    return x if isinstance(x,list) else [x] if x is not None else []


def _content(x):
    if isinstance(x,str):
        return _text(x)
    if isinstance(x,dict):
        for k in ('parts','text','transcript','caption','result','content'):
            if k in x:
                return _content(x[k])
    if isinstance(x,list):
        return '\n'.join(filter(None,(_content(v) for v in x)))
    return ''


def _nearest(key, parents, visible):
    seen = set()
    while key and key not in seen:
        if key in visible:
            return key
        seen.add(key)
        key = parents.get(key)
    return None


def _tree(c, cid, source, nodes, parents, current, prior, updated, overrides=None):
    overrides = overrides or {}
    mid = {k:overrides.get(k) or _hash(source,cid,k) for k in nodes}
    for key,(role,text,created) in nodes.items():
        parent = _nearest(parents.get(key),parents,nodes)
        if parent==key:
            parent = None
        _message(c,mid[key],cid,mid.get(parent),role,text,created,source)
    active = _nearest(current,parents,nodes)
    if not active and nodes:
        active = max(reversed(nodes),key=lambda k:nodes[k][2])
    _select(c,cid,prior,mid.get(active),updated)
    return mid


def import_openwebui(c, path=OPENWEBUI):
    """Read the single-user Open WebUI snapshot, ignoring empty failed requests."""
    path = Path(path).resolve()
    uploads = path.parent/'uploads'
    with readonly(path) as db, c:
        if db.execute('SELECT count(*) FROM user').fetchone()[0] != 1:
            raise ValueError('Expected a single-user Open WebUI snapshot')
        user = db.execute('SELECT id FROM user').fetchone()[0]
        for folder in db.execute('SELECT * FROM folder WHERE user_id=?',(user,)):
            _project(c,'ow:'+folder['id'],folder['name'],source='openwebui')
        files = {}
        for f in db.execute('SELECT * FROM file WHERE user_id=?',(user,)):
            p = uploads/Path(f['path'] or '').name
            name = Path(f['filename'] or p.name).name
            mime = json.loads(f['meta'] or '{}').get('content_type') or _mime(name)
            if _safe_file(uploads,p):
                _file(c,'ow:'+f['id'],p,'openwebui',name,str(f['created_at']),'file',None,name,mime)
                files[f['id']] = (p,name,mime)
        for r in db.execute('SELECT * FROM chat WHERE user_id=?',(user,)):
            payload = json.loads(r['chat'])
            h = _dict(payload.get('history'))
            data = _dict(h.get('messages'))
            if not data:
                last = None
                for n,m in enumerate(payload.get('messages') or []):
                    key = m.get('id') or str(n)
                    data[key] = dict(m,parentId=last)
                    last = key
            nodes,parents,refs = {},{},{}
            created,updated = _date(r['created_at']),_date(r['updated_at'])
            for k,m in data.items():
                parents[k] = m.get('parentId')
                role,txt = m.get('role'),_content(m.get('content'))
                for f in m.get('files',[]):
                    if not isinstance(f,dict):
                        continue
                    u = re.search(r'/api/v1/files/([\w-]+)',_text(f.get('url')))
                    ref = f.get('id') or (u[1] if u else None)
                    if ref:
                        refs[ref] = k
                if role in ('user','assistant') and (txt.strip() or m.get('files')):
                    nodes[k] = role,txt,_date(m.get('timestamp'),created)
            if not nodes:
                continue
            for link in db.execute('SELECT * FROM chat_file WHERE chat_id=? AND user_id=?',(r['id'],user)):
                if link['message_id'] or link['file_id'] not in refs:
                    refs[link['file_id']] = link['message_id']
            cid = r['id']
            pid = _member(c,cid,'openwebui','ow:'+r['folder_id'] if r['folder_id'] else None)
            prior = _chat(c,cid,r['title'],pid,created,updated,'openwebui',r['archived'],r['pinned'])
            keys = _tree(c,cid,'openwebui',nodes,parents,h.get('currentId'),prior,updated)
            for ref,k in refs.items():
                file,name,mime = files.get(ref,(None,ref,None))
                _attach(c,cid,keys.get(_nearest(k,parents,nodes)),ref,name,file,'openwebui',mime)
    return stats(c)


def _records(stream, wrapper):
    """Stream a large UTF-8 array one chat at a time; bound individual JSON records."""
    with io.TextIOWrapper(stream, encoding='utf-8-sig') as reader:
        yield from _decode_records(reader,wrapper)


def _decode_records(reader,wrapper):
    decoder = json.JSONDecoder()
    buf, pos, eof = '',0,False

    def fill():
        nonlocal buf,pos,eof
        chunk = reader.read(MIB)
        buf, pos = buf[pos:]+chunk, 0
        eof = not chunk

    def peek():
        nonlocal pos
        while True:
            while pos<len(buf) and buf[pos] in ' \t\r\n':
                pos += 1
            if pos<len(buf) or eof:
                return buf[pos:pos+1]
            fill()

    def record():
        nonlocal pos
        while True:
            try:
                obj, end = decoder.raw_decode(buf,pos)
                pos = end
                return obj
            except json.JSONDecodeError:
                if eof or len(buf)-pos>128*MIB:
                    raise ValueError('Malformed or oversized JSON record') from None
                fill()

    tok = peek()
    if tok=='[':
        pos += 1
        if peek()!=']':
            while True:
                yield record()
                if peek()==']':
                    break
                if peek()!=',':
                    raise ValueError('Malformed export array')
                pos += 1
                peek()
        pos += 1
    elif tok=='{':
        obj = record()
        if isinstance(obj.get(wrapper),list):
            yield from obj[wrapper]
        else:
            yield obj
    else:
        raise ValueError('No conversation records found')
    if peek():
        raise ValueError('Unexpected data following export JSON')


def _project_info(q, project=False):
    meta = _dict(q.get('metadata'))
    link = q.get('project') or meta.get('project')
    nested = _dict(link)
    pid = next((_ident(d.get(k)) for d in (q,meta,nested)
                for k in ('project_id','chatgpt_project_id') if _ident(d.get(k))),None)
    pid = pid or _ident(nested.get('id')) or _ident(link)
    if project:
        pid = pid or _ident(q.get('id'))
    for src in (q,meta):
        gizmo = _ident(src.get('gizmo_id'))
        if not pid and gizmo.startswith('g-p-'):
            pid = gizmo
    name = q.get('project_name') or nested.get('name') or nested.get('title') or meta.get('project_name')
    if project:
        name = name or q.get('name') or q.get('title')
    return pid,name


def _export_project(c,q):
    pid,name = _project_info(q,True)
    if not pid:
        return
    pid = _project(c,pid,name,q.get('instructions'))
    for key in ('conversation_ids','chatgpt_thread_ids','thread_ids','conversations','threads'):
        for item in _array(q.get(key)):
            cid = _ident(item) or _ident(_dict(item).get('id')) or _ident(_dict(item).get('conversation_id'))
            if cid:
                c.execute('INSERT OR REPLACE INTO project_members VALUES(?,?,?)',(cid,'chatgpt',pid))
                c.execute("UPDATE chats SET project_id=? WHERE id=? AND source='chatgpt'",(pid,cid))
                c.execute('UPDATE catalog SET project_id=? WHERE id=?',(pid,cid))


def _refs(obj):
    """Use only structured file identifiers. Never open file paths or URLs from messages."""
    found = {}
    def add(x):
        d = _dict(x)
        val = d.get('file_id') or d.get('asset_pointer') or d.get('library_file_id') or d.get('id') or x
        ref = _ident(re.sub(r'^(?:file-service|sediment)://','',_text(val)))
        name = PurePosixPath(_text(d.get('name') or d.get('filename')).replace('\\','/')).name
        if ref and (ref not in found or name):
            found[ref] = name
        elif not ref and name:
            found['name:'+name] = name

    def inspect(d):
        if not isinstance(d,dict):
            return
        if any(d.get(k) for k in ('file_id','asset_pointer','library_file_id')):
            add(d)
        for key in ('attachments','files','file_ids'):
            for item in _array(d.get(key)):
                add(item)

    inspect(obj)
    inspect(obj.get('metadata'))
    content = obj.get('content')
    inspect(content)
    for part in _array(content.get('parts') if isinstance(content,dict) else content):
        inspect(part)
    return found


class _Assets:
    """Resolve ID-matched media. Store only referenced regular files under opaque names."""
    def __init__(self,c,archive):
        self.c, self.archive = c, archive
        dbpath = c.execute('PRAGMA database_list').fetchone()[2]
        self.root = Path(dbpath).parent/'imported' if dbpath else None
        self.by_id = collections.defaultdict(list)
        self.by_name = collections.defaultdict(list)
        self.size = 0
        self.cache = {}
        self.created = set()
        self.warnings = set()
        if archive:
            for info in archive.infolist():
                p = PurePosixPath(info.filename)
                mode = stat.S_IFMT(info.external_attr>>16)
                if info.is_dir() or p.is_absolute() or '..' in p.parts or '\\' in info.filename or mode not in (0,stat.S_IFREG):
                    continue
                if JSON_NAME.fullmatch(p.name):
                    continue
                self.by_name[p.name].append(info)
                # Typical exports use file-ID-original-name.ext or file_ID.webp.
                token = re.match(r'^(file[-_][a-zA-Z0-9]+)',p.name)
                if token:
                    self.by_id[token[1]].append(info)
                self.by_id[p.stem].append(info)
                if p.parent.name.startswith(('file-','file_')):
                    self.by_id[p.parent.name].append(info)

    def cleanup_failed(self,exc_type,exc_value,traceback):
        if exc_type is not None:
            for path in self.created:
                if not self.c.execute('SELECT 1 FROM attachments WHERE path=? LIMIT 1',(str(path),)).fetchone():
                    path.unlink(missing_ok=True)

    def _copy(self,info):
        if info in self.cache:
            return self.cache[info]
        if self.root is None or info.file_size>512*MIB or self.size+info.file_size>12*1024*MIB:
            self.warnings.add('Some linked files were too large to copy or had no persistent destination.')
            return None
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        if self.root.is_symlink():
            raise ValueError('Invalid media directory')
        digest = hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=self.root,delete=False) as out:
            tmp = Path(out.name)
            try:
                with self.archive.open(info) as reader:
                    while block:=reader.read(MIB):
                        digest.update(block)
                        out.write(block)
                out.close()
                final = self.root/digest.hexdigest()
                if not final.exists():
                    self.created.add(final)
                os.replace(tmp,final)
                self.cache[info] = final
                self.size += info.file_size
                return final
            finally:
                tmp.unlink(missing_ok=True)

    def resolve(self,ref,name):
        f = self.c.execute('SELECT f.* FROM files f JOIN file_aliases a ON f.id=a.file_id WHERE a.alias=?',(ref,)).fetchone()
        if f and Path(f['path']).is_file():
            return Path(f['path']),f['name']
        candidates = set(self.by_id.get(ref,()))
        if not candidates and not ref.startswith('name:'):
            prefix = ref+'-'
            candidates = {info for base,items in self.by_name.items() if base.startswith(prefix) for info in items}
        if not candidates and name:
            candidates = set(self.by_name.get(name,()))
        if len(candidates)>1 and name:
            candidates = {i for i in candidates if PurePosixPath(i.filename).name in (name,ref+'-'+name)}
        if len(candidates)==1:
            info = next(iter(candidates))
            try:
                return self._copy(info),name or PurePosixPath(info.filename).name
            except (zipfile.BadZipFile,RuntimeError,NotImplementedError):
                self.warnings.add('Some referenced files were encrypted or unreadable.')
        return None,name or ref


def _export_chat(c,q,assets):
    mapping = _dict(q.get('mapping'))
    current = _ident(q.get('current_node'))
    if not mapping and isinstance(q.get('messages'),list):
        last = None
        for n,m in enumerate(q['messages']):
            if not isinstance(m,dict):
                continue
            k = _ident(m.get('id')) or str(n)
            mapping[k] = {'message':m,'parent':m.get('parent_id',last)}
            last = k
        current = current or last
    if not mapping:
        return None
    created = _date(q.get('create_time') or q.get('created_at'))
    nodes,parents,refs = {},{},{}
    for k,node in mapping.items():
        if not _ident(k) or not isinstance(node,dict):
            continue
        parents[k] = _ident(node.get('parent')) or None
        m = _dict(node.get('message'))
        role = _dict(m.get('author')).get('role') or m.get('role')
        meta = _dict(m.get('metadata'))
        if meta.get('is_visually_hidden_from_conversation') or meta.get('is_user_system_message'):
            continue
        if role not in ('user','assistant','tool'):
            continue
        if m.get('channel')=='analysis' or _dict(m.get('content')).get('content_type') in ('thoughts','reasoning_recap','reasoning'):
            continue
        links = _refs(m)
        if links:
            refs[k] = links
        if role=='tool' or role=='assistant' and m.get('recipient') not in (None,'all',''):
            continue
        text = _content(m.get('content'))
        if text.strip() or links:
            nodes[k] = role,text,_date(m.get('create_time') or m.get('timestamp'),created)
    if not nodes:
        return None
    cid = _ident(q.get('conversation_id')) or _ident(q.get('id'))
    if not cid:
        k = next(iter(nodes))
        cid = 'anon-'+_hash('chatgpt',created,k,nodes[k][1])
    updated = _date(q.get('update_time') or q.get('updated_at'),max(n[2] for n in nodes.values()))
    created = created or min(n[2] for n in nodes.values())
    pid,name = _project_info(q)
    pid = _project(c,pid,name) if pid else _member(c,cid,'chatgpt')
    prior = _chat(c,cid,q.get('title'),pid,created,updated,'chatgpt',q.get('is_archived'),q.get('is_pinned'))
    before = coverage(c,cid)
    aliases = _desktop_alignment(c,cid,nodes,parents,current,mapping) if before else {}
    keys = _tree(c,cid,'chatgpt',nodes,parents,current,prior,updated,aliases)
    for key,mid in aliases.items():
        if len(nodes[key][1]) >= 19999:
            c.execute('UPDATE history_items SET clipped=0 WHERE chat_id=? AND message_id=?',(cid,mid))
    related = set()
    for k,links in refs.items():
        mid = keys.get(_nearest(k,parents,nodes))
        for ref,filename in links.items():
            file,name = assets.resolve(ref,filename)
            _attach(c,cid,mid,ref,name,file,'chatgpt')
            related.add(ref)
    for ref,filename in _refs(q).items():
        if ref not in related:
            file,name = assets.resolve(ref,filename)
            _attach(c,cid,None,ref,name,file,'chatgpt')
    # Exact byte matches become message attachments once an export supplies the relationship.
    c.execute("""DELETE FROM attachments AS prior WHERE prior.chat_id=? AND prior.source='desktop'
              AND EXISTS(SELECT 1 FROM attachments a WHERE a.chat_id=prior.chat_id
                AND a.source='chatgpt' AND a.path=prior.path AND a.name=prior.name AND a.path IS NOT NULL)""",(cid,))
    n,u = c.execute("SELECT count(*),sum(role='user') FROM messages WHERE chat_id=? AND source='chatgpt'",(cid,)).fetchone()
    ft = c.execute("SELECT count(*) FROM attachments WHERE chat_id=? AND source IN ('desktop','chatgpt')",(cid,)).fetchone()[0]
    clipped = c.execute('SELECT coalesce(sum(clipped),0) FROM history_items WHERE chat_id=?',(cid,)).fetchone()[0]
    unresolved = c.execute("""SELECT count(*) FROM history_items h WHERE h.chat_id=? AND NOT EXISTS
      (SELECT 1 FROM history_aliases a WHERE a.chat_id=h.chat_id AND a.message_id=h.message_id)""",(cid,)).fetchone()[0]
    set_coverage(c,cid,(before or {}).get('origin','chatgpt'),'partial' if clipped or unresolved else 'export',u,n,clipped,ft)
    return cid


def import_export(c, path):
    """Import a ZIP (including split conversation JSON) or a standalone JSON, atomically."""
    path = Path(path)
    imported,skipped = set(),0
    with contextlib.ExitStack() as stack, c:
        archive = stack.enter_context(zipfile.ZipFile(path)) if zipfile.is_zipfile(path) else None
        assets = _Assets(c,archive)
        stack.push(assets.cleanup_failed)
        sources = []
        if archive:
            for info in archive.infolist():
                p = PurePosixPath(info.filename)
                match = JSON_NAME.fullmatch(p.name)
                if not match or info.is_dir() or p.is_absolute() or '..' in p.parts or '\\' in info.filename:
                    continue
                if stat.S_IFMT(info.external_attr>>16) not in (stat.S_IFREG,0):
                    continue
                sources.append((match[1].lower().startswith('project'),info))
            if not sources or all(is_project for is_project,_ in sources):
                raise ValueError('No conversations.json or numbered conversation JSON files found in the ZIP.')
            if sum(i.file_size for _,i in sources)>12*1024*MIB:
                raise ValueError('Export exceeds the 12 GiB uncompressed JSON limit.')
        else:
            sources.append((False,None))
        for is_project,info in sorted(sources,key=lambda item:not item[0]):
            with archive.open(info) if archive else path.open('rb') as stream:
                for q in _records(stream,'projects' if is_project else 'conversations'):
                    if not isinstance(q,dict):
                        skipped += 1
                    elif is_project:
                        _export_project(c,q)
                    else:
                        cid = _export_chat(c,q,assets)
                        if cid:
                            imported.add(cid)
                        else:
                            skipped += 1
        if not imported:
            raise ValueError('No readable chat messages found. Existing history is unchanged.')
    warnings = sorted(assets.warnings)
    if skipped:
        warnings.append(f'{skipped} empty or unsupported records skipped.')
    return dict(stats(c),imported=len(imported),skipped=skipped,warnings=warnings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DB)
    parser.add_argument('--archive',nargs='?',const=ARCHIVE,type=Path)
    parser.add_argument('--openwebui',nargs='?',const=OPENWEBUI,type=Path)
    parser.add_argument('export',nargs='?',type=Path)
    args = parser.parse_args()
    with contextlib.closing(connect(args.db)) as c:
        if args.archive:
            import_archive(c,args.archive)
        if args.openwebui:
            import_openwebui(c,args.openwebui)
        result = import_export(c,args.export) if args.export else stats(c)
        print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
