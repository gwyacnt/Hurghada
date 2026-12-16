"""Offline desktop history importer for Local AI.

Accepts a directory of user-visible message projections already fetched from the
desktop application's approved history tools. No credentials, network or cookies.
Standalone --codex mode reads only direct, indexed, interactive Codex chats.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import datetime
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time

import importer as imp

ROOT = Path(__file__).resolve().parent
DATA = ROOT/'data'
STAGE = DATA/'history-sync'
DB = DATA/'local.sqlite'
ARCHIVE = imp.ARCHIVE/'private'
HOME = Path.home()
SENSITIVE = re.compile(r'(?:^|[\s_.-])(?:auth|credentials?|secrets?|passwd|passwords?|cookies?|access[-_]?tokens?|api[-_]?keys?|keyring|oauth|private[-_]?key|id_rsa|id_ed25519|encrypted|\.env)(?:$|[\s_.-])',re.I)
BLOCKED = {'.key','.pem','.kdbx','.pfx','.p12','.jks','.env','.crt','.gpg','.asc','.dat','.db','.sqlite3','.sqlite','.log','.wal','.shm','.keystore'}
MESSAGES = re.compile(r'^<(?:environment_context|permissions instructions|collaboration_mode|system_reminder|subagent_notification|codex_apps_client_time_context|turn_aborted)>',re.I)
PRIVATE = re.compile(r'-----BEGIN [^-\n]{0,40}PRIVATE KEY-----.*?(?:-----END [^-\n]{0,40}PRIVATE KEY-----|\Z)',re.S|re.I)
TOKENS = re.compile(r'\b(?:sk-[a-zA-Z0-9_-]{18,}|gh[pours]_[a-z0-9_]{20,}|github_pat_[a-z0-9_]{20,}|AKIA[A-Z0-9]{16}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{8,}|\d{7,12}:[a-zA-Z0-9_-]{32,})\b')
INLINE = re.compile(r'(?im)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|bot[_-]?token|password|passwd|authorization|cookie|secret[_-]?key)\b["\']?\s{0,6}[:=]\s{0,6}[^\n]{4,}')
MODEL_FILES = {'mp3','m4a','aac','flac','ogg','opus','wav','mp4','mkv','avi','webm','mov','webp','jpg','jpeg','png','gif','bmp','tif','tiff','svg','heif','heic','pdf','doc','docx','ppt','pptx','xls','xlsx','xlsm','csv','tsv','txt','md','json','jsonl','xml','odt','odp','ods','zip','tar','7z','gz','bz2','xz','rar','stl','css','js','jsx','ts','tsx','py','rb','java','h','cpp','sql','tex','rs','c','html','htm','lua','go','sh','yaml','yml','toml','scss','mjs','cjs','svelte','vue','kt','dart','ipynb','r','rtf','epub','eml','ics','vcf','diff','patch','service','properties'}


def protect(txt):
    if not isinstance(txt,str) or MESSAGES.match(txt.strip()):
        return ''
    return TOKENS.sub('[credential removed]',PRIVATE.sub('[private key removed]',txt))


def protected(name):
    p = Path(name)
    return (not name or name.startswith('.') or p.name!=name or p.suffix.lower() in BLOCKED
            or '\x00' in name or '\\' in name or SENSITIVE.search(name))


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()


def backup(db,target=None):
    """SQLite's backup API includes committed WAL pages without touching shared chats."""
    folder = Path(db).parent/'backups'
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    file = Path(target) if target else folder/('before-history-'+time.strftime('%Y%m%d-%H%M%S')+'-'+os.urandom(3).hex()+'.sqlite')
    fd=os.open(file,os.O_CREAT|os.O_EXCL|os.O_RDWR|os.O_NOFOLLOW,0o600)
    os.close(fd)
    with imp.readonly(db) as old, contextlib.closing(sqlite3.connect(file)) as dst:
        old.backup(dst)
        if dst.execute('PRAGMA quick_check').fetchone()[0]!='ok':
            raise ValueError('Backup integrity check failed')
    return file


