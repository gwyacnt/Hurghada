"""Private desktop features. Only the research modules contact external websites."""
import fcntl, base64, datetime, io, json, os, re, secrets, shutil, subprocess, tempfile, time
from pathlib import Path
from contextlib import contextmanager
from contextvars import ContextVar
import requests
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
 'diagrams':('Diagrams','Explain visually. Unless the user requests another format, include a fenced flow block with one line of 3 to 6 short concrete stage labels joined by ->. Show the real sequence, with a plain-language explanation.'),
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

TURN_CONFIG=ContextVar('turn_config',default=None)

def config():
    if TURN_CONFIG.get() is not None:return TURN_CONFIG.get()
    p=ROOT/'engine/config.json'
    return json.loads(p.read_bytes()) if p.is_file() else {'name':'Strata · starting','model':'local','context':16384,'vision':False,'tools':False}

def allowed_file(p):
    if not p: raise ValueError('This attachment was not included in the export.')
    path=Path(p).resolve()
    if not path.is_file() or not any(path.is_relative_to(base.resolve()) for base in
        [DATA/'uploads',DATA/'imported',GENERATED,ARCHIVE/'private',importer.OPENWEBUI.parent/'uploads']):
        raise ValueError('This file is unavailable.')
    return path

def local_image(path,*,limit=1280):
    with Image.open(path) as im:
        if im.width*im.height>40000000: raise ValueError('Image exceeds 40 megapixels.')
        im.thumbnail((limit,limit))
        out=io.BytesIO()
        ImageOps.exif_transpose(im).convert('RGB').save(out,format='JPEG',quality=90)
        return 'data:image/jpeg;base64,'+base64.b64encode(out.getvalue()).decode()

# The bundled multilingual base model has 99 language tokens (whisper.cpp IDs 0–98).
DICTATION_LANGUAGES = {
    'auto': 'Automatic detection', 'en': 'English', 'nl': 'Dutch', 'ar': 'Arabic',
    'de': 'German', 'fr': 'French', 'es': 'Spanish', 'it': 'Italian',
    'af': 'Afrikaans', 'sq': 'Albanian', 'am': 'Amharic', 'hy': 'Armenian',
    'as': 'Assamese', 'az': 'Azerbaijani', 'ba': 'Bashkir', 'eu': 'Basque',
    'be': 'Belarusian', 'bn': 'Bengali', 'bs': 'Bosnian', 'br': 'Breton',
    'bg': 'Bulgarian', 'my': 'Burmese', 'ca': 'Catalan', 'zh': 'Chinese',
    'hr': 'Croatian', 'cs': 'Czech', 'da': 'Danish', 'et': 'Estonian',
    'fo': 'Faroese', 'fi': 'Finnish', 'gl': 'Galician', 'ka': 'Georgian',
    'el': 'Greek', 'gu': 'Gujarati', 'ht': 'Haitian Creole', 'ha': 'Hausa',
    'haw': 'Hawaiian', 'he': 'Hebrew', 'hi': 'Hindi', 'hu': 'Hungarian',
    'is': 'Icelandic', 'id': 'Indonesian', 'ja': 'Japanese', 'jw': 'Javanese',
    'kn': 'Kannada', 'kk': 'Kazakh', 'km': 'Khmer', 'ko': 'Korean',
    'lo': 'Lao', 'la': 'Latin', 'lv': 'Latvian', 'ln': 'Lingala',
    'lt': 'Lithuanian', 'lb': 'Luxembourgish', 'mk': 'Macedonian', 'mg': 'Malagasy',
    'ms': 'Malay', 'ml': 'Malayalam', 'mt': 'Maltese', 'mr': 'Marathi',
    'mn': 'Mongolian', 'mi': 'Māori', 'ne': 'Nepali', 'no': 'Norwegian',
    'nn': 'Norwegian Nynorsk', 'oc': 'Occitan', 'ps': 'Pashto', 'fa': 'Persian',
    'pl': 'Polish', 'pt': 'Portuguese', 'pa': 'Punjabi', 'ro': 'Romanian',
    'ru': 'Russian', 'sa': 'Sanskrit', 'sr': 'Serbian', 'sn': 'Shona',
    'sd': 'Sindhi', 'si': 'Sinhala', 'sk': 'Slovak', 'sl': 'Slovenian',
    'so': 'Somali', 'su': 'Sundanese', 'sw': 'Swahili', 'sv': 'Swedish',
    'tl': 'Tagalog', 'tg': 'Tajik', 'ta': 'Tamil', 'tt': 'Tatar',
    'te': 'Telugu', 'th': 'Thai', 'bo': 'Tibetan', 'tr': 'Turkish',
    'tk': 'Turkmen', 'uk': 'Ukrainian', 'ur': 'Urdu', 'uz': 'Uzbek',
    'vi': 'Vietnamese', 'cy': 'Welsh', 'yi': 'Yiddish', 'yo': 'Yoruba',
}
DICTATION_MAX_BYTES = 180 * 16000 * 2 + 65536
_NO_SPEECH = 'No clear speech detected. Check the microphone level and try speaking closer to it.'


