"""Uncredentialed general search. No chat access, redirects, result fetching or on-disk logging."""
from __future__ import annotations

import calendar
from datetime import date
from email.utils import parsedate_to_datetime
import html
from http.client import HTTPException
import json
import math
from pathlib import Path
import re
import socket
import threading
import time
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
import zlib

from bs4 import BeautifulSoup

from evidence import _clean, _public_url
import web_pages


_CONFIG = Path(__file__).with_name('search_providers.json')
_TYPES = {'html': ('text/html', 'application/xhtml+xml'), 'json': ('application/json',),
          'rss': ('application/rss+xml', 'application/xml', 'text/xml')}
_MAX_BYTES = 256 * 1024
_SLOTS = threading.BoundedSemaphore(4)
_COOLDOWN = {}  # Provider deadlines only, never queries, responses or cookies.
_NEXT_REQUEST = {}  # Per-endpoint request pacing. Never store query text.
_LOCK = threading.Lock()
_STOP = frozenset('''a about an and are as at be by can could did do does for from give how i in into is it
    its me my of on or please show tell than that the their there these this to use was what when where which
    who why will with would you your'''.split())
_DOC_PATH = re.compile(r'/(?:docs?|documentation|manuals?|man(?:-pages)?|reference|library|api)/', re.I)
_DOC_HOST = re.compile(r'^(?:docs?|developer[s]?|manpages|manual|learn|man\d*|reference)\.', re.I)


