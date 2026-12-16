"""Public search for a standalone query. No chat access, redirects, result fetching or disk cache."""
from __future__ import annotations

import contextlib
import html
import json
import math
import re
import threading
import time
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup
from urllib3.exceptions import HTTPError

from evidence import _clean, _public_url

_DDG = 'https://html.duckduckgo.com/html/'
_LITE = 'https://lite.duckduckgo.com/lite/'
_MWMBL = 'https://api.mwmbl.org/api/v2/search/'
_WIKI = 'https://en.wikipedia.org/w/rest.php/v1/search/page'
_STACK = 'https://api.stackexchange.com/2.3/search/excerpts'
_ANSWERS = 'https://api.stackexchange.com/2.3/questions/'
_MAX_BYTES = 192 * 1024
_SLOTS = threading.BoundedSemaphore(4)
_COOLDOWN = {}  # Provider deadlines only, never queries, responses or cookies.
_LOCK = threading.Lock()
_STOP = frozenset('''a about an and are as at be by can could did do does for from give how i in into is it
    its me my of on or please show tell than that the their there these this to use was what when where which
    who why will with would you your'''.split())
_TECH = re.compile(r'\b(?:python\d*|javascript|typescript|java|golang|ruby|pandas|numpy|sql|postgresql|'
                   r'sqlite|bash|rust|git|docker|nodejs|html|css|regex|programming|compiler)\b', re.I)
_SYSTEM = re.compile(r'\b(?:ubuntu|debian|linux|systemd|journalctl|systemctl|apt|openssh|ssh|unix)\b', re.I)
_VERSION = re.compile(r'\b(?:version\w*|since|added|introduced|available|availability|supported|supports?|deprecated|removed|released?|api)\b', re.I)
_DOC_PATH = re.compile(r'/(?:docs?|documentation|manuals?|man(?:-pages)?|reference|library|api)/', re.I)
_DOC_HOST = re.compile(r'^(?:docs?|developer[s]?|manpages|manual|learn|man\d*|reference)\.', re.I)


def _pause(endpoint, seconds):
    with _LOCK:
        _COOLDOWN[endpoint] = max(_COOLDOWN.get(endpoint, 0), time.monotonic() + seconds)


def _get(endpoint, params, deadline):
    """Use one uncredentialed request to a fixed endpoint. Never follow a result link."""
    remaining = deadline - time.monotonic()
    provider = _STACK if endpoint.startswith(_ANSWERS) else endpoint
    with _LOCK:
        if remaining <= 0 or time.monotonic() < _COOLDOWN.get(provider, 0):
            return b''
    # Preparing the request directly avoids netrc, ambient proxy configuration, and cookie jars.
    headers = {'User-Agent': 'LocalAI/1.0 (desktop research tool)', 'Accept-Encoding': 'identity',
               'Accept': 'text/html' if endpoint in (_DDG, _LITE) else 'application/json'}
    req = requests.Request('GET', endpoint, params=params, headers=headers).prepare()
    with contextlib.closing(requests.adapters.HTTPAdapter(max_retries=0)) as adapter:
        with adapter.send(req, stream=True, verify=True, proxies={},
                          timeout=(min(2.0, remaining), min(3.0, remaining))) as response:
            if response.status_code in (202, 403, 429, 503):
                delay = response.headers.get('Retry-After', '')
                _pause(provider, max(90, int(delay)) if delay.isdigit() and len(delay) <= 8 else 90)
            if response.status_code != 200:
                return b''
            if response.headers.get('Content-Encoding', 'identity').lower() != 'identity':
                return b''
            if response.headers.get('Content-Type', '').partition(';')[0].strip().lower() != headers['Accept']:
                return b''
            if int(response.headers.get('Content-Length', 0)) > _MAX_BYTES:
                return b''
            data = bytearray()
            while time.monotonic() < deadline:
                part = response.raw.read1(min(8192, _MAX_BYTES + 1 - len(data)), decode_content=False)
                if not part:
                    return bytes(data)
                data.extend(part)
                if len(data) > _MAX_BYTES:
                    break
    return b''