def stage_json(path):
    if not imp._safe_file(path.parent,path) or path.stat().st_uid!=os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError('History input must be a private local file')
    return json.loads(path.read_bytes())


def attachment(c,asset,cid,pid,cache):
    name = imp._text(asset.get('name'))
    src = Path(asset.get('path') or '')
    ref = imp._hash('desktop-file',cid,name,asset.get('ordinal',0))
    mime = imp._mime(name)
    used = None
    status = 'missing'
    safe = (not protected(name) and src.name==name and src.parent.parent==Path('/tmp')
            and re.fullmatch('codex-file-preview-[A-Za-z0-9_-]{4,100}',src.parent.name)
            and imp._safe_file(src.parent,src) and src.stat().st_uid==os.getuid()
            and src.parent.stat().st_uid==os.getuid() and not src.parent.stat().st_mode&0o077)
    if safe:
        sz=src.stat().st_size
        if sz<=512*imp.MIB:
            if sz<=8*imp.MIB and src.suffix.lower() in ('.txt','.json','.md','.html','.yaml','.xml','.py','.sh','.csv','.env','.js','.toml'):
                sample = src.read_bytes().decode('utf-8','replace')
                if PRIVATE.search(sample) or TOKENS.search(sample):
                    safe = False
            if safe:
                sha=digest(src)
                # Reuse an existing verified archive file with identical bytes where possible.
                for row in c.execute("SELECT id,path FROM files WHERE name=? AND size=? AND kind IN ('library','work','source','project-file','codex-file','openwebui')",(name,sz)):
                    match = Path(row['path'])
                    if not match.is_file():
                        continue
                    if match not in cache:
                        cache[match]=digest(match)
                    if cache[match]==sha:
                        used=match
                        status='matched'
                        break
                if used is None:
                    used=imp._snapshot_download(c,src)
                    status='copied'
                    fid=imp._hash('desktop-asset',sha,name,pid or '')
                    imp._file(c,fid,used,'work',name,datetime.datetime.fromtimestamp(src.stat().st_mtime,datetime.timezone.utc).isoformat(),'file',pid,name,mime)
    if not name or Path(name).name!=name:
        name='Unavailable attachment'
    # The desktop gives chat-level references, not a guaranteed message association.
    imp._attach(c,cid,None,ref,name,used,'desktop',mime)
    return status


def _desktop_messages(q):
    seen=set()
    for turn in reversed(q['turns']):
        start=imp._date(turn.get('startedAt'),imp._date(q.get('createdAt')))
        end=imp._date(turn.get('completedAt'),start)
        for msg in turn['messages']:
            role=msg.get('role')
            if role not in ('user','assistant') or msg.get('phase')=='analysis':
                continue
            key=imp._ident(msg.get('id'))
            if not key or key in seen:
                continue
            seen.add(key)
            body = protect(msg.get('text'))
            if not body.strip():
                continue
            yield key,role,body,start if role=='user' else end,int(len(msg['text'])>=19999)


