"""One local inference lease per turn. No persistent profile or access changes."""
from contextlib import contextmanager
import fcntl
import json
import os
import subprocess
import time

import requests

import features as f
import media_profiles as media
import model_profiles


@contextmanager
def gate(*, wait=False):
    """The desktop and systemd schedules are separate processes sharing one GPU."""
    fd = os.open(f.DATA/'turn.gate', os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_CLOEXEC, 0o600)
    with os.fdopen(fd,'wb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            raise ValueError('Another task is using the local model. Try again when it finishes.') from None
        yield


def editors(profile, *, multiple, lettering, source=True):
    # Favor instruction fidelity for composites and typography. Never pull the
    # alternate profile's encoder into a Normal chat as an automatic fallback.
    klein = ('klein9', 'klein4') if profile == 'unrestricted' else ('klein4',)
    order = ('omni8', *klein) if multiple or lettering else (*klein, 'omni8')
    return [model for model in order if media._image_ready(model, source)]


def choose(c, q, plan):
    """Bind app-owned choices only. resolve() still validates every capability."""
    profile = q['_modelProfile']
    source = bool(q.get('_mediaSource'))
    if q['picture']:
        if 'imageEngine' in q:
            return
        ready = editors(profile, multiple=bool(q.get('_mediaRefs')), lettering=plan.get('lettering'), source=source)
        if not ready:
            raise ValueError('No installed image model can handle this request. Check the model drive or rerun setup.')
        q['imageEngine'] = ready[0]
        return
    if 'videoEngine' in q:
        return
    defaults = media.read(c)[profile]
    seconds = q.get('videoSeconds', defaults['seconds'])
    sound = q.get('videoSound', defaults['sound'])
    # A source-only silent model cannot satisfy a longer or audible job.
    options = ['ltx-open', 'ltx'] if profile == 'unrestricted' else ['ltx']
    if seconds == 5 and sound == 'silent':
        if source:
            options.insert(0, 'wan14')
        options.append('fastwan')
    model = next((name for name in options if media.installed(name)), None)
    if not model:
        raise ValueError('No available video model supports the requested duration and sound.')
    q.update(videoEngine=model, videoSeconds=seconds, videoSound=sound)


def _restart(expected):
    if not f.service('restart'):
        return False
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            if model_profiles._matches(expected):
                return True
        except requests.RequestException:
            pass
        if not f.service('is-active'):
            return False
        time.sleep(.5)
    return False


def recover():
    """Recover a stopped worker's temporary model on server restart."""
    marker = f.ROOT / 'engine/runtime/auto-qwen4'
    if not marker.exists():
        return
    with marker.open('rb') as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        marker.unlink(missing_ok=True)
    if f.service('is-active'):
        f.service('restart')


@contextmanager
def reasoning(job, enabled):
    """Use the best scoring installed reasoning profile for planning and checking.

    The engine launcher checks a live file lock. config.json, UI preferences
    and the user's selected model for manual turns stay untouched.
    """
    engine = f.ROOT / 'engine'
    if (not enabled or model_profiles.selected() == 'qwen4'
            or not (engine/'config/qwen4-run.json').is_file() or not (engine/'qwen4.json').is_file()):
        yield
        return
    cfg = json.loads((engine/'qwen4.json').read_text())
    original = f.config()['model']
    marker = engine/'runtime/auto-qwen4'
    with marker.open('ab') as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another task is using the local reasoning model.') from None
        token = None
        restore = True
        try:
            job['stage'] = 'Loading reasoning model'
            try:
                ready = _restart(cfg['model'])
            except (OSError, subprocess.SubprocessError):
                ready = False
            if ready:
                token = f.TURN_CONFIG.set(cfg)
            else:
                marker.unlink(missing_ok=True)
                restore = False
                if not _restart(original):
                    raise ValueError('The local reasoning model could not start. Check the model drive.')
                job['modelFallback'] = True
            if job.get('cancel'):
                raise InterruptedError()
            yield
        finally:
            if token is not None:
                f.TURN_CONFIG.reset(token)
            if restore:
                job['stage'] = 'Restoring your chat model…'
                marker.unlink(missing_ok=True)
                try:
                    if not _restart(original):
                        job['restartWarning'] = True
                except (OSError, subprocess.SubprocessError):
                    job['restartWarning'] = True
