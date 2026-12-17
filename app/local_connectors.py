"""Small local providers. /mcp selects the provider, never a path or network origin."""
import contextlib
import datetime as dt
import email.policy
from email.message import EmailMessage
from email.parser import BytesParser
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
from urllib.parse import urlsplit


def _tool(description, **fields):
    properties = {k: {'type': 'string', 'description': note} for k, note in fields.items()}
    return dict(description=description, parameters={'type': 'object', 'properties': properties,
                'required': list(fields), 'additionalProperties': False})


PROVIDERS = {
    'mail': {
        'search_mail': _tool('Read local .eml messages or Maildir cur/new. No attachments.',
                             query='Words in subject, sender or plain text, or empty for recent mail'),
        'save_draft': _tool('Save a new unsent .eml draft in this folder. Never sends mail.',
                            recipient='One email address', subject='Subject line', body='Plain text body')},
    'calendar': {
        'search_events': _tool('Read local .ics event summaries and dates. Recurrences are not expanded.',
                               query='Event text, or empty to list'),
        'add_event': _tool('Create one new .ics file in the local calendar folder. Never sends an invitation.',
                           title='Event title', start='UTC YYYY-MM-DDTHH:MMZ', end='UTC YYYY-MM-DDTHH:MMZ')},
    'sqlite': {
        'tables': _tool('List ordinary tables in a local SQLite database.'),
        'read_rows': _tool('Read up to 25 rows from one table. Never accepts SQL.',
                           table='Table name as returned by tables')},
    'home': {
        'get_state': _tool('Read a named entity from the paired local Home Assistant.',
                           entity='One entity ID, for example light.hall'),
        'set_light': _tool('Turn one named light on or off. Requires an exact desktop review.',
                           entity='One light entity ID', state='on or off')}
}
WRITE = {'save_draft', 'add_event', 'set_light'}
_LIMIT = 1024 * 1024


def _endpoint(value):
    try:
        parts = urlsplit(value)
        ip = ipaddress.ip_address(parts.hostname)
        port = parts.port or (443 if parts.scheme == 'https' else 80)
    except (ValueError, TypeError):
        raise ValueError('Enter an IP address with scheme and port.') from None
    local = any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', 'fc00::/7'))
    if (not (ip.is_loopback or local) or '%' in value or parts.username is not None
            or parts.query or parts.fragment or parts.path not in ('', '/') or parts.port == 0
            or parts.scheme != 'https' and not (parts.scheme == 'http' and ip.is_loopback)):
        raise ValueError('Use private LAN HTTPS or loopback HTTP, with no path or credentials.')
    return parts.scheme, str(ip), port