def desktop(c,q,source,cache,pinned=False):
    cid=imp._ident(q['id'])
    if not cid or q.get('kind')!='chatgpt':
        raise ValueError('Invalid desktop record')
    old = imp.coverage(c,cid)
    if old and old['status']=='export':
        return 'export'
    if old and c.execute('SELECT count(*) FROM history_aliases WHERE chat_id=?',(cid,)).fetchone()[0]:
        return 'export'
    items=list(_desktop_messages(q))
    if not items:
        return 'empty'
    stamp=imp._date(q.get('updatedAt'),items[-1][3])
    prior=c.execute('SELECT * FROM chats WHERE id=?',(cid,)).fetchone()
    if old and old['status'] in ('recent','partial') and prior and stamp<=prior['updated'] and old['messages']>=len(items):
        return 'unchanged'
    pid=imp._member(c,cid,'chatgpt',imp._ident(q.get('projectId')))
    if prior and prior['source']=='chatgpt' and not old:
        # Never fold an older pre-existing export back into a clipped projection.
        return 'export'
    prior=imp._chat(c,cid,protect(q['title']),prior['project_id'] if prior else pid,
        imp._date(q.get('createdAt'),items[0][3]),stamp,'chatgpt',q.get('archived'),pinned)
    parent=None
    for ordinal,(key,role,body,t,clipped) in enumerate(items):
        mid=imp._hash('chatgpt',cid,key)
        imp._message(c,mid,cid,parent,role,body,t,'chatgpt')
        c.execute('INSERT OR REPLACE INTO history_items VALUES(?,?,?,?,?)',(cid,key,mid,ordinal,clipped))
        parent=mid
    imp._select(c,cid,prior,parent,stamp)
    counts=collections.Counter()
    occurrence=collections.Counter()
    for asset in q.get('attachments',[]):
        name=asset.get('name')
        seen=occurrence[name]
        occurrence[name]+=1
        counts[attachment(c,dict(asset,ordinal=seen),cid,pid,cache)]+=1
    short=q.get('truncated',0) or q.get('unusual') or q.get('more') or q.get('incomplete') or q.get('dups')
    n=c.execute("SELECT count(*) FROM messages WHERE chat_id=? AND source='chatgpt'",(cid,)).fetchone()[0]
    imp.set_coverage(c,cid,source,'partial' if short else 'recent',len(q['turns']),n,int(q.get('truncated',0)),sum(counts.values()))
    return 'imported'


def _codex_databases(home):
    home=Path(home).expanduser().resolve()
    def locate(stem):
        candidates=[]
        for p in home.glob(stem+'_*.sqlite'):
            m=re.fullmatch(re.escape(stem)+r'_(\d+)\.sqlite',p.name)
            if m and imp._safe_file(home,p):
                candidates.append((int(m[1]),p))
        if not candidates:
            raise ValueError('This Codex profile has no indexed '+stem+' database. No source was changed.')
        return max(candidates)[1]
    return locate('state'),locate('thread_history')


def _columns(db,name):
    return {r[1] for r in db.execute('PRAGMA table_info('+name+')')}


def _direct_inventory(index, raw):
    """Allow only interactive, direct threads. Never select tool or reasoning rows."""
    cols=_columns(index,'threads')
    if not {'id','created_at','updated_at','source'}<=cols or not {
            'thread_id','item_type','item_id','created_at_ms','item_json','rollout_ordinal'
            }<=_columns(raw,'thread_items'):
        raise ValueError('The installed Codex history schema is not supported. No history was imported.')
    wanted=[k for k in ('id','title','name','created_at','updated_at','source','archived','is_pinned','project_id') if k in cols]
    filters=["source IN ('cli','vscode','appServer','app_server')"]
    for k in ('agent_role','agent_path','agent_nickname','attached_thread_parent_id'):
        if k in cols:
            filters.append("coalesce("+k+",'')=''")
    if 'child_thread_id' in _columns(index,'thread_spawn_edges'):
        filters.append('NOT EXISTS(SELECT 1 FROM thread_spawn_edges e WHERE e.child_thread_id=t.id)')
    query='SELECT '+','.join(wanted)+' FROM threads t WHERE '+' AND '.join(filters)
    return {row['id']:dict(row) for row in index.execute(query) if imp._ident(row['id'])}


def _direct_items(raw,cid):
    turns=[]
    for row in raw.execute("""SELECT item_id,item_type,item_json,created_at_ms FROM thread_items
            WHERE thread_id=? AND item_type IN ('userMessage','agentMessage')
            ORDER BY rollout_ordinal,created_at_ms""",(cid,)):
        item=json.loads(row['item_json'])
        if not isinstance(item,dict) or item.get('type')!=row['item_type']:
            continue
        if row['item_type']=='userMessage':
            role='user'
            body='\n'.join(x['text'] for x in item.get('content',[])
                   if isinstance(x,dict) and x.get('type')=='text' and isinstance(x.get('text'),str))
        elif item.get('phase') in ('commentary','final_answer',None):
            role='assistant'
            body=item.get('text')
        else:
            continue
        body=protect(body)
        if body.strip():
            turns.append((row['item_id'],role,body,imp._date(row['created_at_ms'])))
    return turns if any(t[1]=='user' for t in turns) else []