def _dictation_audio(wav):
    """Check the container and pass only canonical mono PCM to the decoder."""
    import struct
    invalid = 'Use a 16 kHz mono WAV recording with 16-bit PCM audio.'
    too_long = 'Record up to 3 minutes at a time.'
    if not isinstance(wav, (bytes, bytearray)) or len(wav) < 44:
        raise ValueError(invalid)
    if len(wav) > DICTATION_MAX_BYTES:
        raise ValueError(too_long)
    if struct.unpack_from('<4sI4s', wav) != (b'RIFF', len(wav) - 8, b'WAVE'):
        raise ValueError(invalid)
    fmt = audio = None
    pos = 12
    while pos < len(wav):
        if pos + 8 > len(wav):
            raise ValueError(invalid)
        kind, size = struct.unpack_from('<4sI', wav, pos)
        pos += 8
        end = pos + size
        if end + (size & 1) > len(wav):
            raise ValueError(invalid)
        if kind == b'fmt ':
            if fmt is not None or size not in (16, 18, 40):
                raise ValueError(invalid)
            codec, *fmt = struct.unpack_from('<HHIIHH', wav, pos)
            # WAVE_FORMAT_EXTENSIBLE must identify PCM and 16 valid bits.
            if codec == 65534:
                if (size != 40 or struct.unpack_from('<HH', wav, pos + 16) != (22, 16)
                        or wav[pos+24:end] != bytes.fromhex('0100000000001000800000aa00389b71')):
                    raise ValueError(invalid)
            elif codec != 1 or size == 40 or (size == 18 and wav[pos+16:end] != b'\0\0'):
                raise ValueError(invalid)
            if fmt != [1, 16000, 32000, 2, 16]:
                raise ValueError(invalid)
        elif kind == b'data':
            if fmt is None or audio is not None or size % 2:
                raise ValueError(invalid)
            audio = memoryview(wav)[pos:end]
        pos = end + (size & 1)
    if audio is None or len(wav) - len(audio) > 65536:
        raise ValueError(invalid)
    if len(audio) > 180 * 32000:
        raise ValueError(too_long)
    if len(audio) < 16000:
        raise ValueError('Recording too short. Speak for at least half a second and try again.')

    # Require six active 20 ms frames, ignoring DC offsets and isolated clicks.
    # This gate only screens quiet input. Whisper still decides whether it hears speech.
    samples = audio.cast('h')  # Debian x86-64 uses little-endian samples.
    active = 0
    for start in range(0, len(samples) - 319, 320):
        frame = samples[start:start + 320]
        if 320 * sum(x*x for x in frame) - sum(frame)**2 > (320 * 55)**2:
            active += 1
            if active == 6:
                break
    if active < 6:
        raise ValueError(_NO_SPEECH)
    header = struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', len(audio)+36, b'WAVEfmt ', 16,
                         1, 1, 16000, 32000, 2, 16, b'data', len(audio))
    return header + audio