def _token(filename):
    with os.fdopen(os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('Use a private token file owned by you with permissions 600.')
        value = stream.read(4097).strip()
    if not re.fullmatch(rb'[A-Za-z0-9._-]{20,4096}', value):
        raise ValueError('Use a file containing only the Home Assistant access token.')
    return value.decode('ascii')


def register(kind, name, target, token_path, workspace):
    if kind not in PROVIDERS:
        raise ValueError('Choose a supported connector.')
    profile = dict(kind=kind, name=name, enabled=[], script='', tools=PROVIDERS[kind])
    if kind == 'home':
        _endpoint(target)
        path = Path(token_path)
        if not path.is_absolute() or path.is_symlink() or not path.is_file():
            raise ValueError('Select the absolute path of a private access token file.')
        profile.update(folder=target, tokenPath=str(path.resolve(strict=True)))
        return profile
    if kind == 'sqlite':
        path = Path(target)
        if not path.is_absolute() or not path.is_file() or path.is_symlink() or path.name.startswith('.'):
            raise ValueError('Choose a local SQLite database file.')
        workspace(str(path.parent))
        path = path.resolve(strict=True)
    else:
        if not target:
            raise ValueError('Choose a local working folder.')
        path = Path(workspace(target))
    info = path.stat()
    profile.update(folder=str(path), identity=[info.st_dev, info.st_ino])
    return profile


def _entries(path, mail):
    # Bound both scanning and decoding. Do not follow symlinks or recurse
    # outside the exact Maildir subfolders approved at registration.
    entries = []
    for sub in (('', 'cur', 'new') if mail else ('',)):
        folder = path / sub
        if folder.is_symlink() or not folder.is_dir():
            continue
        with os.scandir(folder) as listing:
            for index, item in enumerate(listing):
                if index >= 5000:
                    break
                if item.name.startswith('.') or not item.is_file(follow_symlinks=False):
                    continue
                if not sub and not item.name.lower().endswith('.eml' if mail else '.ics'):
                    continue
                info = item.stat(follow_symlinks=False)
                if info.st_size <= _LIMIT:
                    entries.append((info.st_mtime, Path(item.path)))
    return sorted(entries, reverse=True)[:100]


def _events(raw):
    text = re.sub(r'\r?\n[ \t]', '', raw.decode('utf-8', 'replace'))
    event = None
    for line in text.splitlines():
        if line == 'BEGIN:VEVENT':
            event = {}
        elif line == 'END:VEVENT' and event is not None:
            yield event
            event = None
        elif event is not None:
            key, _, value = line.partition(':')
            name = key.split(';')[0]
            if name in ('SUMMARY', 'LOCATION', 'DTSTART', 'DTEND', 'RRULE'):
                event[key[:80]] = value[:240]


def _mail(raw):
    message = BytesParser(policy=email.policy.default).parsebytes(raw)
    plain = message.get_body(preferencelist=('plain',))
    return dict(sender=str(message.get('From', ''))[:120], subject=str(message.get('Subject', ''))[:180],
                date=str(message.get('Date', ''))[:60], excerpt=plain.get_content()[:900] if plain else '')


def _search(root, mail, query, poll):
    rows, budget = [], 16 * _LIMIT
    for _, path in _entries(root, mail):
        poll()
        if path.resolve(strict=True) != path:
            continue
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                continue
            raw = handle.read(_LIMIT + 1)
        budget -= len(raw)
        if budget < 0:
            break
        if len(raw) > _LIMIT:
            continue
        try:
            records = [_mail(raw)] if mail else _events(raw)
            for record in records:
                if all(word in ' '.join(record.values()).casefold() for word in query.casefold().split()):
                    rows.append(record)
                    if len(rows) == 10:
                        return rows
        except (ValueError, LookupError, UnicodeError, RecursionError):
            continue
    return rows


def _create(path, tool, args, poll):
    uid = secrets.token_hex(16)
    if tool == 'save_draft':
        if not re.fullmatch(r'[^@\s,<>]+@[^@\s,<>]+', args['recipient']):
            raise ValueError('Provide a single recipient address.')
        message = EmailMessage()
        message['To'] = args['recipient']
        message['Subject'] = args['subject']
        message['X-Unsent'] = '1'
        message.set_content(args['body'])
        data, filename = message.as_bytes(), 'draft-' + uid + '.eml'
    else:
        pattern = '%Y-%m-%dT%H:%MZ'
        start, end = [dt.datetime.strptime(args[k], pattern) for k in ('start', 'end')]
        if start >= end or not args['title'].strip() or re.search(r'[\r\n\x00]', args['title']):
            raise ValueError('Use a single-line event title and a positive duration.')
        name = re.sub(r'([\\,;])', r'\\\1', args['title'])
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        data = ('BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Hurghada//Calendar//EN\r\nBEGIN:VEVENT\r\n'
                f'UID:{uid}@hurghada.local\r\nDTSTAMP:{stamp}\r\nDTSTART:{start:%Y%m%dT%H%M%SZ}\r\n'
                f'DTEND:{end:%Y%m%dT%H%M%SZ}\r\nSUMMARY:{name}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n').encode()
        filename = 'event-' + uid + '.ics'
    poll()
    target = path / filename
    with os.fdopen(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'wb') as stream:
        stream.write(data)
    if target.read_bytes() != data:
        raise ValueError('Could not verify the new file.')
    return {'created': filename, 'sent': False}


def _database(path, tool, args):
    with contextlib.closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _LIMIT)
        db.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 200)
        db.set_progress_handler(lambda: 1, 200000)
        tables = [t[0] for t in db.execute("SELECT name FROM pragma_table_list WHERE schema='main' AND "
                                          "type='table' AND name NOT LIKE 'sqlite_%' LIMIT 200")]
        if tool == 'tables':
            return tables
        if args['table'] not in tables:
            raise ValueError('Choose an ordinary table returned by tables.')
        name = args['table'].replace('"', '""')
        data = db.execute(f'SELECT * FROM main."{name}" LIMIT 25')
        return [dict(zip([col[0] for col in data.description],
                         ['[binary]' if isinstance(v, bytes) else str(v)[:350] for v in row])) for row in data]


def _home(profile, tool, args, poll):
    scheme, host, port = _endpoint(profile['folder'])
    entity = args['entity']
    if not re.fullmatch(r'[a-z0-9_]{1,60}\.[a-z0-9_]{1,100}', entity):
        raise ValueError('Use a single entity ID.')
    client = http.client.HTTPSConnection if scheme == 'https' else http.client.HTTPConnection
    token = _token(profile['tokenPath'])

    def request(method, path, body=None):
        poll()
        with contextlib.closing(client(host, port, timeout=6)) as connection:
            connection.request(method, '/api/' + path, body,
                               headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError('Local Home Assistant declined the request. Redirects are disabled.')
            return json.loads(response.read(_LIMIT))

    if tool == 'set_light':
        if not entity.startswith('light.') or entity == 'light.all' or args['state'] not in ('on', 'off'):
            raise ValueError('Only single named lights can be turned on or off.')
        request('POST', 'services/light/turn_' + args['state'], json.dumps({'entity_id': entity}))
    state = request('GET', 'states/' + entity)
    if state.get('entity_id') != entity:
        raise ValueError('The requested entity could not be verified.')
    return dict(entity=entity, state=state['state'], verified=tool != 'set_light' or state['state'] == args['state'])


def invoke(profile, tool, args, poll):
    kind = profile['kind']
    fields = PROVIDERS[kind][tool]['parameters']['properties']
    if set(args) != set(fields) or not all(isinstance(v, str) for v in args.values()):
        raise ValueError('Use the exact advertised connector fields.')
    poll()
    if kind == 'home':
        return _home(profile, tool, args, poll)
    path = Path(profile['folder'])
    info = path.stat()
    if path.resolve(strict=True) != path or [info.st_dev, info.st_ino] != profile['identity']:
        raise ValueError('The local data source changed. Reconnect it.')
    if kind == 'sqlite':
        return _database(path, tool, args)
    if tool in WRITE:
        return _create(path, tool, args, poll)
    return _search(path, kind == 'mail', args['query'], poll)
