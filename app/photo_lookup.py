"""One attributed Commons photograph for an explicitly requested public subject."""
from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import date
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPResponse
from io import BytesIO
import json
import re
import socket
import ssl
import threading
import time
import unicodedata
from urllib.parse import quote, unquote, urlencode, urlsplit

from bs4 import BeautifulSoup
from PIL import Image, ImageOps

from evidence import _clean, _public_url
import web_pages


@dataclass(frozen=True)
class Photo:
    data: bytes
    mime: str
    title: str
    source: str
    credit: str = ''
    year: int | None = None


_DATA = 'https://www.wikidata.org/w/api.php'
_COMMONS = 'https://commons.wikimedia.org/w/api.php'
_SLOTS = threading.BoundedSemaphore(2)
_TIMEOUT = 15
_AGENT = 'QwenDeskKit/1.0 (https://github.com/gwyacnt/qwen-desk-kit; Wikimedia photo lookup)'
_RATE_LOCK = threading.Lock()
_NOT_BEFORE = 0.0  # One shared Wikimedia cooldown. No names or responses retained.
_MAX_BYTES = 4_000_000
_MIN_EDGE = 96
_TYPES = {'image/jpeg': 'JPEG', 'image/png': 'PNG'}
# These are search hints. Wikidata also matches labels from other languages.
_SCRIPTS = (('\u3041-\u30ff', 'ja'), ('\uac00-\ud7a3', 'ko'), ('\u4e00-\u9fff', 'zh'), ('\u0600-\u06ff', 'ar'),
            ('\u0400-\u04ff', 'ru'), ('\u0370-\u03ff', 'el'), ('\u0590-\u05ff', 'he'), ('\u0900-\u097f', 'hi'),
            ('\u0980-\u09ff', 'bn'), ('\u0e00-\u0e7f', 'th'), ('\u0b80-\u0bff', 'ta'), ('\u10d0-\u10f0', 'ka'))


def _key(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().replace('_', ' ').split())


def _check(state):
    if state['job'].get('cancel') or state.get('aborted'):
        raise InterruptedError
    return web_pages._left(state['deadline'])


def _api(state, endpoint, **params):
    _check(state)
    url = endpoint + '?' + urlencode(dict(params, format='json'))
    if endpoint not in (_DATA, _COMMONS) or not _public_url(url):
        raise ValueError
    while True:
        _, body = _fetch(url, state, types=('application/json',),
                         limit=4_000_000 if 'props' in params or 'pageids' in params else 256_000)
        _check(state)
        if not body:
            raise ValueError
        payload = json.loads(body)
        if 'error' not in payload:
            return payload
        # The search index can signal a temporary failure inside HTTP 200.
        if (payload['error'].get('code') not in ('cirrussearch-too-busy-error', 'maxlag', 'ratelimited')
                or not _retry_later(state)):
            raise ValueError('Wikimedia query failed')


def _values(entity, prop):
    for stmt in sorted(entity['claims'].get(prop, []), key=lambda s: s.get('rank') != 'preferred'):
        snak = stmt.get('mainsnak', {})
        if (stmt.get('rank') in ('normal', 'preferred') and snak.get('property') == prop
                and snak.get('snaktype') == 'value'):
            yield snak['datavalue']['value']


def _subject(name, state):
    """Match whole labels only. Never take the first search result or a related image."""
    lang = next((code for chars, code in _SCRIPTS if re.search('[' + chars + ']', name)), 'en')
    matches = {}
    for language in dict.fromkeys((lang, 'en')):
        data = _api(state, _DATA, action='wbsearchentities', search=name, language=language, limit=8)
        for hit in data.get('search', [])[:8]:
            match = hit.get('match', {})
            qid = hit.get('id', '')
            if (re.fullmatch(r'Q[1-9][0-9]{0,11}', qid) and match.get('type') in ('label', 'alias')
                    and _key(match.get('text', '')) == _key(name)):
                matches[qid] = match
        if matches:
            break
    if not matches:
        return None
    # Retain exact Wikipedia article titles to separate a primary topic from
    # works named after it. Two different people sharing a name remain ambiguous.
    langs = {lang, 'en'} | {m['language'] for m in matches.values()
                            if re.fullmatch('[a-z]{2,3}', m.get('language', ''))}
    records = _api(state, _DATA, action='wbgetentities', ids='|'.join(matches),
                   props='claims|sitelinks', sitefilter='|'.join(sorted(x + 'wiki' for x in langs)))
    entities = records['entities']
    people, exact = set(), []
    for qid, match in matches.items():
        entity = entities[qid]
        if entity['id'] != qid:
            return None
        classes = {v['id'] for v in _values(entity, 'P31')}
        if 'Q5' in classes:
            people.add(qid)
        # Disambiguation, list, family name or given name.
        if not classes or classes & {'Q4167410', 'Q13406463', 'Q101352', 'Q202444'}:
            continue
        primary = any(_key(link['title']) == _key(name) for link in entity.get('sitelinks', {}).values())
        if primary or (len(matches) == 1 and match['type'] == 'label'):
            exact.append(qid)
    if len(exact) != 1 or people - set(exact):
        return None
    qid = exact[0]
    for filename in _values(entities[qid], 'P18'):
        if (isinstance(filename, str) and len(filename) <= 255 and '/' not in filename
                and re.search(r'\.(?:jpe?g|png)\Z', filename, re.I)):
            return matches[qid]['text'], filename, qid
    # A subject without a lead image can still have dated Commons photos.
    return matches[qid]['text'], None, qid


