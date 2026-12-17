"""Read a public HTTPS page on explicit request. Query terms never enter the transport."""
from contextlib import suppress
from datetime import date, datetime
from http.client import HTTPException, HTTPResponse
import ipaddress
import re
import socket
import ssl
import tempfile
import threading
import time
import zlib
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from evidence import _clean, _public_url


_LIMIT = 4_000_000
_SLOTS = threading.BoundedSemaphore(6)
_TYPES = ('text/html', 'application/xhtml+xml', 'text/plain', 'application/pdf')
_PDF_SLOTS = threading.BoundedSemaphore(2)
_WORD = re.compile(r'[^\W_]{2,}')
_STOP = set('the an and or to of for in is as with on by at what why when how does do are it this that from '
            'which where could can should would please tell about work works official overview explained'.split())


def _left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def _addresses(host):
    # Check every answer before connecting. Never hand a name back to connect().
    targets = []
    for family, _, _, _, addr in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM,
                                                    proto=socket.IPPROTO_TCP):
        ip = ipaddress.ip_address(addr[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
                or ip.is_loopback or ip.is_unspecified or '%' in addr[0]
                or family != (socket.AF_INET if ip.version == 4 else socket.AF_INET6)
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo
                                         or ip not in ipaddress.ip_network('2000::/3')))):
            raise ValueError('Non-public destination')
        targets.append((family, str(ip)))
    return targets[:3]


def _get(url, deadline, state, *, types=None, limit=None):
    types = _TYPES if types is None else types
    limit = _LIMIT if limit is None else min(limit, _LIMIT)
    parts = urlsplit(url)
    safe = "/%:@!$&'()*+,;=-._~"
    target = quote(parts.path or '/', safe=safe)
    if parts.query:
        target += '?' + quote(parts.query, safe=safe + '?')
    request = (f'GET {target} HTTP/1.1\r\nHost: {parts.netloc}\r\n'
               'User-Agent: LocalAI/1.0 (public document reader)\r\n'
               f'Accept: {", ".join(types)}\r\n'
               'Accept-Encoding: identity\r\nConnection: close\r\n\r\n').encode('ascii')
    for family, ip in _addresses(parts.hostname):
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            raw.settimeout(_left(deadline))
            try:
                raw.connect((ip, 443))
            except OSError:
                continue
            raw.settimeout(_left(deadline))
            context = ssl.create_default_context()
            with context.wrap_socket(raw, server_hostname=parts.hostname) as sock:
                state['sock'] = sock
                sock.settimeout(_left(deadline))
                sock.sendall(request)
                with HTTPResponse(sock) as page:
                    page.begin()
                    if page.status in (301, 302, 303, 307, 308):
                        dest = page.getheader('Location', '')
                        if not dest or len(dest) > 2048 or any(ord(c) < 33 for c in dest):
                            raise ValueError('Invalid redirect')
                        return urljoin(url, dest), None
                    state['status'] = page.status
                    state['retry_after'] = page.getheader('Retry-After', '')
                    if page.status in (408, 502, 504) and not state['retry_after']:
                        raise ConnectionResetError('Temporary upstream error')
                    mime = page.getheader('Content-Type', '').split(';')[0].strip().lower()
                    encoding = page.getheader('Content-Encoding', 'identity').strip().lower()
                    if (page.status != 200 or mime not in types
                            or encoding not in ('identity', 'gzip')
                            or not 0 <= int(page.getheader('Content-Length', '0')) <= limit):
                        raise ValueError('Unsupported page')
                    data = page.read(limit + 1)
                    if len(data) > limit or (page.length or 0) > 0:
                        raise ValueError('Oversized or incomplete page')
                    if encoding == 'gzip':
                        decoder = zlib.decompressobj(zlib.MAX_WBITS + 16)
                        data = decoder.decompress(data, limit + 1)
                        if len(data) > limit or not decoder.eof or decoder.unused_data:
                            raise ValueError('Invalid compressed response')
                    if mime == 'application/pdf':
                        if not data.startswith(b'%PDF-') or b'%%EOF' not in data[-2048:]:
                            raise ValueError('Invalid PDF envelope')
                        return mime, data
                    charset = page.headers.get_content_charset()
                    encoding = 'cp1252' if charset in ('iso-8859-1', 'windows-1252') else 'utf-8-sig'
                    return mime, data.decode(encoding, 'replace')
    raise OSError('Page unavailable')


