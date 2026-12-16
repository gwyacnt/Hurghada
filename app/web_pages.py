"""Read a public HTTPS page on explicit request. Query terms never enter the transport."""
from contextlib import suppress
from http.client import HTTPException, HTTPResponse
import ipaddress
import re
import socket
import ssl
import threading
import time
import zlib
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from evidence import _clean, _public_url


_LIMIT = 4_000_000
_SLOTS = threading.BoundedSemaphore(6)
_TYPES = ('text/html', 'application/xhtml+xml', 'text/plain')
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
                    charset = page.headers.get_content_charset()
                    encoding = 'cp1252' if charset in ('iso-8859-1', 'windows-1252') else 'utf-8-sig'
                    return mime, data.decode(encoding, 'replace')
    raise OSError('Page unavailable')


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


def _extract(url, mime, document, query, references=None):
    title = urlsplit(url).hostname
    anchored = False
    if mime == 'text/plain':
        blocks = ((line, '') for line in document.splitlines())
    else:
        if document.count('<') > 90_000:
            return None
        soup = BeautifulSoup(document, 'html.parser')
        for node in soup.select('footer, script, style, form, noscript, template, '
                                'svg, iframe, canvas, [hidden], [aria-hidden=true]'):
            node.decompose()
        if references is not None:
            references.extend(_references(soup, url, query))
        for node in soup.select('nav, aside'):
            node.decompose()
        heading = soup.title or soup.find('h1')
        if heading:
            title = heading.get_text(' ', strip=True) or title
        main = soup.find('main') or soup.find('article') or soup.find(role='main') or soup.body or soup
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
            if anchor.name == 'dt':
                main = anchor.find_next_sibling('dd') or anchor.parent
            elif anchor.name in ('section', 'article', 'div'):
                main = anchor
            elif anchor.parent.name == 'section':
                main = anchor.parent

        def visible():
            nodes = main.find_all(['p', 'li', 'pre', 'dd', 'tr', 'blockquote', 'h2', 'h3', 'h4'], limit=2500)
            heading = ''
            for node in nodes or [main]:
                if node.name in ('h2', 'h3', 'h4'):
                    heading = _clean(node.get_text(' ', strip=True), 110)
                    continue
                if node.name not in ('p', 'pre') and node.find(['p', 'pre', 'li', 'tr']):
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
                    yield node.get_text(' | ', strip=True), context
                else:
                    yield node.get_text(' ', strip=True), context
        blocks = visible()
    def roots(value):
        return {word[:-1] if len(word) > 4 and word.endswith('s') and not word.endswith('ss') else word
                for word in _WORD.findall(value.casefold()) if word not in _STOP}
    words = roots(query[:600])
    heading_hits = roots(title) & words
    passages = {}
    for i, (block, context) in enumerate(blocks):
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
            if len(passage) < 32 and not ((digits or anchored) and len(passage) >= 6):
                continue
            score = sum(min(len(word), 10) for word in body_hits)
            score += 4 * len(context_hits - body_hits) + 2 * len(body_hits - heading_hits)
            score += 9 / (1 + i * .12) + min(3, len(passage) / 80)
            score += 3 * bool(digits and (context_hits or body_hits or anchored))
            if re.search(r'(?i)\b(?:retrieved from|archived from|doi :|isbn |all rights reserved|'
                         r'accept all cookies|privacy preferences|log in to continue)\b', passage):
                score -= 35
            if context and (context_hits or anchored or len(passage) < 90) and not roots(context) <= roots(passage):
                passage = context + ' — ' + passage
            passages.setdefault(passage, score)
    best, used = [], set()
    size = 0
    for passage in sorted(passages, key=passages.get, reverse=True):
        if size + len(passage) > 2580 or passages[passage] < 0:
            continue
        tokens = roots(passage)
        if len(tokens) >= 6 and len(tokens - used) < max(2, len(tokens) * .12):
            continue
        best.append(passage)
        used.update(tokens)
        size += len(passage)
        if len(best) >= 7:
            break
    if not best:
        return None
    return {'url': url, 'title': _clean(title, 180), 'text': '\n\n'.join(best), 'kind': 'page'}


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
                        state['result'] = _extract(current, value, document, query, references)
                    return
                current = value
        except (OSError, ValueError, UnicodeError, HTTPException, RecursionError, AssertionError, zlib.error):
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