def _thumbnail(name, info):
    """Bind the thumbnail URL to this file and drop every tracking parameter."""
    url = info.get('thumburl', '')
    if not _public_url(url):
        return None
    parts = urlsplit(url)
    if parts.netloc not in ('thumb.wikimedia.org', 'upload.wikimedia.org'):
        return None
    path = unquote(parts.path, errors='strict')
    # Commons returns the original URL when an image is already smaller than
    # the requested thumbnail. Require the exact same file and retain all
    # byte, decoded pixel, origin and MIME restrictions.
    direct = re.fullmatch(r'/wikipedia/commons/[0-9a-f]/[0-9a-f]{2}/([^/]+)', path)
    if direct:
        if (parts.netloc != 'upload.wikimedia.org' or direct[1] != name.replace(' ', '_')
                or url.split('?',1)[0] != info.get('url','').split('?',1)[0]):
            return None
        return parts._replace(query='', fragment='').geturl()
    match = re.fullmatch(r'/wikipedia/commons/thumb/[0-9a-f]/[0-9a-f]{2}/([^/]+)/'
                         r'\d{1,4}px-([^/]+)', path)
    if (not match or match[1] != name.replace(' ', '_')
            or match[2] not in (match[1], 'thumbnail.' + name.rsplit('.', 1)[-1])):
        return None
    return parts._replace(query='', fragment='').geturl()


def _pages(state, year, **selector):
    fields = 'Artist|LicenseShortName|Attribution|Credit|ImageDescription'
    props = 'url|mime|extmetadata'
    if year is not None:
        fields += '|DateTimeOriginal'
        props += '|metadata'
    result = _api(state, _COMMONS, action='query', prop='imageinfo', iiprop=props,
                  iiurlwidth=960, formatversion=2, iiextmetadatafilter=fields, **selector)
    return result['query']['pages']


def _capture_year(info):
    # Never infer the capture date from a filename, a description, the upload
    # timestamp or a file modification date. Skip contradictory originals.
    originals = [m.get('value') for m in info.get('metadata', []) if m.get('name') == 'DateTimeOriginal']
    originals.append(info.get('extmetadata', {}).get('DateTimeOriginal', {}).get('value'))
    years = set()
    for raw in originals:
        if not isinstance(raw, str) or not raw.strip():
            continue
        match = re.fullmatch(r'(\d{4})(?:[-:](\d\d)(?:[-:](\d\d)(?:[ T]\d\d:\d\d(?::\d\d)?'
                             r'(?:Z|[+-]\d\d:\d\d)?)?)?)?', raw.strip())
        if not match:
            continue
        try:
            years.add(date(*(int(n or 1) for n in match.groups())).year)
        except ValueError:
            continue
    return next(iter(years)) if len(years) == 1 else None