def _pdf_text(data, deadline):
    """Untrusted documents are decoded only in the existing no-network Poppler sandbox."""
    from localtools import _sandbox
    if not _PDF_SLOTS.acquire(timeout=_left(deadline)):
        raise TimeoutError
    try:
        # A private temporary file provides the worker with a readonly descriptor.
        # Do not use the remote host, URL or filename as a local path.
        with tempfile.NamedTemporaryFile(prefix='public-document-', dir='/dev/shm') as source:
            source.write(data)
            source.flush()
            text = _sandbox('pdftext', files={'source': source.name}, timeout=min(5, _left(deadline)),
                            max_output=2_000_000)
        return text.decode('utf-8', 'replace')
    finally:
        _PDF_SLOTS.release()


def _references(page, url, query):
    """Rank public link labels without opening them. Keep relative manual/table-of-contents links."""
    wanted = set(_WORD.findall(query.casefold())) - _STOP
    current = urlsplit(url)
    ranked = {}
    for tag in page.find_all('a', href=True, limit=3500):
        href = tag.get('href')
        if (not isinstance(href, str) or not href or href.startswith('#') or '?' in href
                or len(href) > 2048 or any(ord(c) < 33 for c in href) or tag.has_attr('download')
                or set(tag.get('rel') or ()) & {'sponsored', 'ugc'}):
            continue
        try:
            target = urljoin(url, href)
            part = urlsplit(target)
        except ValueError:
            continue
        if (part.query or (part.hostname == current.hostname and part.path == current.path)
                or not _public_url(target)):
            continue
        label = _clean(tag.get_text(' ', strip=True) or tag.get('aria-label') or tag.get('title'), 155)
        if not label or label.isdecimal():
            continue
        hits = wanted & set(_WORD.findall(label.casefold()))
        path_hits = wanted & set(_WORD.findall(unquote(part.path + ' ' + part.fragment).casefold()))
        if not (hits or path_hits):
            continue
        score = 3 * len(hits) + 2 * len(path_hits) + int(bool(part.fragment))
        if target not in ranked or score > ranked[target][0]:
            ranked[target] = (score, label)
    return [(u, ranked[u][1]) for u in sorted(ranked, key=lambda u: -ranked[u][0])[:80]]


_PUBLICATION_KEYS = frozenset({
    'article:published_time', 'og:published_time', 'og:article:published_time', 'datepublished', 'pubdate',
    'publishdate', 'date_published', 'published_at', 'publication_date', 'publicationdate',
    'citation_publication_date', 'citation_online_date',
    'dc.date.issued', 'dcterms.issued', 'prism.publicationdate',
})
_PUBLISHED_LABEL = re.compile(
    r'^\s*(?:(?:first |originally )?published(?: online)?(?: on)?|first publication|publication date|'
    r'date (?:of publication|published))\b\s*[:–-]?\s*', re.I)
_MONTHS = {label: n for n, word in enumerate(
    'january february march april may june july august september october november december'.split(), 1)
    for label in (word, word[:3])}
_MONTHS['sept'] = 9


