"""Private, project-scoped context and per-client branch drafts. No network or tool access."""
import json
from pathlib import Path
import re
import time
import uuid

import features as f
import localtools


def init(c):
    c.executescript("""
        CREATE TABLE IF NOT EXISTS composer_drafts(
            desktop INTEGER, key TEXT, chat_id TEXT REFERENCES chats(id) ON DELETE CASCADE,
            payload TEXT, stamp REAL, PRIMARY KEY(desktop,key));
        CREATE TABLE IF NOT EXISTS knowledge(
            id TEXT PRIMARY KEY, project TEXT REFERENCES projects(id) ON DELETE CASCADE,
            message TEXT REFERENCES messages(id) ON DELETE CASCADE,
            name TEXT NOT NULL, content TEXT NOT NULL, stamp REAL);
        CREATE INDEX IF NOT EXISTS project_knowledge ON knowledge(project,stamp);
        CREATE TABLE IF NOT EXISTS omitted_memory(
            message TEXT PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE);
        CREATE TRIGGER IF NOT EXISTS forget_moved AFTER UPDATE OF project_id ON chats
        WHEN OLD.project_id IS NOT NEW.project_id BEGIN
            DELETE FROM knowledge WHERE message IN (SELECT id FROM messages WHERE chat_id=NEW.id);
        END;
    """)


def _clean(c,data):
    if not isinstance(data,dict):
        raise ValueError('Invalid draft.')
    out={k:data[k] for k in ('text','sources','mode','pictureShape','videoShape') if isinstance(data.get(k),str)}
    if len(json.dumps(out))>800000:
        raise ValueError('Draft too large to autosave.')
    out.update({k:data[k] for k in ('picture','tools') if type(data.get(k)) is bool})
    out['files']=[]
    for item in (data.get('files') or [])[:8]:
        if not isinstance(item,dict):continue
        kind=item.get('kind')
        table={'attachment':'attachments','upload':'pending','file':'files'}.get(kind)
        if not table:continue
        row=c.execute('SELECT id,name,mime,path,size FROM '+table+' WHERE id=?',(item.get('id'),)).fetchone()
        if row and row['path'] and Path(row['path']).is_file():
            out['files'].append(dict(kind=kind,**{k:row[k] for k in ('id','name','size','mime')}))
    return out


def _draft(c,d):
    client=d.get('_draftDevice',int(d.get('_desktop') is True))
    if d['action']=='restore':
        return {r[0]:_clean(c,json.loads(r[1])) for r in c.execute(
            'SELECT key,payload FROM composer_drafts WHERE desktop=? ORDER BY stamp DESC',(client,))}
    key=d.get('key','')
    if not key.startswith(('chat:','new:','catalog:')) or len(key)>600:
        raise ValueError('Invalid draft key.')
    cid=None
    if key.startswith('chat:'):
        cid=key[5:].rsplit(':',1)[0]
        if not c.execute('SELECT id FROM chats WHERE id=?',(cid,)).fetchone():return {}
    payload=_clean(c,d.get('value') or {})
    with c:
        if any(payload.get(k) for k in ('text','files','sources','picture','videoShape')):
            c.execute('INSERT OR REPLACE INTO composer_drafts VALUES(?,?,?,?,?)',
                      (client,key,cid,json.dumps(payload),time.time()))
        else:c.execute('DELETE FROM composer_drafts WHERE desktop=? AND key=?',(client,key))
    return {}


def _scope(c,pid):
    if pid and not c.execute('SELECT 1 FROM projects WHERE id=?',(pid,)).fetchone():
        raise ValueError('Project unavailable.')
    return pid or None


