"""One-use reviews for the authenticated desktop. No commands or tokens enter chat traces."""
from contextlib import contextmanager
import hashlib
import json
import secrets
import threading
import time


SECONDS = 120
_lock = threading.Lock()
_manual = {}
_EXPIRED = 'This approval expired or is no longer available. Please retry.'


def _card(title, description, label, command):
    card = dict(token=secrets.token_urlsafe(32), title=title, description=description,
                allowLabel=label, expires=time.time() + SECONDS)
    if command is not None:
        card['command'] = command
    return card


def live(job, epoch):
    import chat, control
    return (job.get('_desktop') is True and not job.get('done') and not job.get('cancel')
            and chat.jobs.get(job.get('id')) is job and control.revision() == epoch)


class _Pending:
    def __init__(self, job, epoch, card):
        self.target = (job['id'], job['chat'], job['user'])
        self.epoch = epoch
        self.card = card
        self.deadline = time.monotonic() + SECONDS
        self.ready = threading.Event()
        self.allowed = False

    def valid(self, job):
        return (self.target == (job.get('id'), job.get('chat'), job.get('user'))
                and time.monotonic() < self.deadline and live(job, self.epoch))


def ask(job, epoch, title, description, label, *, command=None):
    """Wait in the job worker, without a database transaction or the review lock."""
    with _lock:
        if not live(job, epoch) or '_permission' in job:
            raise ValueError(_EXPIRED)
        pending = _Pending(job, epoch, _card(title, description, label, command))
        previous = job.get('stage','Working')
        job['stage'] = 'Waiting for desktop approval'
        job['_permission'] = pending
    try:
        import tasks
        tasks.needs_review(job)
        while True:
            pending.ready.wait(.1)
            if job.get('cancel'):
                raise InterruptedError('Stopped.')
            if not pending.valid(job):
                raise ValueError(_EXPIRED)
            if pending.ready.is_set():
                return pending.allowed
    finally:
        with _lock:
            if job.get('_permission') is pending:
                job.pop('_permission')
                if job.get('stage') == 'Waiting for desktop approval':
                    job['stage'] = previous


def decide(job, data):
    """A poll or stop request, a different job, or a stale token cannot grant consent."""
    token = data.get('token')
    with _lock:
        pending = job.get('_permission') if job else None
        if (data.get('_desktop') is not True or not pending or pending.ready.is_set()
                or data.get('id') != job['id'] or not pending.valid(job)
                or type(data.get('allow')) is not bool or not isinstance(token, str)
                or not token.isascii() or not secrets.compare_digest(pending.card['token'], token)):
            raise ValueError(_EXPIRED)
        pending.allowed = data['allow']
        pending.ready.set()
        return {'ok': True}


@contextmanager
def command(job, epoch, text):
    """Display the exact shell input during review and execution, then discard it."""
    if job is None:  # Manually entered Python has its own panel.
        yield
        return
    with _lock:
        if not live(job, epoch) or '_command' in job:
            raise ValueError(_EXPIRED)
        job['_command'] = (epoch, text)
    try:
        yield
    finally:
        with _lock:
            job.pop('_command', None)


def snapshot(job):
    """Only the desktop job endpoint may include these ephemeral fields."""
    result = {}
    with _lock:
        pending = job.get('_permission')
        if pending and not pending.ready.is_set() and pending.valid(job):
            result['permission'] = dict(pending.card)
        command = job.get('_command')
        if command and live(job, command[0]):
            result['command'] = command[1]
    return result


class Review(Exception):
    """Return a challenge to a settings or manual Python panel before acting."""
    def __init__(self, **response):
        super().__init__('Desktop review required')
        self.response = response


def manual(key, data):
    """Bind the settings/panel decision to the exact original action and desktop revision."""
    import control
    if key not in ('desktop', 'python', 'extensions', 'canvas', 'workspace') or data.get('_desktop') is not True or data.get('inlineReview') is not True:
        raise ValueError(_EXPIRED)
    original = {k:v for k,v in data.items() if k not in ('permissionToken', 'allow')}
    digest = hashlib.sha256(json.dumps([key, original], sort_keys=True, allow_nan=False).encode()).digest()
    epoch = control.revision()
    approved = 'permissionToken' in data
    if approved or 'allow' in data:
        token = data.get('permissionToken')
        with _lock:
            saved = _manual.pop(token, None) if isinstance(token, str) else None
        if (not saved or saved[:2] != (digest, epoch) or saved[2] <= time.monotonic()
                or type(data.get('allow')) is not bool):
            raise ValueError(_EXPIRED)
        if not data['allow']:
            raise Review(denied=True)

    def verify(title, description, label, *, command=None):
        if epoch != control.revision():
            raise ValueError(_EXPIRED)
        # Connector review covers the resolved directory and server file digest too.
        command_digest = hashlib.sha256((command or '').encode()).digest() if key in ('extensions','workspace') else None
        if approved:
            if command_digest != saved[3]:
                raise ValueError(_EXPIRED)
            return True
        card = _card(title, description, label, command)
        with _lock:
            now = time.monotonic()
            for token, (_, _, until, _) in list(_manual.items()):
                if until <= now:
                    _manual.pop(token)
            if len(_manual) >= 64:
                _manual.pop(next(iter(_manual)))
            _manual[card['token']] = digest, epoch, now + SECONDS, command_digest
        raise Review(permission=card)
    return verify
