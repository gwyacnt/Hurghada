"""Private desktop features. Only research() issues an external HTTP request."""
import fcntl, base64, datetime, io, json, os, re, secrets, shutil, subprocess, tempfile, time
from pathlib import Path
from urllib.parse import urlparse, parse_qs, urljoin
from contextlib import contextmanager
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageOps
import importer

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
GENERATED=DATA/'generated'
VOICE=ROOT/'voice'
PICTURES=ROOT/'pictures'
ARCHIVE=importer.ARCHIVE.resolve()
PROFILES=ARCHIVE/'Claude-ready'
MODES={
 'general':('General','Answer the current request clearly and accurately.'),
 'research':('Research','Compare the attached sources. Distinguish evidence and uncertainty. Cite the numbered sources and never invent URLs.'),
 'analysis':('Data analysis','Inspect the available data with the python tool, calculate results, check assumptions and explain the result.'),
 'coding':('Coding','Give runnable code with a short explanation. Test Python in the sandbox when possible. Never claim access to the host shell.'),
 'writing':('Writing','Produce polished, clearly structured writing for the requested audience. For an explicitly requested downloadable file, call create_document.'),
 'study':('Tutor','Teach step by step, with a concrete example and a short practice question when useful.')
}

def command(argv,**kw):
    return subprocess.run(argv,stdin=subprocess.DEVNULL,capture_output=True,check=True,**kw)

def service(action,name='local-ai-engine'):
    return subprocess.run(['systemctl','--user',action,name+'.service'],stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60).returncode==0

def config():
    p=ROOT/'engine/config.json'
    return json.loads(p.read_bytes()) if p.is_file() else {'name':'Strata · starting','model':'local','context':16384,'vision':False,'tools':False}

def allowed_file(p):
    if not p: raise ValueError('This attachment was not included in the export.')
    path=Path(p).resolve()
    if not path.is_file() or not any(path.is_relative_to(base.resolve()) for base in
        [DATA/'uploads',DATA/'imported',GENERATED,ARCHIVE/'private',importer.OPENWEBUI.parent/'uploads']):
        raise ValueError('This file is unavailable.')
    return path

def local_image(path):
    with Image.open(path) as im:
        if im.width*im.height>40000000: raise ValueError('Image exceeds 40 megapixels.')
        im.thumbnail((1280,1280))
        out=io.BytesIO()
        ImageOps.exif_transpose(im).convert('RGB').save(out,format='JPEG',quality=90)
        return 'data:image/jpeg;base64,'+base64.b64encode(out.getvalue()).decode()

def transcribe(wav):
    with tempfile.TemporaryDirectory(dir=DATA) as td:
        p=Path(td)/'sample.wav'
        p.write_bytes(wav)
        r=command([str(VOICE/'whisper-cli'),'-m',str(VOICE/'ggml-base.bin'),'-t','4','-l','auto','-nt','-np','-f',str(p)],timeout=120)
        return r.stdout.decode(errors='replace').strip()

def research(query):
    # This function gets the exact string from a dedicated user field. It is never a model tool.
    q=query.strip()
    if not 1<=len(q)<=350: raise ValueError('Enter a search of 1–350 characters.')
    s=requests.Session()
    s.trust_env=False
    s.headers['User-Agent']='LocalAI/1.0 (desktop research tool)'
    results=[]
    try:
        r=s.get('https://html.duckduckgo.com/html/',params={'q':q},timeout=(6,12),allow_redirects=False)
        doc=BeautifulSoup(r.content[:2000000],'html.parser')
        for d in doc.select('.result'):
            a=d.select_one('.result__a')
            if not a: continue
            url=urljoin(r.url,a.get('href',''))
            u=urlparse(url)
            if u.hostname and u.hostname.endswith('duckduckgo.com'): url=parse_qs(u.query).get('uddg',[''])[0]
            if urlparse(url).scheme not in ['http','https']: continue
            snippet=d.select_one('.result__snippet')
            results.append({'title':a.get_text(' ',strip=True)[:220],'url':url,'text':snippet.get_text(' ',strip=True)[:580] if snippet else ''})
            if len(results)==6: break
    except requests.RequestException: pass
    if not results:
        try:
            r=s.get('https://www.bing.com/search',params={'format':'rss','q':q},timeout=(6,12),allow_redirects=False)
            from xml.etree.ElementTree import fromstring
            if b'<!' in r.content.upper().replace(b'<![CDATA[',b''): raise ValueError('Unexpected XML')
            for item in fromstring(r.content[:2000000]).findall('./channel/item')[:6]:
                url=item.findtext('link') or ''
                if urlparse(url).scheme in ['http','https']:
                    results.append({'title':(item.findtext('title') or '')[:220],'url':url,'text':(item.findtext('description') or '')[:580]})
        except Exception: pass
    if not results: raise ValueError('Search returned no usable results. Try a different query later.')
    return results