def _direct_attachment(c,cid,mid,body):
    """Only link copies present in this installation and its original handoff."""
    if '# Files mentioned by the user:' not in body:
        return
    for ln in body.partition('# My request')[0].splitlines():
        if not ln.startswith('## ') or ': /' not in ln:
            continue
        ref=Path(ln.rsplit(': ',1)[1])
        copy=ROOT.parent/ref.name
        if (not protected(ref.name) and ref.suffix.lower() in ('.md','.txt','.pdf','.csv','.docx','.xlsx')
             and ref.parent==HOME/'Downloads' and ln=='## '+ref.name+': '+str(ref)
             and imp._safe_file(HOME/'Downloads',ref) and imp._safe_file(ROOT.parent,copy)
             and ref.stat().st_size<=64*imp.MIB and digest(ref)==digest(copy)):
            saved=imp._snapshot_download(c,copy)
            imp._attach(c,cid,mid,str(ref),ref.name,saved,'codex')


def direct_codex(c=None,inventory=None,home=None):
    """Import indexed, human-initiated Codex chats. A missing destination means dry run.

    The standalone mode uses only user-visible text from the local history
    projection. The desktop-assisted mode restricts the selection to active
    desktop-listed IDs and can also link verified installation attachments.
    """
    home=Path(home or os.environ.get('CODEX_HOME') or HOME/'.codex')
    try:
        state,history=_codex_databases(home)
    except ValueError:
        if inventory is not None:
            return 0
        raise
    allow=None if inventory is None else {q['id']:q for q in inventory.get('codex',[]) if q.get('hostId')=='local'}
    count=0
    with imp.readonly(state) as index, imp.readonly(history) as raw:
        direct=_direct_inventory(index,raw)
        names=dict(index.execute('SELECT id,name FROM projects')) if {'id','name'}<=_columns(index,'projects') else {}
        for cid,meta in direct.items():
            if allow is not None and cid not in allow:
                continue
            thread=(allow or {}).get(cid,{})
            turns=_direct_items(raw,cid)
            if not turns:
                continue
            if c is None:
                count+=1
                continue
            prior=c.execute('SELECT * FROM chats WHERE id=?',(cid,)).fetchone()
            if prior and prior['source']!='codex':
                continue
            existing=c.execute("""SELECT id,role,content FROM messages WHERE chat_id=? AND source='codex'
                       ORDER BY rowid""",(cid,)).fetchall()
            # Preserve stable IDs from earlier archived text and all appended
            # local branches. Never guess a new join after a nonmatching prefix.
            common=0
            for old,t in zip(existing,turns):
                if old['role']!=t[1] or (old['id']!=imp._hash('codex-live',cid,t[0])
                                           and t[2].strip() not in old['content']):
                    break
                common+=1
            if common < len(existing):
                old_status=imp.coverage(c,cid)
                if old_status is None:
                    imp.set_coverage(c,cid,'codex','snapshot',sum(x['role']=='user' for x in existing),len(existing))
                count+=1
                continue
            if prior:
                pid=prior['project_id']
            else:
                original=imp._ident(thread.get('projectId')) or imp._ident(meta.get('project_id'))
                pid=imp._member(c,cid,'codex',original)
                if pid==original and original in names:
                    pid=imp._project(c,pid,names[original],source='codex')
            stamp=max(turns[-1][-1],imp._date(meta['updated_at']))
            title=protect(thread.get('title') or meta.get('name') or meta.get('title') or 'Codex chat')
            prior=imp._chat(c,cid,title,pid,imp._date(meta['created_at']),stamp,'codex',meta.get('archived'),meta.get('is_pinned'))
            parent=existing[-1]['id'] if existing else None
            for key,role,body,t in turns[common:]:
                mid=imp._hash('codex-live',cid,key)
                imp._message(c,mid,cid,parent,role,body,t,'codex')
                if allow is not None and role=='user':
                    _direct_attachment(c,cid,mid,body)
                parent=mid
            if common<len(turns):
                imp._select(c,cid,prior,parent,stamp)
            nf=c.execute("SELECT COUNT(*) FROM attachments WHERE chat_id=? AND source LIKE 'codex%'",(cid,)).fetchone()[0]
            imp.set_coverage(c,cid,'codex','snapshot',sum(t[1]=='user' for t in turns),len(turns),0,nf)
            count+=1
    return count


