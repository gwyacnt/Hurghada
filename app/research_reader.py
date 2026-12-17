"""One bounded research round. Accept only the planner's public search terms."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import re
import time
from urllib.parse import unquote, urlsplit, urlunsplit

from evidence import _clean, _publication, _public_url
import web_pages
import web_search


_WALL = re.compile(
    r"(?i)\b(?:access (?:denied|forbidden)|just a moment|request (?:rejected|blocked)|"
    r"checking your browser|verify (?:that )?you(?: are|'re) (?:a )?human|captcha (?:challenge|required)|"
    r"enable javascript (?:and|or) cookies|accept cookies to continue|consent required|"
    r"temporarily unavailable|sign (?:up|in) to (?:read|continue)|subscribe to (?:read|continue)|"
    r"are you a robot|page not found|error 40[134]|403 forbidden|404 not found|"
    r"toegang geweigerd|zugriff verweigert)\b")
_UNSAFE = re.compile(
    r'(?i)(?:^|[/?&;])(?:auth|session|reset|login|log[-_]?out|signin|signout|unsubscribe|'
    r'checkout|account|callback|redirect|redirect_uri|target|dest|return|url|next|email|password|'
    r'consent|invite|activate)(?:[=?/&;]|$)|(?:^|/)[\da-f]{36,}(?:[/?]|$)|@')
_MEDIA = re.compile(r'\.(?:zip|tar|gz|exe|iso|mov|mp[34]|avi|webm|svg|jpe?g|png|gif|webp|docx?|xlsx?)$', re.I)
_PATH_VERSION = re.compile(r'(?<=[A-Za-z0-9_-])@v?[0-9]+(?:\.[0-9]+){1,3}(?=/|$)')
_ACTION = re.compile(
    r'(?i)(?:^|[/._-])(?:login|log[-_]?in|logout|sign[-_]?(?:in|up|out)|unsubscribe|subscribe|'
    r'create|delete|remove|destroy|save|edit|update|submit|activate|verify|register|signup|join|'
    r'follow|share|report|purchase|checkout|cart|basket|vote|like|send|callback|redirect)(?:[/._-]|$)')
_FRAMING = frozenset('official overview documentation information references sources explained '
                     'example examples guide tutorial definition work works working'.split())
_SEARCH_TIMEOUT = 8.5
_ROUND_TIMEOUT = 21
_MAX_OPEN = 16
_MAX_ROWS = 12


def _terms(text):
    words = web_search._words(text)
    roots = {w[:-1] if len(w) >= 5 and w.endswith('s') and not w.endswith('ss') else w
             for w in words if len(w) > 1 or w.isdecimal()}
    return roots - _FRAMING or roots


def _url(value):
    if not _public_url(value):
        return ''
    p = urlsplit(value)
    path = unquote(p.path)
    # A version suffix belongs to a path component, never an authority, query or fragment.
    checked = _PATH_VERSION.sub('', path)
    if ('@' in unquote(p.query + '#' + p.fragment) or '%' in checked
            or _UNSAFE.search(checked + '?' + unquote(p.query)) or _MEDIA.search(path)):
        return ''
    fields = [s for s in p.query.split('&') if not re.match(r'(?i)(?:utm_\w+|gclid|msclkid|fbclid)=', s)]
    return urlunsplit(('https', p.netloc, p.path, '&'.join(fields), p.fragment))


def _key(url):
    p = urlsplit(url)
    return (p.hostname.removeprefix('www.'), p.path.rstrip('/'), tuple(sorted(p.query.split('&'))))


def _read_only(url):
    if not _url(url):
        return False
    p = urlsplit(url)
    path = unquote(p.path)
    return not p.query and '%' not in path and not _ACTION.search(path)


def _site(url):
    labels = urlsplit(url).hostname.split('.')
    suffix = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in (
        'com', 'co', 'ac', 'gov', 'org', 'net', 'edu', 'go') else 2
    return '.'.join(labels[-suffix:])


def _authority(url):
    host = urlsplit(url).hostname
    return (web_search._documentation(url) or
            bool(re.search(r'\.(?:gov|edu|int|gov\.[a-z]{2}|ac\.[a-z]{2}|edu\.[a-z]{2})$', host)))


def _normalize(raw, kind):
    if not isinstance(raw, dict) or not (url := _url(raw.get('url'))):
        return None
    title = _clean(raw.get('title'), 180) or urlsplit(url).hostname
    text = _clean(raw.get('text'), 2600 if kind == 'page' else 550)
    if kind == 'search' and raw.get('kind') == 'lead':
        kind = 'lead'
    if (not text and kind != 'lead') or _WALL.search(title + ' ' + text[:220]):
        return None
    return dict(title=title, url=url, text=text, kind=kind, **_publication(raw, kind))


def _score(row, terms, *, dated=False):
    """Require the subject in the source itself, not just in search snippets or metadata."""
    url = urlsplit(row['url'])
    title = _terms(row['title'])
    path = _terms(unquote(url.hostname + ' ' + url.path + ' ' + url.fragment))
    body = _terms(row['text'])
    match = terms & (title | path | body)
    if not terms or len(match) < min(len(terms), 4, max(2, (len(terms) + 1) // 2)):
        return 0
    if row['kind'] == 'page' and (len(row['text']) < 38 or not (body & terms)):
        return 0
    if dated and row['kind'] == 'page' and not any(not word.isdecimal() for word in body & terms):
        # A matching headline with only a year in the actual passage is insufficient.
        return 0
    publisher = bool({w for w in terms if len(w) >= 3} & set(url.hostname.split('.')[:-1]))
    return ((3 * len(match) + 2.5 * len(terms & title) + 2 * len(terms & body)) / len(terms)
            + 1.65 * _authority(row['url']) + .9 * publisher + .45 * bool(url.fragment))


def _precision(row, queries, terms):
    """Reward literal multi-part names and pages that cover several facets of the request."""
    excerpt = (row['title'] + ' ' + row['text']).casefold()
    compact = re.sub(r'\s*([._-])\s*', r'\1', excerpt)
    names = {name.casefold() for query in queries for name in
             re.findall(r'(?<!\w)\w+(?:[.-]\w+)+\b|\b\w+_\w+\b|\b\w*[a-z][A-Z]\w*\b|'
                        r'\b[A-Za-z]+\d+[A-Za-z0-9]*\b', query)}
    actual = _terms(excerpt)
    distinct = set().union(*terms.values())
    # A passage that connects multiple requested concepts is more useful than
    # scattered mentions across unrelated sections of a long document.
    local = max((len(_terms(excerpt[pos:pos+420]) & distinct)
                 for pos in range(0, len(excerpt), 255)), default=0)
    return (3.4 * sum(name in compact for name in names) / max(1, len(names))
            + (1.7 * len(actual & distinct) + 2.5 * local) / max(1, len(distinct)))


def _shingles(text):
    tokens = re.findall(r'\w+', text.casefold())
    return set(zip(tokens, tokens[1:], tokens[2:], tokens[3:])) or {tuple(tokens)}


def _diverse(items, limit, *, compare_text=False):
    """Greedy re-ranking keeps distinct publishers and different query facets visible."""
    remaining = sorted(items, key=lambda x: -x['score'])
    kept, counts, covered, fingerprints = [], {}, set(), []
    while remaining and len(kept) < limit:
        def score(item):
            repeats = counts.get(item['site'], 0)
            return item['score'] - 1.8 * repeats + 1.1 * (item['query'] not in covered)
        i = max(range(len(remaining)), key=lambda n: score(remaining[n]))
        item = remaining.pop(i)
        site = item['site']
        if counts.get(site, 0) >= 3:
            continue
        if compare_text:
            fp = _shingles(item['row']['text'])
            if any(len(fp & other) >= .78 * min(len(fp), len(other)) for other in fingerprints):
                continue
            fingerprints.append(fp)
        kept.append(item)
        covered.add(item['query'])
        counts[site] = counts.get(site, 0) + 1
    return kept


def _parallel(items, operation, job, deadline, workers):
    if not items:
        return []
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='research')
    futures = [pool.submit(operation, item) for item in items]
    pending = set(futures)
    try:
        while pending and time.monotonic() < deadline:
            if job.get('cancel'):
                raise InterruptedError
            _, pending = wait(pending, timeout=.08, return_when=FIRST_COMPLETED)
        if job.get('cancel'):
            raise InterruptedError
        return [(item, f.result()) for item, f in zip(items, futures)
                if f.done() and not f.cancelled() and f.exception() is None]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _public_queries(queries):
    # The upstream planner owns query generation. Do not send history, URLs or local paths.
    if not isinstance(queries, (list, tuple)):
        return []
    result = {}
    for query in queries:
        if (not isinstance(query, str) or not 1 <= len(query) <= 250
                or re.search(r'[@\\/\x00-\x1f{}=|]|(?i:\b(?:password|bearer|credentials?|localhost|api[_ -]?key)\b)', query)):
            continue
        query = ' '.join(query.split())
        if _terms(query):
            result.setdefault(query.casefold(), query)
        if len(result) == 4:
            break
    return list(result.values())


def _shorten(queries, previous):
    """Derive at most two short discovery phrases from literal public terms only."""
    known = {q.casefold() for q in (*queries, *previous) if isinstance(q, str)}
    choices = {}
    for query in queries:
        # Never change quoted phrases, operators, or the scope of exclusions.
        if re.search(r'["“”:]|(?:^|\s)-\w', query):
            continue
        words = [w for w in re.findall(r'[\w]+(?:[.-][\w]+)*(?:\+\+|#)?', query)
                 if w.casefold() not in web_search._STOP | _FRAMING]
        if len(words) < 3:
            continue
        for i in range(len(words) - 1):
            pair = words[i:i+2]
            phrase = ' '.join(pair)
            if phrase.casefold() in known or not any(len(w) >= 3 and not w.isdecimal() for w in pair):
                continue
            # Names with punctuation/case transitions, agreeing phrases across
            # searches, and the leading subject tend to be useful index keys.
            score = 4 / (i+1) + sum(min(len(w), 12) / 8 for w in pair)
            score += 2 * sum(bool(re.search(r'[a-z][A-Z]|\w[._-]\w|[A-Za-z]\d', w)) for w in pair)
            score += sum(phrase.casefold() in q.casefold() for q in queries)
            key = phrase.casefold()
            if key not in choices or score > choices[key][0]:
                choices[key] = (score, phrase, query)
    ranked = sorted(choices.values(), key=lambda x: -x[0])
    if not ranked:
        return []
    first = ranked[0]
    second = next((r for r in ranked[1:] if r[2] != first[2]), None)
    if not second and len(ranked) > 1:
        second = ranked[1]
    return [(v[1], v[2]) for v in (first, second) if v]


def collect_round(queries, job, seen, candidates=()):
    """Return up to 12 ranked page excerpts or explicitly labeled fallback snippets.

    The caller supplies public queries and a per-turn set of previously opened URLs.
    The publication window filters evidence locally before ranking. No history is sent.
    """
    if job.get('cancel'):
        raise InterruptedError
    queries = _public_queries(queries)
    if not queries:
        return []
    window = job.get('_publicationWindow')
    terms = {q: _terms(web_search._subject_text(q, window)) for q in queries}
    queries = [q for q in queries if terms[q]]
    if not queries:
        return []
    old = {_key(clean) for url in seen if (clean := _url(url))}
    now = time.monotonic()
    deadline = now + _ROUND_TIMEOUT
    job['stage'] = 'Searching public sources'

    def search(query, timeout=_SEARCH_TIMEOUT):
        if job.get('cancel'):
            return []
        return web_search.search(query, limit=10, timeout=timeout, cancel=lambda: job.get('cancel', False),
                                 discovery=True, window=window if not job.get('_approvedTopics') else None)

    results = _parallel(queries, search, job, now + _SEARCH_TIMEOUT + .2, 4)
    leads = {}

    def consider(row, query, rank, target, *, short='', priority=0):
        key = _key(row['url'])
        if key in old:
            return
        score = _score(row, terms[query])
        if not score and short:
            score = .42 * _score(row, _terms(short))
        if not score:
            return
        score += 1.8 / (1 + rank)
        if window and priority in (-1, 1):
            score += 3 * priority
        if key not in target or score > target[key]['score']:
            target[key] = dict(row=row, query=query, score=score, site=_site(row['url']))

    for query, hits in results:
        for index, raw in enumerate((hits or [])[:10]):
            row = _normalize(raw, 'search')
            if row:
                consider(row, query, index, leads, priority=raw.get('priority'))
    # Long-tail phrases may match nothing in a smaller index. Discover leads
    # with fewer words, then read and evaluate against the *original* queries.
    if not job.get('_approvedTopics') and (len(leads) < 5 or len({v['site'] for v in leads.values()}) < 3):
        history = job.get('web', {}).get('queries', [])
        # Shortening month-qualified queries must not produce date-only searches.
        candidates_for_shortening = [q for q in queries if web_search._subject_text(q, window) == q]
        fragments = dict(_shorten(candidates_for_shortening, history if isinstance(history, list) else []))
        if fragments and not job.get('cancel'):
            job['stage'] = 'Checking shorter public search terms'
            if isinstance(history, list):
                history.extend(fragments)
            stop = min(deadline - 6, time.monotonic() + 3.6)
            more = _parallel(list(fragments), lambda q: search(q, max(.05, stop-time.monotonic()-.1)),
                             job, stop, 2)
            for phrase, hits in more:
                for index, raw in enumerate((hits or [])[:10]):
                    row = _normalize(raw, 'search')
                    if row:
                        consider(row, fragments[phrase], index+1, leads, short=phrase, priority=raw.get('priority'))
    # Planner-proposed URLs are discovery leads only. They are never citations unless
    # their own page is successfully read and independently matches the subject.
    direct = []
    for url in (candidates[:3] if isinstance(candidates, (tuple, list)) else ()):
        if not _read_only(url) or urlsplit(url).fragment or _key(url) in old:
            continue
        key = _key(url)
        if any(_key(r['row']['url']) == key for r in direct):
            continue
        address = _terms(unquote(url))
        query = max(queries, key=lambda q: len(address & terms[q]))
        if not address & terms[query]:
            continue
        direct.append(dict(row={'url': url}, query=query, score=7, site=_site(url), strict=True, proposed=True))
        leads.pop(key, None)
    first = direct + _diverse(leads.values(), _MAX_OPEN - 4 - len(direct))
    if not first:
        return []
    pages, references, opened = {}, {}, set()

    def open_page(item):
        if job.get('cancel') or deadline - time.monotonic() < .25:
            return None, []
        url, refs = item['row']['url'], []
        opened.add(url)
        # A broad search may surface the best reference for a precise subquestion.
        # Include those neighboring terms in local passage selection, never in the request.
        focus = item['query']
        related = [q for q in queries if q != focus and terms[q] & terms[focus]]
        keywords = ' '.join([focus, *related])[:600]
        limit = 3.6 if item.get('followed') else 4.5
        page = web_pages.fetch_page(url, keywords, min(limit, deadline - time.monotonic()),
                                    references=None if item.get('followed') else refs,
                                    cancel=lambda: job.get('cancel', False),
                                    allow_url=_read_only if item.get('strict') else _url)
        return page, refs

    def gather(items, follow):
        job['stage'] = 'Reading public pages' if follow else 'Checking additional sources'
        try:
            fetched = _parallel(items, open_page, job, deadline, 6)
        finally:
            seen.update(opened)
        for item, (raw, links) in fetched:
            row = _normalize(raw, 'page')
            query = item['query']
            if row:
                seen.add(row['url'])
                key = _key(row['url'])
                value = max(_score(row, wanted, dated=bool(window)) for wanted in terms.values())
                if key not in old and key not in pages and value:
                    weight = value + .15 * item['score'] + _precision(row, queries, terms)
                    pages[key] = dict(row=row, query=query, site=_site(row['url']),
                                      score=weight + .6 * bool(item.get('proposed')))
            # A table of contents can include a precise link even when there is
            # too little prose on the landing page itself to cite it.
            if follow and (row or not raw):
                source_site = _site(row['url']) if row else item['site']
                for url, label in links:
                    if not _read_only(url):
                        continue
                    same = _site(url) == source_site
                    address_terms = _terms(unquote(url))
                    if not same and not (terms[query] & address_terms):
                        continue
                    if not row and not same:
                        continue
                    for q in queries:
                        if len(terms[q] & (address_terms | _terms(label))) < min(2, len(terms[q])):
                            continue
                        lead = dict(title=label, url=url, kind='search', text=label)
                        consider(lead, q, 0, references)
    if job.get('cancel'):
        raise InterruptedError

    gather(first, True)
    old.update(_key(url) for url in seen if _public_url(url))
    for ref in references.values():
        ref.update(strict=True, followed=True)
    more = {**leads, **references}
    extra = _diverse([item for key, item in more.items() if key not in old], _MAX_OPEN - len(first))
    if extra and (references or window or len(pages) < 6) and deadline - time.monotonic() > .4:
        gather(extra, False)
    if window:
        # Undated and stale articles must not crowd a qualifying page out of
        # the shortlist. A search snippet cannot prove original publication.
        from research_context import eligible
        dated = eligible([v['row'] for v in pages.values()], window, job.setdefault('web', {}))
        candidates = [pages[_key(row['url'])] for row in dated]
        return [v['row'] for v in _diverse(candidates, _MAX_ROWS, compare_text=True)]
    selected = _diverse(pages.values(), _MAX_ROWS, compare_text=True)
    # Search excerpts are a last resort and are never represented as opened pages.
    if len(selected) < 3:
        sites = {item['site'] for item in selected}
        eligible = [item for key, item in leads.items() if key not in pages and item['site'] not in sites
                    and item['row']['kind'] == 'search' and len(item['row']['text']) >= 70
                    and _score(item['row'], terms[item['query']])]
        selected.extend(_diverse(eligible, 3 - len(selected), compare_text=True))
    return [item['row'] for item in selected]