def workflows():
    path=ARCHIVE/'private/schedules.json'
    if not path.exists(): return []
    return [{'title':str(w.get('title','Workflow')),'prompt':str(w.get('prompt','')),'schedule':str(w.get('display_schedule',''))} for w in json.loads(path.read_bytes())]

def profile():
    p=PROFILES/'Claude-memory.txt'
    return p.read_text()[:6000] if p.exists() else ''

def generate(prompt,notify,job):
    if not (PICTURES/'sd_turbo.safetensors').exists() or not (PICTURES/'sd-cli').exists():
        raise ValueError('The local image model is not ready.')
    unit='local-ai-engine'
    active=service('is-active',unit)
    if active and not service('stop',unit): raise RuntimeError('Could not pause Qwen.')
    p=GENERATED/('Illustration-'+secrets.token_hex(4)+'.png')
    try:
        with (DATA/'inference.gate').open('a') as gate,tempfile.TemporaryDirectory(dir=DATA) as td:
            fcntl.flock(gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
            notify('Creating a 512 × 512 image locally…')
            src=Path(td)/'prompt.txt'
            src.write_text(prompt[:2000])
            argv=[str(PICTURES/'sd-cli'),'-m',str(PICTURES/'sd_turbo.safetensors'),'--prompt-file',str(src),'--disable-image-metadata','-o',str(p),'-W','512','-H','512','--steps','2','--cfg-scale','1','--sampling-method','euler_a','-t','5','-s',str(secrets.randbelow(2**30))]
            env={**os.environ,'LD_LIBRARY_PATH':str(PICTURES),'GGML_VK_VISIBLE_DEVICES':'0'}
            with subprocess.Popen(argv,cwd=td,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
                limit=time.monotonic()+300
                while proc.poll() is None:
                    if job.get('cancel') or time.monotonic()>limit:
                        proc.kill()
                        proc.wait()
                        if job.get('cancel'):raise InterruptedError()
                        raise ValueError('Image generation exceeded the time limit.')
                    time.sleep(.2)
                if proc.returncode:raise ValueError('The local image generator could not complete this request.')
            with Image.open(p) as im: im.verify()
            return p
    except Exception:
        p.unlink(missing_ok=True)
        raise
    finally:
        if active:
            notify('Restarting Qwen…')
            service('start',unit)

def spec(name,description,props,required):
    return {'type':'function','function':{'name':name,'description':description,'parameters':{'type':'object','properties':{k:{'type':'string','description':v} for k,v in props.items()},'required':required,'additionalProperties':False}}}
TOOLS={
 'clock':spec('clock','Get the current local date, time and time zone.',{},[]),
 'python':spec('python','Run Python code in an isolated offline environment. Print results. Read selected files from /input/ by name. No changes survive.',{'code':'Python source code'},['code']),
 'create_document':spec('create_document','Make a downloadable local file. Use only if asked to create a file. For xlsx use CSV or TSV. For slides use # headings.',{'format':'One of pdf, docx, pptx or xlsx','title':'Short document title','content':'Full document body, headings or spreadsheet data'},['format','title','content']),
 'find_files':spec('find_files','Search the private file index by keywords. Results include names and matched passages. Use only when the user asks about their files.',{'query':'One to five search terms'},['query'])
}
def dispatch(name,args,files,c,project,outputs):
    import localtools as lt
    if name=='clock': return datetime.datetime.now().astimezone().isoformat(timespec='seconds')
    if name=='python': return lt.run_python(str(args['code'])[:18000],files)[:8000]
    if name=='create_document':
        fmt=str(args['format']).lower().lstrip('.')
        if fmt not in ['docx','xlsx','pptx','pdf']: raise ValueError('Unsupported file type.')
        p=lt.create_document(fmt,str(args['title'])[:150],str(args['content'])[:50000],GENERATED)
        outputs.append(p)
        return 'File created and attached to the answer: '+p.name+'. The interface shows the download, do not add a link.'
    if name=='find_files':
        q=str(args['query']).strip()[:100]
        if not q: return 'Specify a keyword.'
        return json.dumps([{'name':f['name'],'excerpt':f.get('snippet','')[:500]} for f in importer.search_files(c,q,project,limit=5)],ensure_ascii=False)
    raise ValueError('No such tool.')

def own_engine_port():
    # Resolve only the fixed IPv4 loopback listener on the supported Linux target.
    # Avoid sending a prompt or bearer key to a port held by another local account.
    try:
        with open('/proc/net/tcp') as page:
            rows=[row.split() for row in page if '0100007F:494E ' in row]
        owners={int(row[7]) for row in rows if row[1]=='0100007F:494E' and row[3]=='0A'}
        return owners=={os.getuid()}
    except (OSError,ValueError,IndexError):return False

def engine_request(path,timeout=5,body=None):
    if not own_engine_port():raise requests.ConnectionError('Local model is not ready under this user account.')
    s=requests.Session()
    s.trust_env=False
    h={'Authorization':'Bearer '+(DATA/'engine.key').read_text().strip()}
    url='http://127.0.0.1:18766/v1/'+path
    if body is not None: return s.post(url,headers=h,json=body,timeout=(4,timeout),stream=True,allow_redirects=False)
    return s.get(url,headers=h,timeout=timeout,allow_redirects=False)

def online():
    try: return engine_request('models',2).status_code==200
    except requests.RequestException: return False

def stream(body,job):
    started=time.monotonic()
    answer=''
    chunks={}
    finished=False
    end_marker=False
    request=dict(body,stream_options={'include_usage':True}) if body.get('stream') else body
    usage={}
    with engine_request('chat/completions',360,request) as r:
        if r.status_code>=400:
            details=r.content[:8192].decode(errors='ignore').lower()
            if any(k in details for k in ['context length','exceeds the available','too many tokens','context size']): raise ValueError('This request exceeds the context window. Shorten it or attach a smaller excerpt.')
            raise ValueError('The local model rejected the request (HTTP '+str(r.status_code)+'). Try a shorter prompt or disable tools.')
        for line in r.iter_lines(chunk_size=1):
            if job.get('cancel'): raise InterruptedError('Stopped.')
            if not line.startswith(b'data:'): continue
            raw=line[5:].strip()
            if raw==b'[DONE]':
                end_marker=True
                break
            if not raw: continue
            event=json.loads(raw)
            if event.get('error'): raise ValueError('The local engine could not complete this request.')
            if isinstance(event.get('usage'),dict):usage=event['usage']
            if not event.get('choices'): continue
            choice=event['choices'][0]
            if choice.get('finish_reason'):
                finished=True
                if choice['finish_reason']=='length':job['truncated']=True
            delta=choice.get('delta',{})
            if delta.get('content'):
                if not answer: job['first']=round(time.monotonic()-started,2)
                answer+=delta['content']
                job['text']=answer
                job['stage']='Writing'
            for call in delta.get('tool_calls') or []:
                slot=chunks.setdefault(call.get('index',0),{'id':'','type':'function','function':{'name':'','arguments':''}})
                if call.get('id'):slot['id']=call['id']
                for k,v in (call.get('function') or {}).items():
                    if k in ['name','arguments'] and v:slot['function'][k]+=v if isinstance(v,str) else json.dumps(v)
    if not finished:
        if not end_marker or chunks or not answer:raise ValueError('The model connection closed before finishing. Your message is saved. Retry to get a complete answer.')
        job['truncated']=True
    if job.get('truncated') and chunks:raise ValueError('The model ran out of space while preparing a tool call. Try a smaller request.')
    if all(type(usage.get(key)) is int for key in ('prompt_tokens','completion_tokens')):
        totals=job.setdefault('usage',{'input':0,'output':0,'requests':0})
        totals['input']+=usage['prompt_tokens']
        totals['output']+=usage['completion_tokens']
        totals['requests']+=1
        thinking=(usage.get('completion_tokens_details') or {}).get('reasoning_tokens')
        if type(thinking) is int:totals['reasoning']=totals.get('reasoning',0)+thinking
    calls=list(chunks.values())
    for call in calls:
        if not call['id']:call['id']='call_'+secrets.token_hex(6)
    return answer,calls