def _calendar_day(raw):
    """Use the publisher's calendar date, including its original offset at midnight."""
    if not isinstance(raw, str) or len(raw) > 90:
        return None
    value = ' '.join(raw.split()).casefold()
    try:
        if re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}[t ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.\d+)?)?'
                        r'(?:z|[+-]\d\d:?\d\d)?', value):
            return datetime.fromisoformat(value.upper()).date().isoformat()
        numeric = re.fullmatch(r'([0-9]{4})([-/])([0-9]{1,2})\2([0-9]{1,2})', value)
        if numeric:
            return date(int(numeric[1]), int(numeric[3]), int(numeric[4])).isoformat()
        named = re.fullmatch(
            r'(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]{0,6},? )?'
            r'(?:(\d{1,2})(?:st|nd|rd|th)? ([a-z]{3,9})\.?|([a-z]{3,9})\.? (\d{1,2})(?:st|nd|rd|th)?),? (\d{4})'
            r'(?:,? (?:at )?(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?'
            r'(?: (?:[a-z]{2,5}|[+-]\d{2}:?\d{2}))?)?', value)
        if named:
            return date(int(named[5]), _MONTHS[named[2] or named[3]], int(named[1] or named[4])).isoformat()
    except (ValueError, KeyError):
        pass
    return None


def _article_dates(soup, url):
    """Read page-level metadata before stripping scripts. Never execute them."""
    from page_metadata import _article, _page_ids, _schema
    og = soup.find('meta', property='og:url', content=True)
    graph_matches = not og or _page_ids(soup, url)(og['content'])
    for tag in soup.find_all('meta', limit=400):
        keys = {str(tag.get(attr, '')).casefold().strip() for attr in ('property', 'name', 'itemprop')}
        if not keys & _PUBLICATION_KEYS:
            continue
        if not graph_matches and any(k.startswith(('og:', 'article:')) for k in keys):
            continue
        if tag.find_parent(['aside', 'nav', 'footer', 'template', 'blockquote', 'article', 'li']):
            continue
        if tag.find_parent(attrs={'itemscope': True}):
            continue
        yield _calendar_day(tag.get('content'))
    # The structured-page reader resolves mainEntity and @graph locally and
    # declines ambiguous graphs. Avoid unrelated embedded comments or products.
    entity, _ = _schema(soup, url)
    if _article(entity):
        yield _calendar_day(entity.get('datePublished'))


def _byline_dates(main):
    # A time element can be an event, comment or revision. Require an explicit
    # publication field or publication label within the article's byline.
    from page_metadata import _article

    def in_article(tag):
        scope = tag.find_parent(attrs={'itemscope': True, 'itemtype': True})
        return scope is None or _article({'@type': scope['itemtype'].split()})

    def revision(tag):
        return ('datemodified' in str(tag.get('itemprop', '')).casefold().split() or
                bool(set(tag.get('class', [])) & {'modified', 'last-modified', 'date-modified'}))

    articles = main.find_all('article', limit=2) if main.name != 'article' else []
    if len(articles) > 1:
        return
    root = articles[0] if articles else main
    for tag in root.find_all(['time', 'span', 'data', 'meta'], limit=160):
        if tag.find_parent(['aside', 'blockquote', 'li', 'footer', 'nav']):
            continue
        if not in_article(tag) or revision(tag):
            continue
        if ('datepublished' in str(tag.get('itemprop', '')).casefold().split()
                or tag.name == 'time' and (tag.has_attr('pubdate') or
                                           set(tag.get('class', [])) & {'published', 'date-published', 'publish-date'})):
            yield _calendar_day(tag.get('datetime') or tag.get('content') or tag.get_text(' ', strip=True))
    for node in root.find_all(string=_PUBLISHED_LABEL, limit=8):
        if (not in_article(node) or revision(node.parent)
                or node.find_parent(['blockquote', 'li', 'table', 'pre', 'code', 'figure', 'a', 's', 'del'])):
            continue
        value = _PUBLISHED_LABEL.sub('', str(node)).strip()
        if not value and node.parent.name in ('strong', 'b', 'span', 'em', 'label'):
            text = node.parent.next_sibling
            if isinstance(text, str):
                value = text.strip().lstrip(':').strip()
        if not value:
            sibling = node.find_next_sibling() or node.parent.find_next_sibling()
            if sibling and sibling.name in ('time', 'span', 'strong', 'b') and not revision(sibling):
                value = sibling.get('datetime') or sibling.get_text(' ', strip=True)
        # A revision beside the original byline is never the publication date.
        if len(value) <= 240:
            value = re.split(r'\b(?:last )?(?:updated|modified|revised)\b', value,
                             maxsplit=1, flags=re.I)[0].rstrip(' \t\n|·,–-')
            yield _calendar_day(value)