def inventory_rows(c,inventory,pinned):
    catalog=ARCHIVE/'chatgpt-catalog.json'
    origins={q['thread_id']:('work' if q.get('conversation_origin')=='tpp' else 'chatgpt')
             for q in (imp._load(catalog) if catalog.is_file() else [])}
    for p in inventory.get('projects',[]):
        pid=imp._ident(p.get('projectId'))
        if pid and not c.execute('SELECT 1 FROM project_aliases WHERE alias=?',(pid,)).fetchone():
            imp._project(c,pid,p.get('label'),source='chatgpt' if p.get('projectKind')=='chatgpt' else 'codex')
    for row in inventory['chatgpt']:
        cid=imp._ident(row.get('id'))
        if not cid:
            continue
        pid=imp._member(c,cid,'chatgpt',imp._ident(row.get('projectId')))
        c.execute("""INSERT OR IGNORE INTO catalog(id,title,project_id,created,updated)
            SELECT ?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM chats WHERE id=?)""",
            (cid,protect(row.get('title')) or 'Untitled',pid,0,imp._date(row['updatedAt']),cid))
    return origins


def pins():
    p=HOME/'.codex/.codex-global-state.sqlite'
    if not p.is_file():
        return set()
    with imp.readonly(p) as state:
        r=state.execute("SELECT value FROM settings WHERE key='pinned-thread-ids'").fetchone()
        return {str(k) for k in json.loads(r[0])} if r else set()


def sync(c,stage=STAGE):
    stage=Path(stage).resolve()
    if not (stage/'inventory.json').is_file():
        return {'pending':0}
    listing=stage_json(stage/'inventory.json')
    pinned=pins()
    with c:
        origins=inventory_rows(c,listing,pinned)
        direct_codex(c,listing)
    result=collections.Counter()
    cache={}
    for row in listing['chatgpt']:
        cid=imp._ident(row.get('id'))
        if not cid:
            continue
        path=stage/(cid+'.json')
        if not path.is_file():
            result['pending']+=1
            continue
        q=stage_json(path)
        if q.get('id')!=cid:
            raise ValueError('Mismatched content for desktop index')
        with c:
            status=desktop(c,q,origins.get(cid,'chatgpt'),cache,cid in pinned)
        result[status]+=1
    return dict(result)