def _dated_candidates(state, qid, year, title, lead):
    # Text matches only rank candidates. Verify that each file still carries
    # a non-deprecated "depicts" statement for the resolved subject.
    data = _api(state, _COMMONS, action='query', list='search', srnamespace=6, srlimit=8,
                srsearch=f'haswbstatement:P180={qid} {year}', srprop='', formatversion=2)
    filenames = {}
    for hit in data['query']['search'][:8]:
        pid, name = hit.get('pageid'), hit.get('title', '')
        if (hit.get('ns') == 6 and type(pid) is int and pid > 0 and
                re.fullmatch(r'File:[^/|]{1,250}\.(?:jpe?g|png)', name, re.I) and name[5:] != lead):
            filenames[pid] = name[5:]
    if not filenames:
        return
    entities = _api(state, _COMMONS, action='wbgetentities', props='claims',
                    ids='|'.join(f'M{pid}' for pid in filenames))['entities']
    matches = []
    for pid in filenames:
        item = entities.get(f'M{pid}', {})
        if item.get('id') != f'M{pid}':
            continue
        claims = {'claims': item.get('statements', {})}
        depicted = {obj.get('id') for obj in _values(claims, 'P180') if isinstance(obj, dict)}
        if qid in depicted:
            matches.append(pid)
    if not matches:
        return
    pages = _pages(state, year, pageids='|'.join(map(str, matches)))
    by_id = {page.get('pageid'): page for page in pages}
    # Preserve search order within each group. Prefer the actual named
    # subject over photos where it appears somewhere in the background.
    for pid in sorted(matches, key=lambda i: _key(title) not in _key(filenames[i])):
        if pid in by_id:
            yield filenames[pid], by_id[pid]


def _metadata(filename, page, year):
    if (page.get('ns') != 6 or page.get('imagerepository') != 'local'
            or page['title'].replace('_', ' ') != 'File:' + filename.replace('_', ' ')):
        return None
    if not page.get('imageinfo'):
        return None
    info = page['imageinfo'][0]
    if info.get('mime') not in _TYPES or (year is not None and _capture_year(info) != year):
        return None
    url = _thumbnail(filename, info)
    source = 'https://commons.wikimedia.org/wiki/' + quote(page['title'].replace(' ', '_'), safe=':()')
    if not url or not _public_url(source):
        return None

    def plain(field):
        raw = info.get('extmetadata', {}).get(field, {}).get('value', '')
        text = BeautifulSoup(raw[:4096], 'html.parser').get_text(' ', strip=True) if '<' in raw else raw[:4096]
        return _clean(re.sub(r'(?:https?://|www\.)\S+', '', text), 180)

    # Some image statements point to illustrations of historical figures.
    if re.search(r'\b(?:drawing|painting|illustration|engraving|lithograph|caricature|'
                 r'logo|coat of arms|signature|cartoon|rendering)\b',
                 filename.replace('_', ' ') + ' ' + plain('ImageDescription'), re.I):
        return None
    author = plain('Attribution') or plain('Artist') or plain('Credit')
    # Author templates can expose the same attribution twice in plain text.
    author = re.sub(r'^(.{4,}?)\s+\1$', r'\1', author)
    credit = ' · '.join(x for x in (author, plain('LicenseShortName')) if x)
    if year is not None and not credit:
        return None
    return url, source, credit


def _wait_seconds(header):
    try:
        if header.isdigit() and len(header) <= 10:
            return max(1, int(header))
        return max(1, parsedate_to_datetime(header).timestamp() - time.time())
    except (ValueError, TypeError, OSError, OverflowError):
        return 5


def _retry_later(state):
    global _NOT_BEFORE
    with _RATE_LOCK:
        _NOT_BEFORE = max(_NOT_BEFORE, time.monotonic() + _wait_seconds(state.get('retry_after', '')))
    if state.get('retried'):
        return False
    state['retried'] = True
    return True


def _fetch(url, state, *, types, limit):
    """Retry at most once per lookup, respecting a shared server-directed cooldown."""
    while True:
        while True:
            left = _check(state)
            with _RATE_LOCK:
                pause = _NOT_BEFORE - time.monotonic()
            if pause <= 0:
                break
            if pause + .5 >= left:
                raise TimeoutError
            time.sleep(min(.05, pause))
        try:
            return _read(url, state, types, limit)
        except ConnectionResetError:
            if not _retry_later(state):
                raise