def _direct_link(href):
    if not isinstance(href, str) or len(href) > 5000:
        return ''
    parts = urlsplit(urljoin(_DDG, href))
    if parts.hostname in ('duckduckgo.com', 'www.duckduckgo.com', 'html.duckduckgo.com'):
        if parts.path.rstrip('/') != '/l':
            return ''
        return parse_qs(parts.query, max_num_fields=16).get('uddg', [''])[0]
    return parts.geturl()


def _rows(endpoint, body, site='stackoverflow'):
    """Yield title, URL and snippet triples. Keep only organic results."""
    if endpoint == _LITE:
        doc = BeautifulSoup(body.decode('utf-8', 'replace'), 'html.parser')
        for link in doc.select('a.result-link[href]')[:24]:
            tr = link.find_parent('tr')
            following = tr.find_next_sibling('tr') if tr else None
            snippet = following.select_one('.result-snippet') if following else None
            if not snippet or tr.select_one('.badge--ad, .result-sponsored, .ad-label'):
                continue
            try:
                url = _direct_link(link['href'])
            except (TypeError, ValueError):
                continue
            yield link.get_text(' ', strip=True), url, snippet.get_text(' ', strip=True)
        return
    if endpoint == _DDG:
        doc = BeautifulSoup(body.decode('utf-8', 'replace'), 'html.parser')
        for row in doc.select('.result:not(.result--ad)')[:24]:
            a = row.select_one('a.result__a[href]')
            excerpt = row.select_one('.result__snippet')
            if a and excerpt and not row.select_one('.badge--ad, .result__badge'):
                try:
                    url = _direct_link(a['href'])
                except (TypeError, ValueError):
                    continue
                yield a.get_text(' ', strip=True), url, excerpt.get_text(' ', strip=True)
        return
    data = json.loads(body)
    if not isinstance(data, dict):
        return
    if endpoint == _STACK and type(data.get('backoff')) is int and data['backoff'] > 0:
        _pause(endpoint, data['backoff'])
    if endpoint == _MWMBL:
        items = data.get('results')
        if isinstance(items, list):
            for entry in items[:50]:
                if isinstance(entry, dict):
                    yield entry.get('title'), entry.get('url'), entry.get('content')
        return
    items = data.get('pages' if endpoint == _WIKI else 'items')
    if not isinstance(items, list):
        return
    for item in items[:16]:
        if not isinstance(item, dict):
            continue
        title, snippet = item.get('title'), item.get('excerpt')
        if not isinstance(title, str) or not isinstance(snippet, str):
            continue
        if endpoint == _WIKI:
            key = item.get('key')
            if not isinstance(key, str) or not key or key in ('.', '..'):
                continue
            url = 'https://en.wikipedia.org/wiki/' + quote(key, safe=':()_')
        else:
            qid = item.get('question_id')
            if type(qid) is not int or qid < 1:
                continue
            host = 'unix.stackexchange.com' if site == 'unix' else 'stackoverflow.com'
            url = f'https://{host}/questions/{qid}'
        # Both APIs add highlights. Remove markup before decoding literal code in the text.
        yield html.unescape(title), url, html.unescape(re.sub(r'<[^>]{0,300}>', '', snippet))


def _words(text):
    return [w for w in re.findall(r'[^\W_]+', text.casefold()) if w not in _STOP]


def _symbol(query):
    """Keep member and function names intact for keyword-based API searches."""
    plain = re.sub(r'https?://\S+', '', query, flags=re.I)
    m = re.search(r'\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+|[A-Za-z_]\w*(?=\s*\())', plain)
    if m and len(m[1]) > 3 and not m[1].lower().endswith(('.com', '.org', '.net', '.io', '.dev', '.edu')):
        return m[1]
    if _VERSION.search(plain):
        named = re.search(r'[`\u2018\u2019]([A-Za-z_]\w+)[`\u2018\u2019]|\b([A-Za-z]\w*_\w+)\b', plain)
        if named:
            return named[1] or named[2]
        # A bare module name in a release question gets lost among version numbers.
        terms = [word for word in _words(plain) if not word.isdecimal() and not _VERSION.fullmatch(word)
                 and not _TECH.fullmatch(word) and not _SYSTEM.fullmatch(word)
                 and word not in ('module', 'function', 'method', 'class', 'library', 'first', 'include', 'built', 'introduced')]
        if len(terms) == 1 and len(terms[0]) >= 4 and (_TECH.search(plain) or re.search(r'\bapi\b', plain, re.I)):
            return terms[0]
    return ''