def transcribe(wav, language='auto'):
    """Transcribe one recording locally. Audio and plain text travel over pipes only."""
    if not isinstance(language, str) or language not in DICTATION_LANGUAGES:
        raise ValueError('Choose a supported dictation language or automatic detection.')
    audio = _dictation_audio(wav)
    cli, model = VOICE/'whisper-cli', VOICE/'ggml-base.bin'
    unavailable = 'Local dictation is unavailable. Install the Whisper speech recognition files and try again.'
    if not cli.is_file() or not os.access(cli, os.X_OK) or not model.is_file():
        raise ValueError(unavailable)
    try:
        # Independent opens conflict across both request threads and local app processes.
        with model.open('rb') as guard:
            try:
                fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Another recording is being transcribed. Try again when it finishes.') from None
            result = subprocess.run(
                [str(cli), '-m', str(model), '-ng', '-t', '4', '-l', language, '-sns',
                 '-nt', '-np', '-otxt', '-of', '-', '-f', '-'],
                input=audio, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise ValueError('Dictation timed out. Try a shorter recording.') from None
    except subprocess.CalledProcessError:
        raise ValueError('Whisper could not transcribe the recording. Check the local speech model and try again.') from None
    except OSError:
        raise ValueError(unavailable) from None
    text = ' '.join(result.stdout.decode('utf-8', errors='replace').split())
    text = re.sub(r'(?i)[\[(]\s*(?:blank[_ ]audio|silence|music|no speech|inaudible|applause|noise)\s*[\])]', '', text)
    if not any(char.isalnum() for char in text):
        raise ValueError(_NO_SPEECH)
    return ' '.join(text.split())


def research(query):
    import web_search
    q=query.strip()
    if not 1<=len(q)<=350: raise ValueError('Enter a search of 1–350 characters.')
    results=web_search.search(q,limit=6)
    if not results: raise ValueError('Search returned no usable results. Try a different query later.')
    return results

def workflows():
    path=ARCHIVE/'private/schedules.json'
    if not path.exists(): return []
    return [{'title':str(w.get('title','Workflow')),'prompt':str(w.get('prompt','')),'schedule':str(w.get('display_schedule',''))} for w in json.loads(path.read_bytes())]

def profile():
    p=PROFILES/'Claude-memory.txt'
    return p.read_text()[:6000] if p.exists() else ''

from video_assets import IMAGE_EDIT_NAME

def image_ready(edit=False):
    import media_render
    return media_render.installed() or (not edit and
        all((PICTURES/name).is_file() for name in ('sd-cli','sd_turbo.safetensors')))

def image_model_name():
    import media_render
    return IMAGE_EDIT_NAME if media_render.installed() else 'SD-Turbo'

def edit_region(region,source,shape):
    """Validate normalized left, top, right, bottom edges before saving or rendering."""
    if source is None or shape!='auto':
        raise ValueError('Select one source image and use automatic sizing to edit a region.')
    if (type(region) is not list or len(region)!=4 or
            any(type(x) not in (int,float) or not 0<=x<=1 for x in region) or
            region[0]>=region[2] or region[1]>=region[3]):
        raise ValueError('Select a nonempty rectangle within the image.')
    return [float(x) for x in region]

def generate(prompt,notify,job,source=None,shape='auto',region=None,engine='klein4',references=()):
    import media_profiles, media_render
    if type(engine) is not str or engine not in media_profiles.IMAGE_NAMES:
        raise ValueError('Unknown image model.')
    if not isinstance(references,(list,tuple)) or len(references)>=media_profiles.MAX_IMAGES:
        raise ValueError('Choose up to four reference images.')
    if references and (not source or region is not None):
        raise ValueError('Multiple references require a full-image edit.')
    if region is not None:region=edit_region(region,source,shape)
    if engine!='klein4' or references:
        return media_render.image(prompt,notify,job,source,shape,region=region,engine=engine,references=references)
    if region is not None:
        return media_render.image(prompt,notify,job,source,shape,region=region)
    if source is not None or media_render.installed():
        return media_render.image(prompt,notify,job,source,shape)
    if shape not in ('auto', 'square'):
        raise ValueError('Install the image editor to use a different aspect ratio.')
    media_render.validate_prompt(prompt)
    return _legacy_image(prompt,notify,job)

def _legacy_image(prompt,notify,job):
    if not (PICTURES/'sd_turbo.safetensors').exists() or not (PICTURES/'sd-cli').exists():
        raise ValueError('The local image model is not ready.')
    unit='local-ai-engine'
    active=service('is-active',unit)
    if active and not service('stop',unit): raise RuntimeError('Could not pause the language model.')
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
            notify('Restarting the language model…')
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
        hits=importer.search_files(c,q,project,limit=40)
        # A project is a retrieval boundary, including the personal (unfiled) scope.
        return json.dumps([{'name':r['name'],'excerpt':r.get('snippet','')[:500]}
                           for r in hits if r.get('project_id')==project][:5],ensure_ascii=False)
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

class ToolProtocolError(ValueError):
    """The model printed control syntax in the answer channel."""


# Only structured tool_calls deltas can request an action. A printed template
# token is a failed response, never a command to decode, execute or display.
_TAGS = tuple(prefix + name for prefix in ('<', '</', '<|')
              for name in ('tool_call', 'tool_calls', 'function_call', 'tool_response', 'tool_result'))
_SPECIAL = ('<function=', '<|python_tag|>', '<｜tool▁call', '<|tool_calls_section_')
_PROTOCOL = re.compile(
    r'(?:' + '|'.join(map(re.escape, _TAGS)) + r')(?=[\s=/>|]|$)|'
    + '|'.join(map(re.escape, _SPECIAL)) + r'|\bcall:[\w.-]{1,128}[ \t]*\{', re.I)
_TAG_PREFIXES = {tag[:n] for tag in _TAGS + _SPECIAL for n in range(1, len(tag) + 1)}
_UNFINISHED = tuple(tag for tag in _TAG_PREFIXES
                    if tag.startswith(('<tool_', '</tool_', '<|tool', '<｜tool', '<function_', '</function_',
                                       '<|function_', '<|python_')))
_CALL_PREFIX = re.compile(r'\b(?:c|ca|cal|call|call:[\w.-]{0,128}[ \t]*)\Z', re.I)


def validate_model_text(text) -> str:
    if not isinstance(text, str) or _PROTOCOL.search(text) or text.lower().endswith(_UNFINISHED):
        raise ToolProtocolError('The model returned an invalid tool request. Please retry.')
    return text


def _text_delta(pending, chunk):
    if chunk is None:  # Flush ordinary trailing text, but reject a cut-off tool token.
        return validate_model_text(pending), ''
    if not isinstance(chunk, str):
        raise ToolProtocolError('Unexpected answer format from the local model.')
    text = pending + chunk
    # A tag can span any number of SSE deltas. Only hold back the ambiguous
    # suffix, so ordinary text and code can still stream immediately.
    start = text.rfind('<')
    if start < 0 or text[start:].lower() not in _TAG_PREFIXES:
        candidate = _CALL_PREFIX.search(text)
        start = candidate.start() if candidate else len(text)
    return validate_model_text(text[:start]), text[start:]


def stream(body,job,*,timeout=360):
    started=time.monotonic()
    # This call alone. A later unmeasured tool turn must not inherit its predecessor.
    job.pop('_lastUsage',None)
    answer=''
    pending=''
    chunks={}
    finished=False
    end_marker=False
    request=dict(body,stream_options={'include_usage':True}) if body.get('stream') else body
    usage={}

    def publish(chunk):
        nonlocal pending, answer
        try:
            visible,pending=_text_delta(pending,chunk)
        except ToolProtocolError:
            job['text']=''
            raise
        if visible:
            if not answer: job['first']=round(time.monotonic()-started,2)
            answer+=visible
            job['text']=answer
            job['stage']='Writing'

    with engine_request('chat/completions',timeout,request) as r:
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
            # Only the phase is public. Do not copy model reasoning into answers or logs.
            if not answer and (delta.get('reasoning_content') or delta.get('reasoning')):
                job['stage']='Thinking'
            if delta.get('content') is not None:
                publish(delta['content'])
            for call in delta.get('tool_calls') or []:
                slot=chunks.setdefault(call.get('index',0),{'id':'','type':'function','function':{'name':'','arguments':''}})
                if call.get('id'):slot['id']=call['id']
                for k,v in (call.get('function') or {}).items():
                    if k in ['name','arguments'] and v:slot['function'][k]+=v if isinstance(v,str) else json.dumps(v)
    if pending: publish(None)
    if not finished:
        if not end_marker or chunks or not answer:raise ValueError('The model connection closed before finishing. Your message is saved. Retry to get a complete answer.')
        job['truncated']=True
    if job.get('truncated') and chunks:raise ValueError('The model ran out of space while preparing a tool call. Try a smaller request.')
    if all(type(usage.get(key)) is int and 0<=usage[key]<2**53 for key in ('prompt_tokens','completion_tokens')):
        job['_lastUsage']={'input':usage['prompt_tokens'],'output':usage['completion_tokens']}
        totals=job.setdefault('usage',{'input':0,'output':0,'requests':0})
        totals['input']+=usage['prompt_tokens']
        totals['output']+=usage['completion_tokens']
        totals['requests']+=1
        details=usage.get('completion_tokens_details')
        thinking=details.get('reasoning_tokens') if isinstance(details,dict) else None
        if type(thinking) is int and 0<=thinking<=usage['completion_tokens']:
            totals['reasoning']=totals.get('reasoning',0)+thinking
    calls=list(chunks.values())
    for call in calls:
        if not call['id']:call['id']='call_'+secrets.token_hex(6)
    return answer,calls