def _extract(url, mime, document, query, references=None):
    title = urlsplit(url).hostname
    anchored = False
    published = set()
    if mime in ('application/pdf', 'text/plain'):
        # No guessing from copyright years, references, or PDF file timestamps.
        for line in document[:1200].splitlines()[:18]:
            if _PUBLISHED_LABEL.match(line):
                published.add(_calendar_day(_PUBLISHED_LABEL.sub('', line)))
    if mime == 'application/pdf':
        title = next((_clean(line, 155) for line in document[:900].splitlines()
                      if len(line.strip()) >= 12 and re.search(r'[^\W\d_]{3}', line)), title)
        blocks = ((para, 'PDF page ' + str(number)) for number, page in enumerate(document.split('\f')[:250], 1)
                  for para in re.split(r'\n[ \t]*\n', page))
    elif mime == 'text/plain':
        blocks = ((line, '') for line in document.splitlines())
    else:
        if document.count('<') > 90_000:
            return None
        soup = BeautifulSoup(document, 'html.parser')
        published.update(_article_dates(soup, url))
        for node in soup.select('footer, script, style, form, noscript, template, '
                                'svg, iframe, canvas, [hidden], [aria-hidden=true]'):
            node.decompose()
        if references is not None:
            references.extend(_references(soup, url, query))
        for node in soup.select('nav, aside, [role=navigation], [role=menu], [role=menubar], [role=tree], '
                                '[role=contentinfo], [role=complementary], [role=search], '
                                '.related-posts, .related-articles, .advertisement, .comment-list, .cookie-banner'):
            node.decompose()
        heading = soup.title or soup.find('h1')
        if heading:
            title = heading.get_text(' ', strip=True) or title
        main = soup.find('main') or soup.find(role='main') or soup.body or soup
        # Prefer the article owning the page heading. Do not mix in adjacent
        # recommendations, comments, or a more recent date from an article card.
        headings = main.find_all('h1', limit=2)
        article = headings[0].find_parent('article') if len(headings) == 1 else None
        if not article and main.name not in ('main', 'article') and main.get('role') != 'main':
            articles = main.find_all('article', limit=2)
            article = articles[0] if len(articles) == 1 else None
        if article:
            main = article
            for other in main.find_all('article'):
                other.decompose()
        published.update(_byline_dates(main))
        fragment = unquote(urlsplit(url).fragment)
        anchor = main.find(id=fragment) if fragment else None
        if not anchor:
            for name in re.findall(r'\b\w+(?:\.\w+)+\b', query[:500])[:5]:
                anchor = main.find(id=name)
                if anchor:
                    break
        if not anchor:
            query_terms = set(_WORD.findall(query[:600].casefold())) - _STOP
            matches = []
            for term in main.find_all('dt', id=True, limit=1200):
                labels = set(_WORD.findall(str(term['id']).casefold()))
                if len(labels) >= 2 and labels <= query_terms:
                    matches.append(term)
            if len(matches) == 1:
                anchor = matches[0]
        if anchor:
            anchored = True
            # Technical manuals often put the link target on the term, not its definition.
            summary = anchor.find_parent('summary')
            if summary and summary.parent.name == 'details':
                main = summary.parent
            elif anchor.name == 'dt':
                main = anchor.find_next_sibling('dd') or anchor.parent
            elif anchor.name in ('section', 'article', 'div'):
                main = anchor
            elif anchor.parent.name == 'section':
                main = anchor.parent

        def visible():
            nodes = main.find_all(['p', 'li', 'pre', 'dd', 'tr', 'blockquote', 'h2', 'h3', 'h4',
                                   'div', 'section', 'figcaption', 'address'], limit=5000)
            heading = ''
            leads = signatures = conditions = 0
            identity = roots(title)
            for node in nodes or [main]:
                if node.name in ('h2', 'h3', 'h4'):
                    heading = _clean(node.get_text(' ', strip=True), 110)
                    continue
                if node.name in ('div', 'section') and node.find(['div','section','h2','h3','h4','figure','table']):
                    continue
                if node.name in ('div', 'section') and node.find_parent(['tr', 'pre', 'li', 'blockquote']):
                    continue
                if node.name not in ('p', 'pre') and node.find(['p', 'pre', 'li', 'tr']):
                    continue
                raw = node.get_text(' ', strip=True)
                if node.name == 'tr':
                    cells = (c.get_text(' ', strip=True) for c in node.find_all(['td','th'], recursive=False))
                    raw = ' | '.join(c for c in cells if c) or raw
                if not raw:
                    continue
                # Navigation often uses ordinary tables and lists, including
                # short version labels outside the link itself.
                linked = sum(len(a.get_text(' ', strip=True)) for a in node.find_all('a', href=True, limit=90))
                if node.name != 'pre' and (linked > .56 * len(raw) or
                        (linked and len(raw) - linked < 12 and node.name in ('li','tr','div'))):
                    continue
                # Bind short notes and table values to their declared subject. Remove
                # navigation and links from scoring rather than adding invented context.
                parent = node if node.name == 'dd' else node.find_parent('dd')
                term = parent.find_previous_sibling('dt') if parent else None
                context = _clean(term.get_text(' ', strip=True), 125) if term else heading
                if node.name == 'tr':
                    table = node.find_parent('table')
                    first = table.find('tr') if table else None
                    if first and first is not node and first.find('th'):
                        context = _clean(first.get_text(' | ', strip=True), 145)
                priority = ''
                if anchored or heading_hits or not words:
                    signature = re.search(r'[\w.:_-]+\s*\([^()\n]{0,135}\)', raw[:500])
                    if (signatures < 2 and leads < 2 and node.name in ('pre', 'tr', 'div')
                            and signature and (anchored or roots(signature[0]) & identity)):
                        priority = 'signature'
                        signatures += 1
                    elif (not conditions and term and len(raw) <= 235 and len(roots(raw) & words) >= 2
                          and re.search(r'(?i)\b(?:if|unless|must|required|only when)\b', raw[:75])):
                        priority = 'condition'
                        conditions += 1
                    elif (leads < 2 and node.name in ('p','dd','blockquote') and len(raw) >= 26
                          and len(_WORD.findall(raw[:500])) >= 4 and (anchored or not node.find_parent('details'))
                          and (linked < .23 * len(raw) or len(raw)>135)):
                        priority = 'lead'
                        leads += 1
                yield raw, context, priority
        blocks = visible()
    def roots(value):
        value = re.sub(r'([a-z])([A-Z])', r'\1 \2', value)
        return {word[:-1] if len(word) > 4 and word.endswith('s') and not word.endswith('ss') else word
                for word in _WORD.findall(value.casefold()) if word not in _STOP}
    words = roots(query[:600])
    heading_hits = roots(title) & words
    passages, opening = {}, []
    for i, item in enumerate(blocks):
        block, context = item[:2]
        priority = item[2] if len(item) > 2 else ''
        if len(passages) >= 3000:
            break
        text = _clean(block, 32000)
        while text:
            end = len(text)
            if end > 530:
                end = text.rfind('. ', 240, 529) + 1 or text.rfind(' ', 280, 530)
                if end < 0:
                    end = 530
            passage, text = text[:end], text[end:].lstrip()
            body_hits = words & roots(passage)
            context_hits = words & roots(context)
            digits = bool(re.search(r'\d', passage))
            important = bool(priority)
            priority = ''
            if len(passage) < 32 and not ((important or digits or anchored) and len(passage) >= 6):
                continue
            score = sum(min(len(word), 10) for word in body_hits)
            score += 4 * len(context_hits - body_hits) + 2 * len(body_hits - heading_hits)
            score += 9 / (1 + i * .12) + min(3, len(passage) / 80)
            score += 3 * bool(digits and (context_hits or body_hits or anchored))
            if (context_hits or body_hits or anchored) and re.search(
                    r'(?i)\b(?:if|unless|must|required|only when|otherwise)\b', passage):
                score += 9 + 7 * bool(context and len(passage) < 225)
            if re.search(r'(?i)\b(?:retrieved from|archived from|doi :|isbn |all rights reserved|'
                         r'accept all cookies|privacy preferences|log in to continue)\b', passage):
                score -= 35
            label = context if (mime == 'application/pdf' or context_hits or anchored or len(passage) < 90) else ''
            if important and not opening and heading_hits and not (body_hits & heading_hits) and not anchored:
                label = _clean(title, 145)
            if label and not roots(label) <= roots(passage):
                passage = label + ' — ' + passage
            passages.setdefault(passage, score)
            if important and score >= 0 and passage not in opening and sum(map(len, opening)) + len(passage) <= 970:
                opening.append(passage)
    best, used = [], set()
    size = 0
    for passage in opening + sorted(passages, key=passages.get, reverse=True):
        if passage in best:
            continue
        if size + len(passage) > 2580 or passages[passage] < 0:
            continue
        tokens = roots(passage)
        if passage not in opening and len(tokens) >= 6 and len(tokens - used) < max(2, len(tokens) * .12):
            continue
        best.append(passage)
        used.update(tokens)
        size += len(passage)
        if len(best) >= 7:
            break
    if not best:
        return None
    row = {'url': url, 'title': _clean(title, 180), 'text': '\n\n'.join(best), 'kind': 'page'}
    published.discard(None)
    if len(published) == 1:
        row['published'] = published.pop()
    return row