def _documentation(url):
    if not _public_url(url):
        return False
    u = urlsplit(url)
    return bool(u.path.strip('/') and (_DOC_HOST.search(u.hostname) or _DOC_PATH.search(u.path))
                and not re.search(r'(?:^|[/?&])(?:redirect|url|next|return|target|dest)(?:[=/]|$)', unquote(url), re.I))


def _cited_docs(body, site, query, deadline):
    """Discover links in answers. A link is a lead only. Never fetch its target here."""
    data = json.loads(body)
    if not isinstance(data, dict) or data.get('backoff') or data.get('quota_remaining') == 0:
        return []
    questions = {}
    items = data.get('items')
    if not isinstance(items, list):
        return []
    for row in items[:16]:
        if not isinstance(row, dict):
            continue
        qid = row.get('question_id')
        if type(qid) is int and 0 < qid < 10**12 and isinstance(row.get('title'), str):
            questions[qid] = _clean(html.unescape(row['title']), 160)
            if len(questions) == 5:
                break
    if not questions or deadline - time.monotonic() < 0.2:
        return []
    # Only integer IDs returned by the public API are interpolated into this one fixed route.
    endpoint = _ANSWERS + ';'.join(map(str, questions)) + '/answers'
    raw = _get(endpoint, dict(site=site, sort='votes', pagesize=10, filter='withbody'), deadline)
    if not raw:
        return []
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        return []
    if type(data.get('backoff')) is int and data['backoff'] > 0:
        _pause(_STACK, data['backoff'])
    symbol = _symbol(query).casefold()
    leaf = symbol.rsplit('.', 1)[-1]
    wanted = set(_words(query))
    tech = {w for w in wanted if _SYSTEM.fullmatch(w) or _TECH.fullmatch(w)}
    details = {w[:4] for w in wanted - tech if len(w) >= 3 and not _VERSION.fullmatch(w)}
    candidates = []
    for ans in data['items'][:10]:
        if time.monotonic() >= deadline:
            break
        if not isinstance(ans, dict) or type(ans.get('question_id')) is not int:
            continue
        title = questions.get(ans['question_id'])
        if not title or not isinstance(ans.get('body'), str) or type(ans.get('score')) is not int or ans['score'] < 0:
            continue
        titles = set(_words(title))
        page = BeautifulSoup(ans['body'][:32000], 'html.parser')
        for a in page.find_all('a', href=True, limit=30):
            url = a['href']
            if not _documentation(url):
                continue
            u = urlsplit(url)
            label = _clean(a.get_text(' ', strip=True), 90)
            target = unquote(u.hostname + ' ' + u.path + ' ' + u.fragment).casefold()
            tokens = set(_words(re.sub(r'([a-z])([A-Z])', r'\1 \2', unquote(u.hostname + u.path + '#' + u.fragment))))
            if tech and not (tech & tokens):
                continue
            direct = len(details & {w[:4] for w in tokens})
            match = bool(symbol and (symbol in target or leaf in tokens or
                         (len(leaf) >= 5 and leaf in re.sub('[^a-z0-9_]', '', target))))
            module = ('.' in symbol and not u.fragment and
                      u.path.lower().rstrip('/').split('/')[-1].split('.')[0] == symbol.split('.')[0])
            if symbol and not (match or module):
                continue
            # A voted answer can point to many different manuals. Prefer topic matches
            # in the URL itself. A closely matched accepted answer may cite a synonym.
            close = len(wanted & titles) >= max(2, len(wanted) - 1)
            if not (match or module or direct or (close and ans.get('is_accepted') is True and tech & tokens)):
                continue
            score = 6 * match + 2 * direct + close + int(ans.get('is_accepted') is True)
            page_name = unquote(u.fragment or u.path.rstrip('/').split('/')[-1])[:90]
            if len(label) < 4 or label.casefold() in ('here', 'docs', 'documentation', 'link') or '://' in label:
                label = page_name
            source = 'Unix & Linux' if site == 'unix' else 'Stack Overflow'
            row = dict(title=_clean(f'{u.hostname} · {label}', 180), url=url, kind='search',
                       text=f'Reference linked from a {source} answer to “{title}”. Only the citation was retrieved.')
            candidates.append((match or bool(direct) and not symbol, score, row))
    # Keep module-level or synonym-only leads only if no specific link was available.
    best = any(x[0] for x in candidates)
    return [row for exact, _, row in sorted(candidates, key=lambda x: -x[1]) if exact == best]