def _read(url, state, types, limit):
    # web_pages._get decodes non-PDF bytes as text and has no per-app User-Agent.
    # Share the same DNS/IP safeguards for both media and the Wikimedia API.
    parts = urlsplit(url)
    host = parts.hostname
    if not _public_url(url) or parts.fragment:
        raise ValueError('Invalid Wikimedia URL')
    if types == ('application/json',):
        if url.split('?', 1)[0] not in (_DATA, _COMMONS):
            raise ValueError('Invalid API endpoint')
    elif (parts.netloc not in ('thumb.wikimedia.org', 'upload.wikimedia.org')
            or parts.query or not (parts.path.startswith('/wikipedia/commons/thumb/') or
                (parts.netloc == 'upload.wikimedia.org' and re.fullmatch(
                    r'/wikipedia/commons/[0-9a-f]/[0-9a-f]{2}/[^/]+\.(?:jpg|jpeg|png)',
                    unquote(parts.path,errors='strict'),re.I)))):
        raise ValueError('Invalid photo endpoint')
    target = parts.path + ('?' + parts.query if parts.query else '')
    headers = (f'GET {target} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: {_AGENT}\r\n'
               f'Accept: {", ".join(types)}\r\nAccept-Encoding: identity\r\n'
               'Connection: close\r\n\r\n').encode('ascii')
    state.update(status=None, retry_after='')
    _check(state)
    for family, ip in web_pages._addresses(host):
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            state['sock'] = raw
            raw.settimeout(_check(state))
            try:
                raw.connect((ip, 443))
            except OSError:
                continue
            raw.settimeout(_check(state))
            with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as sock:
                state['sock'] = sock
                sock.settimeout(_check(state))
                sock.sendall(headers)
                with HTTPResponse(sock) as page:
                    page.begin()
                    state.update(status=page.status, retry_after=page.getheader('Retry-After', ''))
                    if page.status in (408, 429, 502, 503, 504):
                        raise ConnectionResetError('Temporary Wikimedia error')
                    mime = page.getheader('Content-Type', '').split(';')[0].strip().lower()
                    if (page.status != 200 or mime not in types
                            or page.getheader('Content-Encoding', 'identity').lower() != 'identity'
                            or not 0 <= int(page.getheader('Content-Length', '0')) <= limit):
                        return None, None
                    sock.settimeout(_check(state))
                    data = page.read(limit + 1)
                    if len(data) > limit or page.length:
                        return None, None
                    _check(state)
                    return mime, data
    raise OSError('Wikimedia unavailable')


def _download(url, state):
    mime, data = _fetch(url, state, types=tuple(_TYPES), limit=_MAX_BYTES)
    return _sanitize(data, mime) if data else None


def _sanitize(raw, mime):
    """Verify format, fully decode one bounded frame and discard all metadata."""
    if mime not in _TYPES or len(raw) > _MAX_BYTES:
        return None
    with Image.open(BytesIO(raw), formats=(_TYPES[mime],)) as image:
        if (min(image.size) < _MIN_EDGE or max(image.size) > 4096
                or image.width * image.height > 4_000_000 or getattr(image, 'n_frames', 1) != 1):
            return None
        image.load()
        clean = ImageOps.exif_transpose(image).convert('RGBA' if mime == 'image/png' else 'RGB')
        clean.info.clear()
        out = BytesIO()
        clean.save(out, _TYPES[mime], quality=90)
        if out.tell() <= _MAX_BYTES:
            return out.getvalue(), mime
    return None


def lookup(query, job, *, year=None):
    """Send only the public subject, its Wikimedia IDs and any requested capture year."""
    if (not isinstance(query, str) or not 1 <= len(query) <= 160 or not isinstance(job, dict)
            or (year is not None and (type(year) is not int or not 1000 <= year <= 9999))
            or job.get('cancel') or not any(c.isalpha() for c in query)
            or any(unicodedata.category(c).startswith('C') or c in ':/\\|@?#&=' for c in query)
            or not _SLOTS.acquire(blocking=False)):
        return None
    state = {'deadline': time.monotonic() + _TIMEOUT, 'job': job}

    def run():
        try:
            subject = _subject(' '.join(query.split()), state)
            if not subject:
                return
            title, lead, qid = subject

            def candidates():
                if lead:
                    page, = _pages(state, year, titles='File:' + lead)
                    yield lead, page
                if year is not None:
                    yield from _dated_candidates(state, qid, year, title, lead)

            for filename, page in candidates():
                _check(state)
                metadata = _metadata(filename, page, year)
                if metadata:
                    url, source, credit = metadata
                    blob = _download(url, state)
                    if blob:
                        _check(state)
                        state['result'] = Photo(*blob, _clean(title, 160), source, credit, year)
                        break
        except (OSError, ValueError, UnicodeError, HTTPException, RuntimeError, AssertionError,
                KeyError, TypeError, IndexError, AttributeError, SyntaxError, Image.DecompressionBombError):
            state['failed'] = True
        finally:
            _SLOTS.release()

    # Bound slow DNS and slow-response reads as well as connect/SSL timeouts.
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    while worker.is_alive() and not job.get('cancel') and time.monotonic() < state['deadline']:
        worker.join(.05)
    if worker.is_alive() or job.get('cancel') or time.monotonic() >= state['deadline']:
        state['aborted'] = True
        if not job.get('cancel'):job['_photoUnavailable'] = True
        if (sock := state.get('sock')) is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        return None
    if state.get('failed') or state.get('status') in (429, 502, 503, 504):
        job['_photoUnavailable'] = True
    return state.get('result')