def _providers():
    """The same ordered provider list is used for every topic. Fail closed on bad configuration."""
    try:
        if _CONFIG.is_symlink() or not _CONFIG.is_file() or _CONFIG.stat().st_size > 32_768:
            return []
        rows = json.loads(_CONFIG.read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    valid = []
    for row in rows[:8]:
        if not isinstance(row, dict) or not _public_url(row.get('endpoint')):
            continue
        if not all(isinstance(v, (str, bool)) for v in row.values()) or row.get('format') not in _TYPES:
            continue
        endpoint = urlsplit(row['endpoint'])
        if endpoint.fragment or not re.fullmatch(r'[\w-]{1,32}', str(row.get('parameter', 'q'))):
            continue
        valid.append(row)
    return valid


def _date(value):
    if isinstance(value, str) and len(value) == 10:
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
    return ''


def _window_endpoint(endpoint, provider, window):
    """Keep the original provider origin and pacing key. Only add validated calendar dates."""
    parts = urlsplit(endpoint)
    fields = {}
    for key, value in (('start_parameter', window['start']), ('end_parameter', window['end']),
                       ('window_size_parameter', '75')):
        param = provider.get(key)
        if isinstance(param, str) and re.fullmatch(r'[\w-]{1,32}', param) and param != provider.get('parameter', 'q'):
            fields[param] = value
    if not fields:
        return endpoint
    kept = [pair for pair in parts.query.split('&') if pair and pair.split('=')[0] not in fields]
    return parts._replace(query='&'.join(kept + [urlencode(fields)])).geturl()


def _get(provider, query, deadline, state, window=None):
    endpoint = provider['endpoint']
    with _LOCK:
        now = time.monotonic()
        if now >= deadline or now < _COOLDOWN.get(endpoint, 0):
            return ''
        interval = provider.get('interval_ms', '0')
        if not isinstance(interval, str) or not re.fullmatch(r'[0-9]{1,4}', interval):
            return ''
        start = max(now, _NEXT_REQUEST.get(endpoint, 0))
        if start >= deadline:
            return ''
        if int(interval):
            _NEXT_REQUEST[endpoint] = start + int(interval) / 1000
    if start > now:
        time.sleep(start - now)
        with _LOCK:
            if time.monotonic() >= deadline or time.monotonic() < _COOLDOWN.get(endpoint, 0):
                return ''
    target = _window_endpoint(endpoint, provider, window) if window else endpoint
    suffix = '&' if urlsplit(target).query else '?'
    url = target + suffix + urlencode({provider.get('parameter', 'q'): query})
    if not _public_url(url):
        return ''
    state.clear()
    try:
        # One verified TLS connection to a vetted public IP. Never follow a provider redirect.
        _, body = web_pages._get(url, deadline, state, types=_TYPES[provider['format']], limit=_MAX_BYTES)
        return body or ''
    finally:
        if state.get('status') in (202, 403, 429, 503):
            delay = state.get('retry_after', '')
            pause = max(90, int(delay)) if delay.isdigit() and len(delay) <= 8 else 90
            with _LOCK:
                _COOLDOWN[endpoint] = max(_COOLDOWN.get(endpoint, 0), time.monotonic() + pause)


def _direct_link(provider, href):
    if not isinstance(href, str) or not href or len(href) > 5000:
        return ''
    try:
        u = urlsplit(urljoin(provider['endpoint'], href))
        param = provider.get('link_parameter')
        # Only unwrap a provider's own tracking URL, not a result's arbitrary query.
        host = urlsplit(provider['endpoint']).hostname
        parent = '.'.join(host.split('.')[-2:])
        if u.hostname and (u.hostname == parent or u.hostname.endswith('.' + parent)):
            return parse_qs(u.query, max_num_fields=16).get(param, [''])[0] if param else ''
        return u.geturl()
    except (ValueError, TypeError):
        return ''


def _rows(provider, body, dated=False):
    """Decode organic results from the configured provider response, never from chat content."""
    if provider['format'] == 'html':
        soup = BeautifulSoup(body, 'html.parser')
        for row in soup.select(provider['row'], limit=120):
            link = row.select_one(provider['link'])
            if not link or (provider.get('exclude') and row.select_one(provider['exclude'])):
                continue
            context = row.find_next_sibling() if provider.get('following_row') else row
            snippet = context.select_one(provider['snippet']) if context else None
            if snippet:
                yield link.get_text(' ', strip=True), _direct_link(provider, link.get('href')), snippet.get_text(' ', strip=True)
    elif provider['format'] == 'json':
        data = json.loads(body)
        items = data.get(provider.get('results', 'results')) if isinstance(data, dict) else data
        if isinstance(items, list):
            for item in items[:100 if dated else 50]:
                if isinstance(item, dict):
                    row = tuple(item.get(provider.get(field, field)) for field in ('title', 'url', 'snippet'))
                    yield (*row, _date(item.get(provider.get('published')))) if dated else row
    elif provider['format'] == 'rss':
        if re.search(r'<!\s*(?:DOCTYPE|ENTITY)', body, re.I):
            return
        for item in ElementTree.fromstring(body).findall('./channel/item')[:30]:
            snippet = re.sub(r'<[^>]{0,300}>', ' ', item.findtext('description') or '')
            link = item.findtext('link')
            if provider.get('link_parameter'):
                link = _direct_link(provider, link)
            row = (item.findtext('title'), link, html.unescape(snippet))
            if dated:
                try:
                    day = parsedate_to_datetime((item.findtext('pubDate') or '')[:100]).date().isoformat()
                except (TypeError, ValueError, OverflowError):
                    day = ''
                yield (*row, day)
            else:
                yield row


def _words(text):
    return [w for w in re.findall(r'[^\W_]+', text.casefold()) if w not in _STOP]


def _documentation(url):
    if not _public_url(url):
        return False
    u = urlsplit(url)
    return bool(u.path.strip('/') and (_DOC_HOST.search(u.hostname) or _DOC_PATH.search(u.path))
                and not re.search(r'(?:^|[/?&])(?:redirect|url|next|return|target|dest)(?:[=/]|$)', unquote(url), re.I))


def _subject(query):
    words = _words(query)
    if len(words) >= 3 and words[-1] in ('work', 'works', 'explained'):
        words.pop()
    return ' '.join(words) or query


def _subject_text(query, window):
    # A planner may append a month for indexes without date support. Don't let
    # calendar terms stand in for the subject, or drop an unrelated target year.
    if not window:
        return query
    parts = query.rsplit(' ', 2)
    if (len(parts) >= 2 and parts[-2].casefold() in {m.casefold() for m in calendar.month_name[1:]}
            and len(parts[-1]) == 4 and parts[-1].isdecimal()
            and window['start'][:4] <= parts[-1] <= window['end'][:4]):
        return parts[0] if len(parts) == 3 else ''
    return query


def _rank(rows, words, limit, query='', discovery=False, window=None):
    words = _words(_subject(_subject_text(query, window))) or words

    def roots(tokens):
        if not window:
            return set(tokens)
        return {s[:-1] if len(s) >= 5 and s.endswith('s') and not s.endswith('ss') else s for s in tokens}

    wanted = roots(words)
    framing = {'latest', 'current', 'today', 'currently', 'newest', 'official', 'reference',
               'documentation', 'manual', 'recent', 'recently', 'overview', 'guide'}
    anchors = wanted - framing
    seen, titles, hosts, ranked = set(), {}, {}, []
    for pos, (title, url, text, *dates) in enumerate(rows):
        # Older indexes sometimes store only the cleartext form of an address.
        # A proposed HTTPS equivalent must pass a real page read before any use.
        proposed = discovery and isinstance(url, str) and url.lower().startswith('http://')
        if proposed:
            url = 'https://' + url[7:]
        if not _public_url(url):
            continue
        title, text = _clean(title, 180), _clean(text, 550)
        if not title or (not text and not discovery):
            continue
        u = urlsplit(url)
        host = u.hostname.removeprefix('www.')
        params = '&'.join(pair for pair in u.query.split('&') if not re.match(
            r'(?:utm_\w+|gclid|fbclid|msclkid)=', pair, re.I))
        url = urlunsplit(('https', u.netloc, u.path, params, u.fragment))
        key = (host, u.path.rstrip('/'), params)
        title_words = roots(_words(title))
        hits = wanted & (title_words | roots(_words(text + ' ' + unquote(u.path + ' ' + u.fragment) + ' ' + host)))
        if wanted and len(hits) < min(5, max(1, math.ceil(len(wanted) * .55))):
            continue
        if anchors and not anchors & hits:
            continue
        if window and not any(not term.isdecimal() for term in hits):
            continue
        authority = host.endswith(('.gov', '.edu', '.gov.uk', '.ac.uk', '.int')) or _documentation(url)
        score = (len(hits) + .45 * len(wanted & title_words)) / max(1, len(wanted))
        score += .38 * authority + .72 / (pos + 1)
        phrase = ' '.join(words)
        if len(words) >= 2 and phrase in ' '.join(_words(title + ' ' + text)):
            score += .24
        if any(len(w) >= 4 and w in host.split('.')[:-1] for w in wanted):
            score += .15
        lead = proposed or not text
        row = {'title': title, 'url': url, 'text': '' if lead else text, 'kind': 'lead' if lead else 'search'}
        if window and dates and dates[0]:
            # Discovery priority only. A feed's date or crawl time cannot be cited.
            row['priority'] = 1 if window['start'] <= dates[0] <= window['end'] else -1
            score += row['priority'] * .95
        ranked.append((score, key, row))
    result = []
    for _, key, row in sorted(ranked, key=lambda x: -x[0]):
        host = key[0]
        title = row['title'].casefold()
        # A syndicated version may be the only readable copy. The reader
        # deduplicates actual text after the pages have been checked.
        copies = titles.setdefault(title, set())
        if key in seen or host in copies or len(copies) >= (2 if window else 1) or hosts.get(host, 0) >= 3:
            continue
        seen.add(key)
        copies.add(host)
        hosts[host] = hosts.get(host, 0) + 1
        result.append(row)
        if len(result) == limit:
            break
    return result


def _lookup(query, limit, deadline, result, state, cancel, discovery, window):
    providers = [p for p in _providers() if window or not p.get('window_only')]
    # Dated research should not stop at five hits from an undated index.
    # Respect configuration order and collect the enabled date-aware providers.
    last_dated = max((i for i, p in enumerate(providers) if window and
                      (p.get('window_only') or p.get('start_parameter') or p.get('published'))), default=0)
    rows = []
    for index, provider in enumerate(providers):
        remaining = deadline - time.monotonic()
        if remaining <= .05 or (cancel and cancel()):
            break
        cutoff = deadline if index == len(providers) - 1 else deadline - remaining * .3
        try:
            body = _get(provider, query, cutoff, state, window)
            if body and time.monotonic() < deadline and not (cancel and cancel()):
                rows.extend(_rows(provider, body, bool(window)))
                result[:] = _rank(rows, _words(query), limit, query, discovery, window)
            if len(result) >= min(limit, 5) and index >= last_dated:
                break
        except (HTTPException, OSError, ValueError, UnicodeError, RecursionError, KeyError, TypeError,
                ElementTree.ParseError, zlib.error, SyntaxError, AssertionError):
            continue


def search(query, limit=8, timeout=8, *, cancel=None, discovery=False, window=None):
    """Return organic results. Only the reader can opt into non-citable, HTTPS-only leads."""
    if not isinstance(query, str) or len(query) > 350 or type(limit) is not int or limit <= 0:
        return []
    query = ' '.join(query.split())
    if (not query or not re.search(r'\w', query) or type(timeout) not in (int, float)
            or not 0 < timeout < math.inf or (cancel and cancel())):
        return []
    if not (discovery and isinstance(window, dict) and _date(window.get('start')) and
            _date(window.get('end')) and window['start'] <= window['end']):
        window = None
    deadline = time.monotonic() + min(timeout, 12.0)
    if not _SLOTS.acquire(blocking=False):
        return []
    result, state = [], {}

    def request():
        try:
            _lookup(query, min(limit, 10), deadline, result, state, cancel, discovery, window)
        finally:
            _SLOTS.release()

    worker = threading.Thread(target=request, name='public-search', daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _SLOTS.release()
        return []
    while worker.is_alive() and (not cancel or not cancel()) and time.monotonic() < deadline:
        worker.join(min(.1 if cancel else timeout, max(0, deadline - time.monotonic())))
    if worker.is_alive() and (sock := state.get('sock')) is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
    return list(result) if not cancel or not cancel() else []