def _merge(docs, ranked, limit):
    """Keep up to two distinct references ahead of the normal ranked results."""
    selected, used, titles = [], set(), set()
    for row in docs + ranked:
        u = urlsplit(row['url'])
        key = (u.hostname.removeprefix('www.'), u.path.rstrip('/'), u.query)
        if key in used or row['title'].casefold() in titles:
            continue
        used.add(key)
        titles.add(row['title'].casefold())
        selected.append(row)
        if len(selected) == limit:
            break
    return selected


def _subject(query):
    # For encyclopedia search, strip only framing that leaves a noun phrase.
    q = query.rstrip('?! .').strip()
    match = re.fullmatch(r'how (?:does|do) (?:the |a |an )?(.+?) work', q, re.I)
    if match:
        return match.group(1)
    return re.sub(r'^(?:who (?:wrote|composed|directed|invented|created)|who is|what is|what are)\s+'
                  r'(?:(?:the|a|an) )?', '', q, flags=re.I) or query


def _rank(rows, words, limit, query=''):
    subject = _subject(query)
    if subject != query.rstrip('?! .').strip():
        words = _words(subject) or words
    wanted = set(words)
    tech = {word for word in wanted if _SYSTEM.fullmatch(word) or _TECH.fullmatch(word)}
    time_sensitive = re.search(r'\b(?:opening hours?|stock price|weather forecast|today|currently|latest)\b', query, re.I)
    seen, titles, hosts, ranked = set(), set(), {}, []
    for pos, (title, url, text) in enumerate(rows):
        if not _public_url(url):
            continue
        title, text = _clean(title, 180), _clean(text, 550)
        if not title or not text:
            continue
        u = urlsplit(url)
        host = u.hostname.removeprefix('www.')
        if host == 'duckduckgo.com' or host.endswith('.duckduckgo.com') or host in ('answers.com', 'qa.answers.com'):
            continue
        if host == 'en.wikipedia.org' and time_sensitive:
            continue
        params = '&'.join(pair for pair in u.query.split('&') if not re.match(
            r'(?:utm_\w+|gclid|fbclid|msclkid)=', pair, re.I))
        url = urlunsplit(('https', u.netloc, u.path, params, u.fragment))
        key = (host, u.path.rstrip('/'), params)
        title_words = set(_words(title))
        hits = wanted & (title_words | set(_words(text + ' ' + unquote(u.path) + ' ' + host)))
        if wanted and len(hits) < min(5, max(1, math.ceil(len(wanted) * 0.60))):
            continue
        if tech and not (tech & hits):
            continue
        if {'hours', 'opening'} <= wanted and not (hits - {'hours', 'opening', 'times'}):
            continue
        if time_sensitive:
            anchors = wanted - {'latest','stable','current','release','version','today','currently','newest','price','official'}
            if anchors and not (anchors & hits):
                continue
        authority = host.endswith(('.gov', '.edu', '.gov.uk', '.ac.uk', '.int')) or host.startswith(('docs.', 'developer.', 'manual.'))
        score = (len(hits) + 0.45 * len(wanted & title_words)) / max(1, len(wanted))
        score += 0.38 * authority + 0.72 / (pos + 1)
        if len(words) >= 2:
            phrase = ' '.join(words)
            if phrase == ' '.join(_words(title)):
                score += 0.7
            elif phrase in ' '.join(_words(title + ' ' + text)):
                score += 0.24
        if re.search(r'\b(?:official|documentation)\b', title, re.I) or any(
                len(w) >= 4 and w in host.split('.')[:-1] for w in wanted):
            score += 0.13
        if host in ('youtube.com', 'facebook.com', 'pinterest.com', 'reddit.com', 'tiktok.com'):
            score -= 0.25
        ranked.append((score, key, {'title': title, 'url': url, 'text': text, 'kind': 'search'}))
    result = []
    for _, key, row in sorted(ranked, key=lambda x: -x[0]):
        host = key[0]
        title = row['title'].casefold()
        if key in seen or title in titles or hosts.get(host, 0) >= 2:
            continue
        seen.add(key)
        titles.add(title)
        hosts[host] = hosts.get(host, 0) + 1
        result.append(row)
        if len(result) == limit:
            break
    return result


