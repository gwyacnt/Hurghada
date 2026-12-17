#!/usr/bin/python3
"""Private per-user desktop backend. No file browser, public listener or cross-origin API."""
import contextlib, hashlib, hmac, http.cookies, http.server, json, mimetypes, os, re, secrets, shutil, socket, sqlite3, subprocess, tempfile, time
from urllib.parse import urlparse, parse_qs, quote, unquote
from pathlib import Path
import stat
if __name__=='__main__':
    import signed_updates, sys
    if signed_updates.startup():os.execv(sys.executable,sys.orig_argv)

import tasks
import chat, features as f, importer, localtools, control, mobile as phone, threading, approvals
from markdown_it import MarkdownIt
import auto_route, flowchart, evidence, answering, dictation, model_profiles, stats, media_profiles

PORT=18765
HOST='127.0.0.1:'+str(PORT)
ORIGIN='http://'+HOST
SIGNING_KEY=(f.DATA/'web.key').read_bytes().strip()
SESSION=secrets.token_urlsafe(40)
MAX_FILE=128*1024**2
_FONT_NAMES={f'OpenAISans-{weight}{style}.woff2'
             for weight in ('Light','Regular','Medium','Semibold','Bold') for style in ('','Italic')}

def _desktop_font(name):
    if name not in _FONT_NAMES:return None
    try:
        directory=os.open(f.DATA/'fonts',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 48<=info.st_size<=262144:return None
            data=stream.read(info.st_size)
            return data if data.startswith(b'wOF2') and len(data)==info.st_size else None
    except OSError:return None

MD=MarkdownIt('commonmark',{'html':False,'breaks':True,'maxNesting':30}).enable(['table','strikethrough']).disable('image')
_code_fence=MD.renderer.rules['fence']
def _diagram_or_code(tokens,idx,options,env):
    token=tokens[idx]
    if token.info.strip().casefold() in ('flow','flowchart'):
        svg=flowchart.render_flowchart(token.content)
        if svg:return '<figure class="local-process">'+svg+'</figure>\n'
    return _code_fence(tokens,idx,options,env)
MD.renderer.rules['fence']=_diagram_or_code

def render_answer(content,sources=()):
    return evidence.link_citations(MD.render(content),sources)

USED={}
def login(proof):
    try:
        stamp,nonce,sig=proof.split('.')
        msg=stamp+'.'+nonce
        if abs(time.time()-int(stamp))>60 or len(nonce)!=32:return False
        if not hmac.compare_digest(sig,hmac.new(SIGNING_KEY,msg.encode(),'sha256').hexdigest()):return False
        for k in list(USED):
            if USED[k]<time.time()-80: USED.pop(k,None)
        if nonce in USED:return False
        USED[nonce]=time.time()
        return True
    except Exception:return False

def status():
    import video
    cfg=f.config()
    selected=(f.ROOT/'engine/config.json').resolve().stem
    return {'ready':f.online(),'name':cfg['name'],'context':cfg.get('context'),'vision':cfg.get('vision'),
            'selected':selected,'running':f.service('is-active'),'busy':chat.lock.locked(),
            'picture':f.image_ready(edit=False),'editImage':f.image_ready(edit=True),
            'pictureModel':f.image_model_name(),'editImageModel':f.IMAGE_EDIT_NAME,
            'video':video.ready(),'voice':dictation.ready()}

def options():
    names=f.command([str(f.ROOT/'engine/select.sh'),'--list'],timeout=8).stdout.decode().splitlines()
    return [{'id':k,'name':json.loads((f.ROOT/'engine'/f'{k}.json').read_bytes())['name']} for k in names if k in ['llama','gyro','qwen4','iq4','inkling','gemma']]

def choice(c,d):
    with c:
        for k,v in d.items():
            if k=='memory':v=str(v)[:4000]
            elif k=='mode' and v in f.MODES:pass
            elif k=='tools':v=bool(v)
            elif k in ('showThinking','predictions','related') and isinstance(v,bool):pass
            elif k=='agents' and v in ('auto','on','off'):pass
            elif k=='web' and v in ('auto','on','off'):pass
            elif k=='theme' and v in ['light','dark']:pass
            elif k=='effort' and v in ['off','low','high']:pass
            elif k=='voice' and v in ['en','nl','ar','de','fr','es','it','pt']:pass
            else:continue
            c.execute('INSERT OR REPLACE INTO preferences VALUES(?,?)',(k,json.dumps(v)))
    return chat.preferences(c)

def api(c,key,d):
    try:
        review=None
        if key in ('desktop','python','canvas','extensions','workspace') and (d.get('inlineReview') is True or 'permissionToken' in d):
            review=approvals.manual(key,d)
        return _api(c,key,d,review)
    except approvals.Review as challenge:
        return challenge.response

def _api(c,key,d,review):
    if key=='canvas':
        import canvas
        return canvas.api(c,d,review,render_answer)
    if key=='extensions':
        import extensions
        return extensions.api(c,d,review)
    if key=='workspace':
        import workspace
        return workspace.api(c,d,review)
    if key=='research_plan':
        import research_plan
        return research_plan.api(chat.jobs.get(d.get('id')),d)
    if key=='signed_updates':
        import signed_updates
        return signed_updates.api(c,d)
    if key=='updates':
        import updates
        return updates.api(c,d)
    if key=='permission':
        if d.get('_desktop') is not True:raise ValueError('Review this request on the desktop.')
        if not isinstance(d.get('id'),str):raise ValueError('Choose an active request.')
        return approvals.decide(chat.jobs.get(d['id']),d)
    if key=='screenshot':
        if d.get('_desktop') is not True:raise ValueError('Screenshots are available on the desktop only.')
        return control.capture_draft(c)
    if key=='dictation':return dictation.api(c,d)
    if key=='state':
        return {'desktop':bool(d.get('_desktop')),'stats':importer.stats(c),'projects':[dict(r) for r in c.execute('SELECT p.*,(SELECT count(*) FROM chats h WHERE h.project_id=p.id) AS chats,(SELECT count(*) FROM files f WHERE f.project_id=p.id) AS files FROM projects p ORDER BY name')],
                'preferences':chat.preferences(c),'modes':{k:v[0] for k,v in f.MODES.items()},'caps':localtools.capabilities(),
                'active':next(iter(chat.running_chats().values()),None)}
    if key=='stats':return stats.snapshot()
    if key=='creations':
        import creations
        return creations.list_items(c,d)
    if key=='status':return media_profiles.status(c,status(),model_profiles.read(c))
    if key=='media':
        if not chat.lock.acquire(False):raise ValueError('Wait for the current task to finish.')
        try:return media_profiles.apply(c,d)
        finally:chat.lock.release()
    if key in ['phone','rotate-phone','revoke-phone','activate-tailnet','pairing']:
        if not d.get('_desktop'):raise ValueError('This action is only available on the PC.')
        if key=='rotate-phone':
            phone.init(rotate=True)
            with phone.LOCK:phone.SESSIONS.clear()
            (phone.PATH/'disabled').unlink(missing_ok=True)
        if key=='revoke-phone':
            phone.PATH.mkdir(mode=0o700,parents=True,exist_ok=True)
            phone.save(phone.PATH/'disabled',b'1')
            with phone.LOCK:phone.SESSIONS.clear()
        if key=='activate-tailnet':phone.enable_tailnet(d.get('headless') is True)
        if key=='pairing':phone.init()
        return phone.details()
    if key=='desktop':
        if d.get('_desktop') is not True:raise ValueError('Desktop access can only be granted on the PC.')
        cid=d.get('id')
        if d.get('draft') is True or d.get('desktopDraft'):
            pending=control.draft(d,new=True)
            settings=control.configure(c,pending,d,review=review)
            return dict(settings,desktopDraft=pending.token if settings['override'] else '')
        if cid:chat.getrow(c,'SELECT id FROM chats WHERE id=?',(cid,))
        if not cid and 'mode' in d and 'defaultMode' not in d:
            cid=chat.uid()
            def create():
                c.execute("INSERT INTO chats VALUES(?,?,?,?,?,'local',NULL)",(cid,'New chat',d.get('project') or None,time.time(),time.time()))
            return dict(control.configure(c,cid,d,create=create,review=review),id=cid)
        return control.configure(c,cid,d,review=review)
    if key=='models':return options()
    if key in ('switch','profiles'):
        if not chat.lock.acquire(False):raise ValueError('Wait for the current task to finish.')
        try:
            if key=='switch' and 'id' not in d:raise ValueError('Choose a model.')
            with auto_route.gate():prefs=model_profiles.apply(c,d,options())
        finally:chat.lock.release()
        return media_profiles.status(c,status(),prefs)
    if key=='power':
        if d.get('action') not in ['start','stop','restart']:raise ValueError('Unknown action.')
        if not chat.lock.acquire(False):raise ValueError('Wait for the current task to finish.')
        try:
            with auto_route.gate():
                if not f.service(d['action']):raise ValueError('Could not control the model service.')
            return media_profiles.status(c,status(),model_profiles.read(c))
        finally:chat.lock.release()
    if key=='list':return chat.list_chats(c,d)
    if key=='sidebar':
        snapshot=chat.sidebar(c,watch=d.get('watch'))
        snapshot['tasks']=tasks.summary(c,d.get('_desktop') is True,d.get('watch'))
        return snapshot
    if key=='mark_read':return chat.mark_read(c,d)
    if key=='delete_chat':return chat.delete_chat(c,d)
    if key=='remove_title':return chat.remove_title(c,d)
    if key=='detail':
        info=chat.detail(c,d)
        if hasattr(importer,'coverage'):info['coverage']=importer.coverage(c,d['id'])
        supplied={}
        for m in info['messages']:
            trace=m.get('trace') or {}
            if not d.get('_desktop'):trace.pop('systemInfo',None)
            if trace.get('sources'):
                trace['sources']=evidence.normalize_sources(trace['sources'])
                supplied[m['id']]=trace['sources']
            if m['role']=='assistant' and len(m['content'])<75000:
                refs=trace.get('sources') or supplied.get(m['parent_id'],[])
                if refs:
                    trace['sources']=refs
                    m['trace']=trace
                m['html']=render_answer(m['content'],refs)
                if m.get('source')=='local':m['privilegeNotice']=answering.risk_notice(m['content'])
        return info
    if key=='project':
        name=d.get('name','').strip()[:100]
        if not name:raise ValueError('Enter a project name.')
        pid=d.get('id') or chat.uid()
        with c:c.execute("INSERT INTO projects VALUES(?,?,?,'local') ON CONFLICT(id) DO UPDATE SET name=excluded.name,instructions=excluded.instructions",(pid,name,d.get('instructions','')[:4000]))
        return {'id':pid}
    if key=='edit':
        with c:
            chat.getrow(c,'SELECT id FROM chats WHERE id=?',(d['id'],))
            if 'title' in d:
                title=d['title'].strip()[:240]
                if not title:raise ValueError('Enter a chat title.')
                c.execute('UPDATE chats SET title=? WHERE id=?',(title,d['id']))
            if 'project' in d:
                c.execute('UPDATE chats SET project_id=? WHERE id=?',(d['project'] or None,d['id']))
            for field in ['archived','pinned']:
                if field in d:
                    c.execute('INSERT OR IGNORE INTO chat_flags(chat_id) VALUES(?)',(d['id'],))
                    c.execute('UPDATE chat_flags SET '+field+'=? WHERE chat_id=?',(int(bool(d[field])),d['id']))
        return {'ok':True}
    if key=='preferences':return choice(c,d)
    if key=='profile':return {'text':f.profile()}
    if key=='tasks':return tasks.manage(c,d)
    if key=='schedule-edit':
        if d.get('_desktop') is not True:raise ValueError('Manage scheduled workflows on the PC.')
        import workflows
        return workflows.edit(d)
    if key=='workflows':
        import workflows
        return workflows.list_workflows()
    if key=='schedule':
        if d.get('_desktop') is not True:raise ValueError('Manage scheduled workflows on the PC.')
        if type(d.get('enabled')) is not bool: raise ValueError('Choose enable or disable.')
        import workflows
        if d.get('enabled'):workflows.enable(d['id'],d.get('digest'))
        else:workflows.disable(d['id'])
        return workflows.list_workflows()
    if key=='files':
        kind=d.get('kind') or None
        found=importer.search_files(c,d.get('q',''),d.get('project') or None,limit=120,kind=kind)
        return [{k:v for k,v in r.items() if k not in ['path']} for r in found]
    if key=='search':
        rows=evidence.normalize_sources(f.research(d.get('q','')))
        if not rows:raise ValueError('Search returned no usable HTTPS links. Try another query.')
        return rows
    if key=='send':
        if type(d.get('autoModel',True)) is not bool:raise ValueError('Choose whether to select the model automatically.')
        d.pop('_approvedDraft',None)
        if d.get('desktopDraft'):
            with control.sending_draft(d):return chat.begin(c,d)
        return chat.begin(c,d)
    if key in ('approve-media','approve_media'):
        import media_prompt
        j=chat.jobs.get(d['id'])
        if not j:raise ValueError('This review is no longer active.')
        return media_prompt.approve(j,d)
    if key in ['job','stop']:
        j=chat.jobs.get(d['id'])
        if not j:return tasks.snapshot(c,d['id'])
        if key=='stop': j['cancel']=True
        result={name:value for name,value in j.copy().items()
                if not name.startswith('_') and name not in ('command','permission')}
        if bool(j.get('_taskDesktop',j.get('_desktop')))!=(d.get('_desktop') is True):
            result.pop('searchPlan',None)
        if result.get('canSteer') and not tasks.can_direct(j,d.get('_desktop') is True):
            result['canSteer']=False
        if d.get('_desktop') is True:
            result.update(approvals.snapshot(j))
        else:
            result.pop('systemInfo',None)
            if result.get('trace'):result['trace']={k:v for k,v in result['trace'].items() if k!='systemInfo'}
        return result
    if key=='document':
        with chat.chat_change():
            r=chat.getrow(c,'SELECT * FROM messages WHERE id=?',(d['id'],))
            title=c.execute('SELECT title FROM chats WHERE id=?',(r['chat_id'],)).fetchone()[0]
            p=localtools.create_document(d['format'],title,r['content'],f.GENERATED)
            with c:aid=chat.add_file(c,r['chat_id'],r['id'],p)
            return {'id':aid,'name':p.name}
    if key=='python':
        execution=d.get('execution','off')
        if execution!='off':
            if d.get('_desktop') is not True:raise ValueError('Direct Python is available only on the PC.')
            cid=d.get('id')
            if d.get('desktopDraft'):cid=control.draft(d)
            elif cid:chat.getrow(c,'SELECT id FROM chats WHERE id=?',(cid,))
            ticket=(execution,control.revision())
            if execution not in ('ask','full') or control.state(c,cid)['mode']!=execution:
                raise ValueError('Desktop access changed. Reopen Python to check the current setting.')
            output,_=control.run(c,cid,'desktop_python',{'code':d['code']},ticket=ticket,review=review)
            return {'output':output}
        return {'output':localtools.run_python(str(d['code'])[:16000])[:32000]}
    raise ValueError('Unknown action.')

def _byte_range(header,size):
    """Resolve a single bounded, open-ended or suffix byte range to [start, end)."""
    match=re.fullmatch(r'bytes=([0-9]{0,20})-([0-9]{0,20})',header.strip(),re.I)
    if not match or size<=0:raise ValueError('Invalid range')
    first,last=match.groups()
    if first:
        start=int(first)
        end=min(size,int(last)+1) if last else size
    elif last:
        start=max(0,size-int(last))
        end=size
    else:raise ValueError('Empty range')
    if start>=end:raise ValueError('Unsatisfiable range')
    return start,end

class Handler(http.server.BaseHTTPRequestHandler):
    mobile=False
    expected_host=HOST
    expected_origin=ORIGIN
    server_version='LocalAI'
    def log_message(self,*a):pass
    def handle(self):
        try: super().handle()
        except (BrokenPipeError,ConnectionResetError,socket.timeout):pass
    def send(self,data,ctype='application/json; charset=utf-8',code=200,headers=None,span=None):
        if not isinstance(data,(bytes,Path)):data=json.dumps(data,ensure_ascii=False).encode()
        length=span[1]-span[0] if span else data.stat().st_size if isinstance(data,Path) else len(data)
        self.send_response(code)
        self.send_header('Content-Type',ctype)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'none'")
        self.send_header('Permissions-Policy','camera=(),geolocation=(),microphone='+('(self)' if self.mobile else '()'))
        self.send_header('Content-Length',str(length))
        for k,v in (headers or {}).items():self.send_header(k,v)
        self.end_headers()
        if self.command=='HEAD':return
        if isinstance(data,Path):
            with data.open('rb') as handle:
                if span:handle.seek(span[0])
                while length:
                    chunk=handle.read(min(length,65536))
                    if not chunk:break
                    self.wfile.write(chunk)
                    length-=len(chunk)
        else:self.wfile.write(data)
    def send_video(self,path):
        size=path.stat().st_size
        headers={'Accept-Ranges':'bytes','Content-Disposition':'inline'}
        ranges=self.headers.get_all('Range',[])
        if self.command=='GET' and ranges and 'If-Range' not in self.headers:
            try:
                start,end=_byte_range(','.join(ranges),size)
            except ValueError:
                headers['Content-Range']=f'bytes */{size}'
                return self.send(b'','video/mp4',416,headers)
            headers['Content-Range']=f'bytes {start}-{end-1}/{size}'
            return self.send(path,'video/mp4',206,headers,span=(start,end))
        return self.send(path,'video/mp4',headers=headers)
    def denied(self):return self.send({'error':'Open Hurghada from the application menu to sign in.'},code=403)
    def authenticated(self):
        try:
            v=http.cookies.SimpleCookie(self.headers.get('Cookie','')).get('localai_session')
            return v and secrets.compare_digest(v.value,SESSION)
        except Exception:return False
    def do_HEAD(self):
        # Use the same host and session checks, including the phone handler.
        return self.do_GET()
    def do_GET(self):
        if self.headers.get('Host')!=self.expected_host:return self.denied()
        url=urlparse(self.path)
        if url.path=='/ready':
            nonce=parse_qs(url.query).get('challenge',[''])[0]
            result={'localAI':True}
            if len(nonce)==64 and all(t in '0123456789abcdef' for t in nonce):
                result['signature']=hmac.new(SIGNING_KEY,b'workspace-ready:'+nonce.encode(),'sha256').hexdigest()
            return self.send(result)
        scripts=('stats.js', 'viewer.js', 'composer.js', 'voice_session.js', 'updates.js', 'workspace.js', 'canvas.js', 'extensions.js', 'tasks.js')
        styles=('stats.css', 'workspace.css', 'canvas.css', 'extensions.css', 'tasks.css')
        if url.path in ['/','/ui.js','/ui.css',*('/'+name for name in styles),'/logo.svg',*('/'+name for name in scripts)]:
            p=f.ROOT/('index.html' if url.path=='/' else url.path[1:])
            data=p
            # The shipped phone proxy allows just the two original asset paths.
            # Serve a combined bundle there without changing its trust boundary.
            if self.mobile:
                if p.name=='index.html':
                    data=p.read_bytes()
                    for name in styles:
                        data=data.replace(f'<link rel="stylesheet" href="/{name}">'.encode(),b'')
                    for name in scripts:
                        data=data.replace(f'<script defer src="/{name}"></script>'.encode(),b'')
                elif p.name=='ui.js':
                    data=b"'use strict';\n"+b'\n;\n'.join((f.ROOT/name).read_bytes() for name in (*scripts,'ui.js'))
                elif p.name=='ui.css':
                    data=p.read_bytes()+b'\n'+b'\n'.join((f.ROOT/name).read_bytes() for name in styles)
            return self.send(data,mimetypes.guess_type(p)[0]+'; charset=utf-8')
        if not self.authenticated():return self.denied()
        if self.path.startswith('/fonts/'):
            data=None if self.mobile else _desktop_font(self.path[len('/fonts/'):])
            return self.send(data,'font/woff2') if data else self.send({},code=404)
        if url.path=='/pairing.json' and not self.mobile and (phone.PATH/'pairing.json').exists() and not (phone.PATH/'disabled').exists():
            return self.send(phone.PATH/'pairing.json','application/octet-stream',headers={'Content-Disposition':'attachment; filename="local-ai-pairing.json"'})
        if url.path!='/file':return self.send({},code=404)
        d=parse_qs(url.query)
        try:
            with contextlib.closing(chat.connect()) as c:
                if d.get('kind')==['canvas']:
                    import canvas
                    name,data=canvas.download(c,d['id'][0],d['doc'][0],d['rev'][0],d.get('as',[''])[0])
                    return self.send(data,'application/octet-stream',headers={'Content-Disposition':'attachment; filename="'+name+'"'})
                table='files' if d.get('kind')==['file'] else 'attachments'
                if d.get('kind')==['upload']:
                    if self.mobile:raise ValueError('Draft unavailable')
                    table='pending'
                row=chat.getrow(c,'SELECT * FROM '+table+' WHERE id=?',(d['id'][0],))
            path=f.allowed_file(row['path'])
            if table=='pending':
                if (path.parent!=(f.DATA/'uploads').resolve() or path.name!=row['id']
                        or Path(row['path']).is_symlink() or not chat._image_candidate(row)):
                    raise ValueError('Invalid draft image')
                chat._source_image(row)
            if d.get('video')==['1'] or d.get('poster')==['1']:
                if row['mime']!='video/mp4':raise ValueError('Not a video')
                if d.get('poster')==['1']:
                    # A poster is a private sidecar, never a sibling of an upload or imported file.
                    if (table!='attachments' or row['source']!='local' or path.parent!=f.GENERATED.resolve()
                            or path.suffix!='.mp4' or Path(row['path']).is_symlink()):
                        raise ValueError('No generated preview')
                    poster=path.with_suffix('.jpg')
                    if f.allowed_file(poster)!=poster:raise ValueError('Invalid preview')
                    return self.send(poster,'image/jpeg')
                return self.send_video(path)
            if d.get('image')==['1'] and row['mime'] in ('image/png','image/jpeg','image/webp','image/gif'):
                return self.send(path,row['mime'])
            name=quote(Path(row['name']).name,safe='')
            return self.send(path,'application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+name})
        except (BrokenPipeError,ConnectionResetError,socket.timeout):return
        except (KeyError,ValueError,OSError):return self.send({'error':'The original file is unavailable.'},code=404)
    def do_POST(self):
        if self.headers.get('Host')!=self.expected_host or self.headers.get('Origin')!=self.expected_origin or self.headers.get('X-Local-AI')!='desktop':return self.denied()
        self.connection.settimeout(180)
        route=urlparse(self.path).path
        if not route.startswith('/api/'):return self.denied()
        key=route[len('/api/'):]
        if self.mobile and key in ('permission','screenshot','login','close-window','schedule','desktop','phone','pairing','revoke-phone','rotate-phone','activate-tailnet'):return self.denied()
        try:
            size=int(self.headers.get('Content-Length','-1'))
            limit={'import':16*1024**3,'upload':MAX_FILE,'dictate':6*1024**2}.get(key,1024**2)
            if not 0<=size<=limit:raise ValueError('That request is too large.')
            if key=='close-window' and not self.mobile:
                if not login(json.loads(self.rfile.read(size))['proof']):return self.denied()
                dictation.close()
                control.invalidate()
                control.clear_drafts()
                return self.send({'ok':True})
            if key=='login':
                if not login(json.loads(self.rfile.read(size))['proof']):return self.denied()
                return self.send({'ok':True},headers={'Set-Cookie':'localai_session='+SESSION+'; Path=/; HttpOnly; SameSite=Strict'})
            if not self.authenticated():return self.denied()
            with contextlib.closing(chat.connect()) as c:
                if key in ['upload','import']:
                    return self.store(c,key,size)
                if key=='dictate':
                    language=dictation.preferences(c,not self.mobile)['language']
                    return self.send({'text':f.transcribe(self.rfile.read(size),language)})
                d=json.loads(self.rfile.read(size))
                if not isinstance(d,dict):raise ValueError('Expected an object.')
                d={k:v for k,v in d.items() if not k.startswith('_')}
                d['_desktop']=not self.mobile
                if self.mobile and key=='workspace':
                    d['_draftDevice']=int(hashlib.sha256(self.client_address[0].encode()).hexdigest()[:15],16)+2
                d['_autoMedia']=True
                if key=='send':d['_orchestrate']=True
                if key=='speech':
                    with tempfile.TemporaryDirectory(dir=f.DATA) as td:
                        audio=localtools.speak(d['text'][:5000],td,voice=chat.preferences(c)['voice'])
                        return self.send(audio,'audio/wav')
                return self.send(api(c,key,d))
        except (BrokenPipeError,ConnectionResetError):pass
        except (ValueError,KeyError,sqlite3.IntegrityError) as e:
            self.send({'error':str(e)[:320]},code=400)
        except Exception as e:
            print('Request failed:',key[:30],type(e).__name__,flush=True)
            self.send({'error':'The operation could not finish. Check the selection and available resources.'},code=500)
    def store(self,c,key,size):
        name=Path(unquote(self.headers.get('X-Name','file')).replace('\\','/')).name.replace('\0','')[:220]
        if name in ['','.','..']:raise ValueError('Choose a file with a valid name.')
        if size>shutil.disk_usage(f.DATA).free-2*1024**3:raise ValueError('Free more disk space before importing.')
        token=chat.uid()
        p=f.DATA/'uploads'/token
        retain=False
        try:
            with p.open('xb') as h:
                remaining=size
                while remaining:
                    b=self.rfile.read(min(remaining,1024**2))
                    if not b:raise ValueError('The upload stopped early.')
                    h.write(b)
                    remaining-=len(b)
            if key=='import':
                return self.send(importer.import_export(c,p))
            mime=mimetypes.guess_type(name)[0] or 'application/octet-stream'
            with c:c.execute('INSERT INTO pending VALUES(?,?,?,?,?,?)',(token,name,str(p),mime,size,time.time()))
            retain=True
            return self.send({'id':token,'name':name,'kind':'upload','size':size,'mime':mime})
        finally:
            if not retain:p.unlink(missing_ok=True)

if __name__=='__main__':
    os.umask(0o077)
    auto_route.recover()
    chat.init()
    httpd=http.server.ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    tasks.start()
    threading.Thread(target=phone.run,args=(Handler,),daemon=True).start()
    signed_updates.ready(httpd)
    httpd.serve_forever()
