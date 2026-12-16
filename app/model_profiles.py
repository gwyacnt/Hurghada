"""One resident inference server, two preferences. Never alter access or tool settings."""
import json
import subprocess
import time
import features as f

NAMES=('normal','unrestricted')

def selected():
    return (f.ROOT/'engine/config.json').resolve().stem

def read(c):
    row=c.execute("SELECT value FROM preferences WHERE id='modelProfiles'").fetchone()
    value=json.loads(row[0]) if row else {}
    active=value.get('active','normal')
    if active not in NAMES:active='normal'
    live=selected()
    # Respect an external model change made by the installer or command line.
    names={'normal':value.get('normal','qwen4'),'unrestricted':value.get('unrestricted','gemma')}
    names[active]=live
    return dict(active=active,**names)

def _matches(model):
    try:
        with f.engine_request('models',3) as r:
            return r.ok and any(row.get('id')==model for row in r.json().get('data',[]))
    except (ValueError,TypeError,OSError,AttributeError):return False

def load(target):
    f.command([str(f.ROOT/'engine/select.sh'),target],timeout=75)
    if not f.service('start'):raise ValueError('Could not start the model service.')
    model=f.config()['model']
    start=time.monotonic()
    while time.monotonic()-start<225:
        if _matches(model):return
        if time.monotonic()-start>6 and not f.service('is-active'):break
        time.sleep(1)
    raise ValueError('The selected model did not become ready. Check the model drive and available memory.')

def apply(c,request,options):
    before=read(c)
    after=before.copy()
    active=request.get('active',before['active'])
    if active not in NAMES:raise ValueError('Unknown model mode.')
    after['active']=active
    allowed={entry['id'] for entry in options}
    for key in NAMES:
        if key in request:
            choice=request[key]
            if not isinstance(choice,str) or choice not in allowed:raise ValueError('Choose an installed model for each mode.')
            after[key]=choice
    if 'id' in request:
        after[active]=request['id']
    target=after[active]
    if not isinstance(target,str) or target not in allowed:
        raise ValueError('Choose an available model in Settings and tools → Model.')
    old=selected()
    try:
        if old!=target or not f.online():load(target)
        with c:
            c.execute("INSERT OR REPLACE INTO preferences(id,value) VALUES ('modelProfiles',?)",(json.dumps(after),))
    except (OSError,ValueError,KeyError,subprocess.SubprocessError,RuntimeError) as error:
        if selected()!=old and old in allowed:
            try:load(old)
            except Exception:
                raise ValueError('Could not restore the previous model. Select an available model in Settings.') from error
        raise ValueError('Could not load the model. Your previous mode was retained. Check the model drive and available memory.') from error
    return after