def _lookup(query, limit, deadline, result):
    words = _words(query)
    symbol = _symbol(query)
    technical = _SYSTEM.search(query) or _TECH.search(query) or (symbol and _VERSION.search(query))
    providers = [(_DDG, {'q': query})]
    # Site filters and literal phrases must not silently become broader API searches.
    if not re.search(r'(?:^|\s)(?:site|filetype|inurl):', query, re.I) and ('"' not in query or symbol):
        terms = symbol or ' '.join(words) or query
        if technical:
            site = 'unix' if _SYSTEM.search(query) else 'stackoverflow'
            providers.append((_STACK, dict(q=terms, site=site, pagesize=8, sort='relevance')))
        else:
            # Keep relational questions intact for the encyclopedia's text search.
            subject = _subject(query)
            if re.search(r'\bof\b', subject, re.I):
                subject = query
            providers.append((_WIKI, {'q': subject, 'limit': 8}))
        providers.append((_MWMBL, {'q': query}))
        providers.insert(1, (_LITE, {'q': query}))
    rows, docs = [], []
    for index, (endpoint, params) in enumerate(providers):
        if endpoint == _LITE and len(result) >= min(limit, 2):
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            break
        cutoff = deadline if index == len(providers) - 1 else deadline - remaining * 0.3
        try:
            body = _get(endpoint, params, cutoff)
            if body and time.monotonic() < deadline:
                rows.extend(_rows(endpoint, body, params.get('site', '')))
                ranked = _rank(rows, words, limit, query)
                result[:] = _merge(docs, ranked, limit)
                if endpoint == _STACK:
                    found = _cited_docs(body, params['site'], query, cutoff)
                    docs = _merge(found, [], 2)
                    result[:] = _merge(docs, ranked, limit)
        except (requests.RequestException, HTTPError, OSError, ValueError, UnicodeError, RecursionError):
            continue
        if endpoint == _DDG and len(result) >= min(limit, 2) and (
                not technical or any(_documentation(row['url']) for row in result)):
            break


def search(query, limit=8, timeout=8):
    """Return bounded search excerpts, or [] if no public provider supplied a usable match."""
    if not isinstance(query, str) or len(query) > 350 or type(limit) is not int or limit <= 0:
        return []
    query = ' '.join(query.split())
    if not query or not re.search(r'\w', query) or type(timeout) not in (int, float) or not 0 < timeout < math.inf:
        return []
    deadline = time.monotonic() + min(timeout, 12.0)
    if not _SLOTS.acquire(blocking=False):
        return []
    result = []

    def request():
        try:
            _lookup(query, min(limit, 10), deadline, result)
        finally:
            _SLOTS.release()

    # DNS resolution and a slow trickle can outlast socket timeouts. Bound caller latency
    # independently, never start another provider after the deadline, and cap workers.
    worker = threading.Thread(target=request, name='public-search', daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _SLOTS.release()
        return []
    worker.join(max(0, deadline - time.monotonic()))
    return list(result)
