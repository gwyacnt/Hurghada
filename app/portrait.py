"""Private, two-reference portrait edits. Never accept a command or file path from a model."""
import secrets
import select
import subprocess
import time

import features as f
from portrait_assets import ASSETS

NAME = 'HyperSwap 1b'
KEY = 'portrait'
MODES = ('source','destination')


def ready():
    return ((f.ROOT/'portrait-venv/bin/python').is_file() and
            all((f.ROOT/'studio-models'/name).is_file() for name in ASSETS))


def eligible(plan, q, previous, auto, count, prompt_mode):
    """Apply the specialist only to compatible Auto edits. Never reinterpret a retry."""
    if (q['_modelProfile']!='normal' or plan.get('portraitTransfer') not in MODES
            or plan.get('base') not in (1,2) or count!=2 or plan.get('lettering')
            or plan['steps'] not in (['edit'],['edit','animate'])
            or q.get('pictureShape')!='auto' or prompt_mode!='original'):
        return False
    if previous:
        return previous.get('imageEngine')==KEY
    return auto and 'imageEngine' not in q and ready()


def _run(args, job, check_output):
    deadline=time.monotonic()+120
    failure='The local portrait processor failed. Check the model drive and rerun setup.'
    with subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          bufsize=0,umask=0o077) as proc:
        try:
            while True:
                if job.get('cancel'):
                    raise InterruptedError()
                if time.monotonic()>deadline:
                    raise ValueError('The portrait edit timed out. Please retry.')
                if not select.select([proc.stdout],[],[],.15)[0]:
                    continue
                event=proc.stdout.readline(512).decode('utf-8','replace').strip()
                if not event:
                    try:
                        status=proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        raise ValueError(failure) from None
                    if status!=0:
                        raise ValueError(failure)
                    return
                if event=='expression':
                    job['stage']='Matching the expression'
                elif event=='transfer':
                    job['stage']='Transferring the face'
                elif event=='color':
                    job['stage']='Matching portrait colors'
                elif event=='verify':
                    check_output()
                elif event.startswith('error '):
                    failure=event[6:]
        finally:
            if proc.poll() is None:
                proc.kill()


def render(refs, mode, job, check_output):
    if mode not in MODES or len(refs)!=2 or refs[0]==refs[1]:
        raise ValueError('Choose a reference and a separate destination photo.')
    if not ready():
        raise ValueError('The portrait models are unavailable. Check the model drive or rerun setup.')
    if job.get('cancel'):
        raise InterruptedError()
    job['stage']='Aligning the portraits'
    dest,source=map(f.allowed_file,refs)
    path=f.GENERATED/('Image-'+secrets.token_hex(16)+'.png')
    args=[f.ROOT/'portrait-venv/bin/python','-I','-B',f.ROOT/'portrait_worker.py',dest,source,path,mode]
    try:
        _run(args,job,check_output)
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            raise ValueError('The portrait edit produced no image.')
        return path
    except BaseException:
        path.unlink(missing_ok=True)
        raise