def _snapshot_candidates(root):
    """User-authored, non-generated project material, with local Git ignore rules."""
    import subprocess
    excluded={'__pycache__','venv','env','dist','temp','cache','toolchains','site-packages','node_modules',
        'test-results','build','coverage','target','vendor','venv','venv3','tmp','logs','backups','__snapshots__',
        'binaries','tempfiles','artifacts','output','generated','testdata','fixtures','migrations','__tests__',
        'test','tests','secrets','mochawesome-report','reports','htmlcov','node_cache','wheelhouse','datasets',
        'packages-lock','credentials','dependencies','snapshots','plugins-cache','sample_data','private'}
    allowed={'js','jsx','py','rb','java','h','cpp','sql','tex','rs','c','html','htm','lua','go','sh','yaml','yml','toml',
        'scss','mjs','cjs','svelte','vue','kt','dart','ipynb','r','rtf','epub','eml','ics','vcf','diff','patch','service',
        'properties','css','ts','tsx','md','json','jsonl','xml','txt','csv','tsv','pdf','doc','docx','ppt','pptx','xls',
        'xlsx','odt','odp','ods','webp','jpg','jpeg','png','gif','bmp','tif','tiff','svg','heif','heic','stl'}
    repos={}
    for dirname,dirs,filenames in os.walk(root,followlinks=False):
        folder=Path(dirname)
        if (folder/'.git').is_dir():
            r=subprocess.run(['git','-c','core.fsmonitor=false','-C',str(folder),'ls-files','--cached','--others',
                               '--exclude-standard','-z'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=30)
            repos[folder]={folder/os.fsdecode(n) for n in r.stdout.split(b'\0') if n} if r.returncode==0 else set()
        dirs[:]=[d for d in dirs if not d.startswith('.') and d.lower() not in excluded
                 and not (folder/d).is_symlink() and not (folder/d).is_mount() and not (folder/d/'pyvenv.cfg').is_file()]
        for name in filenames:
            p=folder/name
            if (protected(name) or p.suffix.lower().lstrip('.') not in allowed or p.is_symlink() or not p.is_file()
                    or p.stat().st_size>64*imp.MIB or not p.stat().st_size):
                continue
            repo=next((x for x in reversed(repos) if p.is_relative_to(x)),None)
            if repo and p not in repos[repo]:
                continue
            yield p


def project_files(c,stage=STAGE,apply=False):
    """Add missing project files, without mutating or overwriting any originals."""
    listings=stage_json(Path(stage)/'inventory.json')
    known_roots={Path(path).resolve() for q in imp._load(ARCHIVE/'project-map.json')['projects'] for path in q['roots']}
    sources=ARCHIVE/'Projects'
    parent=Path(imp._load(sources/'coverage.json')['source_base'])
    manifest={q['path']:q for q in (json.loads(row) for row in (sources/'manifest.jsonl').read_text().splitlines())}
    counts=collections.Counter()
    for entry in listings['projects']:
        if entry['projectKind']!='local' or not entry.get('path'):
            continue
        root=Path(entry['path']).resolve()
        if root not in known_roots or root in (HOME,Path('/')) or not root.is_dir():
            continue
        row=c.execute('SELECT project_id FROM project_aliases WHERE alias=?',(entry['projectId'],)).fetchone()
        pid=row[0] if row else None
        if not pid:
            continue
        for p in _snapshot_candidates(root):
            if p.is_relative_to(parent):
                saved=manifest.get(p.relative_to(parent).as_posix())
                if saved and saved['original_mtime_ns']==p.stat().st_mtime_ns and saved['bytes']==p.stat().st_size:
                    counts['existing_source']+=1
                    continue
            name=p.name
            stamp=p.stat().st_mtime
            size=p.stat().st_size
            sha=digest(p)
            prior=c.execute('SELECT path FROM files WHERE name=? AND size=? AND project_id=?',(name,size,pid)).fetchall()
            if any(Path(r[0]).is_file() and digest(Path(r[0]))==sha for r in prior):
                counts['existing_other']+=1
                continue
            if p.suffix.lower() not in ('.png','.webp','.jpg','.jpeg','.gif','.bmp','.tif','.tiff','.pdf','.doc','.docx','.ppt','.pptx','.xls','.xlsx','.odt','.ods','.odp','.heic','.heif'):
                if size>4*imp.MIB:
                    counts['large_source_omitted']+=1
                    continue
                text=p.read_bytes().decode('utf-8','replace')
                if '\x00' in text or PRIVATE.search(text) or TOKENS.search(text) or INLINE.search(text):
                    counts['sensitive_or_binary_omitted']+=1
                    continue
            if apply:
                p_copy=imp._snapshot_download(c,p)
                fid=imp._hash('desktop-source',pid,str(p.relative_to(root)),sha)
                imp._file(c,fid,p_copy,'source',str(p.relative_to(root)),datetime.datetime.fromtimestamp(stamp,datetime.timezone.utc).isoformat(),'file',pid,name,imp._mime(name))
            counts['additional']+=1
            counts['bytes']+=size
    return dict(counts)


def validate(c):
    checks=c.execute('PRAGMA quick_check').fetchone()[0]
    if checks!='ok' or c.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Local database consistency check failed')
    if c.execute('SELECT 1 FROM chats JOIN catalog USING(id) LIMIT 1').fetchone():
        raise ValueError('A conversation was incorrectly listed as title-only')
    if c.execute("""SELECT 1 FROM chats c LEFT JOIN messages m
         ON c.id=m.chat_id AND c.current_id=m.id WHERE c.source IN ('codex','chatgpt') AND m.id IS NULL LIMIT 1""").fetchone():
        raise ValueError('A current message is missing or assigned to another chat')
    if c.execute("""SELECT 1 FROM messages m JOIN messages p ON m.parent_id=p.id
             WHERE m.chat_id!=p.chat_id LIMIT 1""").fetchone():
        raise ValueError('A message has an invalid cross-chat parent')
    return True


def index_work(c):
    """FTS for locally snapshotted text not already in the original archive index."""
    c.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS desktop_file_text USING
        fts5(fid UNINDEXED,body,tokenize='unicode61 remove_diacritics 2')""")
    known={q[0] for q in c.execute('SELECT fid FROM desktop_file_text')}
    count=0
    for f in c.execute("""SELECT id,name,path,size FROM files WHERE kind IN ('source','work')
         AND status='file' AND size<=?""",(4*imp.MIB,)):
        if f['id'] in known or protected(f['name']):
            continue
        p=Path(f['path'])
        if not imp._safe_file(DATA/'imported',p):
            continue
        if Path(f['name']).suffix.lower() not in ('.md','.rst','.csv','.tsv','.html','.txt','.json','.jsonl','.js','.jsx','.ts','.tsx','.css','.py','.sh','.java','.kt','.go','.rs','.h','.c','.cpp','.cs','.xml','.yaml','.yml','.ini','.sql','.toml','.mjs','.tex','.properties','.vue'):
            continue
        with p.open('rb') as stream:
            raw=stream.read(512*1024)
        if b'\x00' in raw:
            continue
        text=protect(raw.decode('utf-8','replace'))
        text=INLINE.sub('[credential removed]',text)
        if not text.strip():
            continue
        c.execute('INSERT INTO desktop_file_text(fid,body) VALUES(?,?)',(f['id'],text))
        c.execute("UPDATE files SET status='text' WHERE id=?",(f['id'],))
        count+=1
    return count


def pending(c,stage=STAGE):
    """Return original row numbers, keeping names, IDs and messages out of terminal logs."""
    if not (Path(stage)/'inventory.json').is_file():
        return {'requested':0,'pending':[],'empty':[],'staged':[],'copied':0}
    manifest=stage_json(Path(stage)/'inventory.json')
    complete={r[0] for r in c.execute("SELECT id FROM chats WHERE source='chatgpt'")}
    result={'requested':len(manifest['chatgpt']),'pending':[],'empty':[],'staged':[],'copied':0}
    for i,row in enumerate(manifest['chatgpt']):
        cid=imp._ident(row.get('id'))
        if not cid:
            continue
        if cid in complete:
            result['copied']+=1
            continue
        path=Path(stage)/(cid+'.json')
        if not path.is_file():
            result['pending'].append(i)
            continue
        r=stage_json(path)
        key='staged' if any(t.get('messages') for t in r['turns']) else 'empty'
        result[key].append(i)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter,epilog="""
Preview the direct Codex chat count with no writes:
  python3 sync_history.py --codex

Import indexed local Codex chats, or repeat to add newer messages safely:
  python3 sync_history.py --codex --apply

Set CODEX_HOME or use --codex-home for a different source profile. The profile
must contain compatible state_*.sqlite and thread_history_*.sqlite indexes.
Standalone Codex import includes direct user and assistant text, dates, local
project links and archive flags where available. Tools, subagents, reasoning,
raw session logs, arbitrary local file paths and credentials are excluded.
Keep the original profiles for attachments, branches and application metadata.

For ChatGPT, provide a genuine export ZIP or JSON:
  python3 sync_history.py --apply --export /path/to/your/export.zip

Desktop-assisted history capture is separate. This offline CLI can apply
previously staged records but never signs into a service or retrieves account
data on its own. Existing local databases are backed up before --apply.
""")
    parser.add_argument('--db',type=Path,default=DB)
    parser.add_argument('--stage',type=Path,default=STAGE)
    parser.add_argument('--apply',action='store_true',help='Back up and apply the requested import, preserving local replies.')
    parser.add_argument('--codex',action='store_true',help='Only import indexed direct Codex text. Preview without --apply.')
    parser.add_argument('--codex-home',type=Path,help='Source Codex profile root for --codex.')
    parser.add_argument('--export',type=Path,help='Import a full or split ChatGPT export ZIP or JSON with --apply.')
    parser.add_argument('--projects',action='store_true',help='Recheck the original local project roots with --apply.')
    parser.add_argument('--pending',action='store_true',help='Show remaining private inventory positions, never titles or messages.')
    args=parser.parse_args()
    os.umask(0o077)
    if args.codex_home and not args.codex:
        parser.error('--codex-home requires --codex')
    if args.codex and (args.projects or args.export or args.pending):
        parser.error('Use --codex separately from desktop history or ChatGPT exports.')
    if (args.export or args.projects) and not args.apply:
        parser.error('Add --apply to import an export or refresh project materials.')
    if args.codex:
        try:
            n=direct_codex(home=args.codex_home)
        except (ValueError,sqlite3.Error,OSError) as exc:
            parser.error(str(exc) if isinstance(exc,ValueError) else 'The selected Codex index could not be opened read-only.')
        print(json.dumps({'eligible_direct_codex_chats':n}))
        if not args.apply or not n:
            return
    if args.projects and (not (args.stage/'inventory.json').is_file() or not (ARCHIVE/'project-map.json').is_file()):
        parser.error('No pre-existing local project archive and desktop project inventory found.')
    if args.export and not args.export.is_file():
        parser.error('The export must be an existing JSON or ZIP file.')
    if args.db.is_symlink():
        parser.error('The destination database must not be a symbolic link.')
    if not args.db.is_file() and not (args.apply and (args.codex or args.export or (args.stage/'inventory.json').is_file())):
        parser.error('There is no local database. Use --codex --apply or --apply --export FILE to create it.')
    if args.apply and args.db.is_file():
        # Reject hard links to source databases and unrelated user databases.
        if args.codex:
            profile=args.codex_home or os.environ.get('CODEX_HOME') or HOME/'.codex'
            if any(path.samefile(args.db) for path in _codex_databases(profile)):
                parser.error('Choose a separate Local AI database, outside the source indexes.')
        try:
            with imp.readonly(args.db) as original:
                tables={r[0] for r in original.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.Error:
            parser.error('The selected output is not a Local AI database.')
        if tables and not {'chats','messages','projects','catalog'}<=tables:
            parser.error('The selected output is not a Local AI database.')
        backup(args.db)
    with contextlib.closing(imp.connect(args.db) if args.apply else sqlite3.connect(args.db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.row_factory=sqlite3.Row
        if args.codex:
            with c:
                print(json.dumps({'direct_codex_chats':direct_codex(c,home=args.codex_home)}))
        elif args.apply:
            if not args.export:
                print(json.dumps(sync(c,args.stage),sort_keys=True))
            if args.projects:
                with c:
                    print(json.dumps(project_files(c,args.stage,apply=True),sort_keys=True))
            if args.export:
                print(json.dumps(imp.import_export(c,args.export),sort_keys=True))
            with c:
                print(json.dumps({'new_text_indexes':index_work(c)}))
        validate(c)
        if not args.codex and (args.stage/'inventory.json').is_file():
            report=pending(c,args.stage)
            if not args.pending:
                report={k:len(v) if isinstance(v,list) else v for k,v in report.items()}
            print(json.dumps(report,sort_keys=True))
        print(json.dumps(imp.stats(c),sort_keys=True))


if __name__=='__main__':
    main()