def fetch_page(url, query='', timeout=8, *, references=None, cancel=None, allow_url=None):
    """Return bounded plain-text passages, or None on rejection, cancellation or timeout."""
    if (not _public_url(url) or not isinstance(query, str) or type(timeout) not in (int, float)
            or not 0 < timeout <= 30 or not _SLOTS.acquire(blocking=False)):
        return None
    deadline = time.monotonic() + timeout
    state = {}

    def read():
        try:
            current, seen = url, set()
            for _ in range(4):
                if current in seen or not _public_url(current) or (allow_url and not allow_url(current)):
                    return
                seen.add(current)
                _left(deadline)
                if cancel and cancel():
                    return
                try:
                    value, document = _get(current, deadline, state)
                except ConnectionResetError:
                    if state.get('retried') or _left(deadline) < .7 or (cancel and cancel()):
                        return
                    state['retried'] = True
                    time.sleep(.15)
                    if cancel and cancel():
                        return
                    value, document = _get(current, deadline, state)
                if document is not None:
                    _left(deadline)
                    if not cancel or not cancel():
                        if value == 'application/pdf':
                            document = _pdf_text(document, deadline)
                            _left(deadline)
                        state['result'] = _extract(current, value, document, query, references)
                    return
                current = value
        except (OSError, ValueError, UnicodeError, HTTPException, RuntimeError, ImportError, AssertionError, zlib.error):
            pass
        finally:
            _SLOTS.release()

    # Socket timeouts alone do not bound DNS lookups or a slow stream of headers.
    worker = threading.Thread(target=read, daemon=True)
    worker.start()
    while worker.is_alive() and (not cancel or not cancel()) and time.monotonic() < deadline:
        worker.join(min(.1 if cancel else timeout, max(0, deadline - time.monotonic())))
    if worker.is_alive():
        if (sock := state.get('sock')) is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        return None
    return state.get('result')