def api(c,d):
    action=d.get('action')
    if action in ('restore','save'):return _draft(c,d)
    pid=_scope(c,d.get('project'))
    if action=='list':
        q=d.get('q','').casefold()[:180]
        c.create_function('memory_match',2,lambda a,b:q in (a+'\n'+b).casefold())
        return [dict(r) for r in c.execute('''SELECT k.id,k.message,k.name,substr(k.content,1,160) preview,
            m.chat_id AS chat,length(k.content) size FROM knowledge k LEFT JOIN messages m ON m.id=k.message
            WHERE project IS ? AND memory_match(k.name,k.content) ORDER BY stamp DESC LIMIT 200''',(pid,))]
    if action=='read':
        row=c.execute('SELECT content FROM knowledge WHERE project IS ? AND id=?',(pid,d['id'])).fetchone()
        if not row:raise ValueError('Source no longer available.')
        return {'content':row[0]}
    if action=='forget':
        with c:
            # Forgetting a pinned user message must also exclude its original
            # from automatic cross-chat recall. It stays in the source chat.
            c.execute('''INSERT OR IGNORE INTO omitted_memory SELECT message FROM knowledge
                         WHERE project IS ? AND id=? AND message IS NOT NULL''',(pid,d['id']))
            c.execute('DELETE FROM knowledge WHERE project IS ? AND id=?',(pid,d['id']))
        return {}
    mid=upload=None
    if action=='remember':
        mid=d['id']
        msg=c.execute('''SELECT title,content FROM messages m JOIN chats h ON m.chat_id=h.id
                        WHERE m.id=? AND h.project_id IS ?''',(mid,pid)).fetchone()
        if not msg:raise ValueError('Choose a message from this project.')
        name,text=msg[0],msg[1][:200000]
    elif action=='note':
        text=d.get('text','').strip()
        if len(text)>12000:raise ValueError('Limit each note to 12,000 characters.')
        name=d.get('name','').strip()[:180] or text.split('\n')[0][:72]
    elif action=='index':
        if not pid:raise ValueError('Select a project to index files.')
        row=c.execute('SELECT * FROM pending WHERE id=?',(d['id'],)).fetchone()
        if not row:raise ValueError('Please reselect the file.')
        upload=Path(row['path'])
        if upload.parent!=f.DATA/'uploads' or upload.name!=row['id'] or upload.is_symlink():
            raise ValueError('Invalid source.')
        name=(d.get('name') or row['name'])[-350:]
        text=localtools.extract_text(upload,200000,filename=row['name'])
    else:raise ValueError('Unknown workspace action.')
    if not text.strip():raise ValueError('No readable text in this source.')
    sid=str(uuid.uuid4())
    with c:
        if upload and not c.execute('DELETE FROM pending WHERE id=?',(row['id'],)).rowcount:
            raise ValueError('Upload no longer available.')
        if mid:
            c.execute('DELETE FROM omitted_memory WHERE message=?',(mid,))
            c.execute('DELETE FROM knowledge WHERE message=?',(mid,))
        c.execute('INSERT INTO knowledge VALUES(?,?,?,?,?,?)',(sid,pid,mid,name,text,time.time()))
    if upload:upload.unlink(missing_ok=True)
    return {'id':sid}


_WORD=re.compile(r'[^\W_]{3,}',re.UNICODE)


def recall(c,pid,question,cid,budget,related=True):
    """Select bounded passages, without materializing another chat's full history."""
    if budget<300:return '',[]
    words=set(_WORD.findall(question.casefold()))
    candidates=[]
    def rank(title,body,ref,sticky=False):
        if not body:return
        best=None
        for start in range(0,len(body),880):
            chunk=body[start:start+1040]
            common=words.intersection(_WORD.findall((title+' '+chunk).casefold()))
            score=sum(1+min(len(w),12)**2 for w in common)
            if not best or score>best[0]:best=(score,start,chunk)
        if best and (sticky or best[0]>=25):
            score,start,chunk=best
            candidates.append((score+int(sticky)*20,chunk,dict(ref,name=title,line=body.count('\n',0,start)+1)))
    pinned=set()
    for row in c.execute('''SELECT k.*,m.chat_id FROM knowledge k LEFT JOIN messages m
                            ON m.id=k.message WHERE k.project IS ? ORDER BY stamp DESC''',(pid,)):
        ref={'source':row['id']}
        if row['message']:
            pinned.add(row['message'])
            ref.update(chat=row['chat_id'],message=row['message'])
        rank(row['name'],row['content'],ref,len(row['content'])<=1800)
    if pid and related and words:
        # Only user-authored text from active branches of this project. Saved decisions
        # can explicitly include assistant material. Never infer permissions from memory.
        import importer
        excluded=pinned.union(x[0] for x in c.execute('SELECT message FROM omitted_memory'))
        for other,title in c.execute('SELECT id,title FROM chats WHERE project_id=? AND id<>? ORDER BY updated DESC LIMIT 12',(pid,cid)):
            for msg in reversed(importer.history(c,other)[-24:]):
                if msg['role']=='user' and msg['id'] not in excluded:
                    rank(title,msg['content'][:3000],dict(chat=other,message=msg['id']))
    out=[];refs=[]
    for _,text,ref in sorted(candidates,key=lambda x:-x[0]):
        if budget<200 or len(refs)>=4:break
        prefix='[Local '+str(len(refs)+1)+'] '+ref['name'][:180]+', line '+str(ref['line'])+'\n'
        part=(prefix+text)[:budget]
        out.append(part);refs.append(ref);budget-=len(part)+2
    return '\n\n'.join(out),refs


def match(c,row,q):
    msg=c.execute("""SELECT id,content FROM messages WHERE chat_id=? AND instr(fold(content),?)
                     ORDER BY created DESC,rowid DESC LIMIT 1""",(row['id'],q)).fetchone()
    if not msg:return
    # Prefer the currently selected branch if the match is a shared ancestor.
    leaf=c.execute("""WITH RECURSIVE tree(id) AS (
        SELECT ? UNION SELECT m.id FROM messages m JOIN tree t ON t.id=m.parent_id WHERE m.chat_id=?
        ) SELECT m.id FROM tree JOIN messages m USING(id) JOIN chats h ON h.id=m.chat_id
        WHERE NOT EXISTS(SELECT 1 FROM messages x WHERE x.parent_id=m.id AND x.chat_id=m.chat_id)
        ORDER BY m.id=h.current_id DESC,m.created DESC LIMIT 1""",(msg[0],row['id'])).fetchone()
    start=max(0,msg[1].casefold().find(q)-28)
    row.update(matchId=msg[0],matchLeaf=leaf[0] if leaf else msg[0],snippet=msg[1][start:start+115])
