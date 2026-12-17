"""One reviewed, signed code update at backend startup, before app imports.

This bootstrap and server.py are never update targets. No release script is run.
The signed inventory binds every ZIP file except the detached signature itself.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import io
import json
import os
import threading
import time
from pathlib import Path
import re
import stat
import tempfile
import zipfile


_ROOT = Path(__file__).resolve().parent
SIGNATURE = 'packaging/update.ed25519.json'
_FORMAT = 'qwen-desk-kit/code-update/1'
_CODE = re.compile(r'[A-Za-z0-9_-]+\.(?:py|js|css|html)')
_FIXED = {'server.py', 'signed_updates.py', 'integration.py'}
_HASH = re.compile('[0-9a-f]{64}')
_TAG = re.compile(r'v(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}')
_ERROR = 'The signed update was rejected or rolled back. Check the trusted key and use ./setup for incompatible releases.'


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _require(ok):
    if not ok:
        raise ValueError('Untrusted or incompatible update. Use ./setup from a reviewed checkout.')


def _directory(path, private=False):
    st = path.lstat()
    _require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid()
             and not st.st_mode & (0o077 if private else 0o022))


def _read(path, limit=2**21):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        st = os.fstat(f.fileno())
        _require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
                 and not st.st_mode & 0o022 and st.st_size <= limit)
        data = f.read(limit + 1)
        _require(len(data) == st.st_size)
        return data


def _sync(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _put(path, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fchmod(out.fileno(), mode)
            os.fsync(out.fileno())
            os.replace(temp, path)
            _sync(path.parent)
        finally:
            temp.unlink(missing_ok=True)


def _store():
    return _ROOT / 'data' / 'updates'


@contextlib.contextmanager
def _lock():
    store = _store()
    _directory(_ROOT, True)
    _directory(store.parent)
    _directory(store, True)
    _require(_read(_ROOT / '.qwen-desk-kit', 16) == b'1\n')
    fd = os.open(store, os.O_NOFOLLOW | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield store
    finally:
        os.close(fd)


def _publisher(store):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    key = serialization.load_pem_public_key(_read(store / 'publisher.pem', 4096))
    _require(isinstance(key, Ed25519PublicKey))
    raw = key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return key, digest(raw)


def _proof(data, key):
    """Authenticate the release before using any metadata to select paths."""
    envelope = json.loads(data)
    payload = envelope['payload']
    key.verify(bytes.fromhex(envelope['signature']), canonical(payload))
    _require(payload['format'] == _FORMAT and _TAG.fullmatch(payload['base']) and _TAG.fullmatch(payload['version']))
    files, before = payload['files'], payload['before']
    _require(isinstance(files, dict) and isinstance(before, dict) and 1 <= len(before) <= 1000)
    _require(all(_HASH.fullmatch(h) for h in files.values()))
    _require(set(before) == {n[4:] for n in files if n.startswith('app/') and _CODE.fullmatch(n[4:])})
    _require({'updates.py', 'server.py', 'signed_updates.py'} <= set(before))
    for name, old in before.items():
        _require(_CODE.fullmatch(name) and _HASH.fullmatch(old))
        if name in _FIXED:
            _require(old == files['app/' + name])
    return payload


def _changed(proof):
    return {name: old for name, old in proof['before'].items() if old != proof['files']['app/' + name]}


def _verify(store, ticket):
    # Imported only *after* possible rollback. Before that, app modules may be mixed.
    import updates
    key, fingerprint = _publisher(store)
    _require(ticket['fingerprint'] == fingerprint)
    tag, sha = ticket['tag'], ticket['revision']
    _require(updates._SHA.fullmatch(sha) and updates._version(tag) > updates._version(updates.VERSION))
    raw = _read(store / 'source.zip', updates._MAX)
    _require(digest(raw) == ticket['digest'])
    updates._check_archive(io.BytesIO(raw), tag, sha)
    prefix = 'Hurghada-' + sha + '/'
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        info = archive.getinfo(prefix + SIGNATURE)
        _require(info.file_size <= 1024**2)
        signed = archive.read(info)
        proof = _proof(signed, key)
        _require(proof['version'] == tag and proof['base'] == updates.VERSION)
        files = proof['files']
        _require(set(files) | {SIGNATURE} == {i.filename[len(prefix):] for i in archive.infolist() if not i.is_dir()}
                 and SIGNATURE not in files)
        manifest = archive.read(prefix + 'packaging/manifest.txt').decode().splitlines()
        _require({'app/' + n for n in manifest} == {n for n in files if n.startswith('app/')})
        changed = _changed(proof)
        _require('updates.py' in changed)
        new = {}
        for path, expected in files.items():
            data = archive.read(prefix + path)
            _require(digest(data) == expected)
            if path.startswith('app/') and path[4:] in changed:
                name = path[4:]
                _require(len(data) <= 2**21)
                data.decode('utf-8')
                if name.endswith('.py'):
                    compile(data, name, 'exec', dont_inherit=True)
                new[name] = data
    for name, expected in proof['before'].items():
        _require(digest(_read(_ROOT / name)) == expected)
    return signed, proof, new


def _rollback(store):
    """A pending journal always means restore the complete previous set first."""
    journal = store / 'rollback.pending'
    _directory(journal, True)
    key, _ = _publisher(store)
    proof = _proof(_read(journal / 'proof.json'), key)
    changed = _changed(proof)
    # Verify all backups before restoring any. Never write paths from a local journal.
    previous = {}
    for name, old in changed.items():
        path = journal / name
        data = _read(path)
        _require(digest(data) == old and digest(_read(_ROOT / name)) in (old, proof['files']['app/' + name]))
        previous[name] = (data, path.lstat().st_mode & 0o700)
    for name, (data, mode) in previous.items():
        _put(_ROOT / name, data, mode)
    _finish(store, 'restored-' + proof['base'] + '-' + os.urandom(5).hex())


def _finish(store, archive_name):
    path = store / archive_name
    _require(not os.path.lexists(path))
    os.rename(store / 'rollback.pending', path)
    _sync(store)


_CHALLENGE = 'HURGHADA_BOOT_TRIAL'
_trial = None


def _check_boot(store, success):
    proof = _proof(_read(store / 'rollback.pending/proof.json'), _publisher(store)[0])
    if not success:
        _put(store / 'install-error', _ERROR.encode())
        return
    for name in proof['before']:
        _require(digest(_read(_ROOT / name)) == proof['files']['app/' + name])
    _finish(store, 'backup-' + proof['base'])


def _probe(httpd):
    import http.client
    host, port = httpd.server_address[:2]
    _require(host == '127.0.0.1')
    conn = http.client.HTTPConnection(host, port, timeout=4)
    try:
        conn.request('GET', '/ready')
        r = conn.getresponse()
        return r.status == 200 and json.loads(r.read(1024)).get('localAI') is True
    finally:
        conn.close()


def _deadline():
    timer = threading.Timer(120, os._exit, args=(1,))
    timer.daemon = True
    timer.start()
    return timer


def ready(httpd):
    # No journal is committed until the actual backend is serving. A crash
    # before this point leaves a rollback for systemd's next normal restart.
    if _trial is None:
        return
    def monitor():
        try:
            for _ in range(3):
                time.sleep(2)
                if not _probe(httpd):
                    break
            else:
                with _lock() as store:
                    _check_boot(store, True)
                _trial.cancel()
                return
        except Exception:
            pass
        os._exit(1)  # systemd restarts, bootstrap verifies and restores the journal
    threading.Thread(target=monitor, daemon=True, name='post-update-check').start()


def _install(store, ticket):
    signed, proof, new = _verify(store, ticket)
    backup = 'backup-' + proof['base']
    _require(not os.path.lexists(store / backup))
    # No live files change before the journal and all old bytes are durable.
    with tempfile.TemporaryDirectory(dir=store) as tmp:
        pending = Path(tmp)
        _put(pending / 'proof.json', signed)
        modes = {}
        for name, old in _changed(proof).items():
            current = _ROOT / name
            data = _read(current)
            _require(digest(data) == old)
            modes[name] = current.lstat().st_mode & 0o700
            _put(pending / name, data, modes[name])
        os.rename(pending, store / 'rollback.pending')
        _sync(store)
    for name, data in new.items():
        _put(_ROOT / name, data, modes[name])
    # A one-use token passes only to the same process via execv. The next
    # normal start has no token and treats any pending journal as a failure.
    token = os.urandom(32).hex()
    _put(store / 'rollback.pending/trial', digest(token.encode()).encode())
    os.environ[_CHALLENGE] = token


def startup():
    """True requests one re-exec to trial the new files, before app imports."""
    global _trial
    _trial = None
    token = os.environ.pop(_CHALLENGE, None)
    store = _store()
    armed, pending = store / 'armed.json', store / 'rollback.pending'
    if not (os.path.lexists(armed) or os.path.lexists(pending)):
        return False
    with _lock():
        if os.path.lexists(pending):
            if (token and (pending/'trial').is_file() and
                    _read(pending/'trial',64) == digest(token.encode()).encode()):
                (pending/'trial').unlink()
                _sync(pending)
                _trial = _deadline()
                return False
            _rollback(store)  # Recovery failures must stop the backend.
            armed.unlink(missing_ok=True)
            _put(store / 'install-error', _ERROR.encode())
            return False
        try:
            ticket = json.loads(_read(armed, 2048))
            armed.unlink()
            _sync(store)
            _install(store, ticket)
        except Exception:
            if os.path.lexists(pending):
                _rollback(store)
            armed.unlink(missing_ok=True)
            _put(store / 'install-error', _ERROR.encode())
            return False
        return True


def trust():
    if not os.path.lexists(_store() / 'publisher.pem'):
        return ''
    with _lock() as store:
        return _publisher(store)[1]


def api(c, d):
    if d.get('_desktop') is not True:
        raise ValueError('Manage signed updates on the desktop.')
    action = d.get('action', 'status')
    if action not in ('status', 'arm', 'cancel'):
        raise ValueError('Unknown signed update action.')
    status = dict(trusted=False, fingerprint='', armed=False, tag='', error='')
    if action in ('status', 'cancel') and not os.path.lexists(_store()):
        return status
    try:
        with _lock() as store:
            armed = store / 'armed.json'
            error = store / 'install-error'
            if action == 'cancel':
                if d.get('_autoOnly') and (not armed.is_file() or
                                            not json.loads(_read(armed, 2048)).get('automatic')):
                    return status
                armed.unlink(missing_ok=True)
                _sync(store)
            if os.path.lexists(store / 'publisher.pem'):
                _, fingerprint = _publisher(store)
                status.update(trusted=True, fingerprint=fingerprint)
            if action == 'arm':
                import updates
                row = updates._read(c)
                automatic = bool(d.get('_automatic'))
                if automatic:
                    _require(row['publisher'] == status['fingerprint'] and row['downloads'] and row['enabled'])
                    # Require manual intervention following a failed update.
                    _require(not error.exists())
                    if armed.exists():
                        return status
                _require(status['trusted'] and d.get('tag') == row['latest'] == row['staged']
                         and d.get('digest') == row['digest'])
                ticket = dict(tag=row['staged'], revision=row['revision'], digest=row['digest'],
                              fingerprint=status['fingerprint'], automatic=automatic)
                _verify(store, ticket)
                error.unlink(missing_ok=True)
                _put(armed, canonical(ticket))
            if os.path.lexists(armed):
                ticket = json.loads(_read(armed, 2048))
                status.update(armed=True, tag=ticket['tag'])
            if os.path.lexists(error):
                status.update(error=_ERROR)
    except Exception as exc:
        if action != 'status':
            raise ValueError('Cannot authorize this release. Check its signature, version, base files and key.') from exc
        status['error'] = 'Review the publisher key, permissions and update folder on this PC.'
    return status
