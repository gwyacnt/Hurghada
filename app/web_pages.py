"""Read a public HTTPS page on explicit request. Query terms never enter the transport."""
from contextlib import suppress
from http.client import HTTPException, HTTPResponse
import ipaddress
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup
from evidence import _clean, _public_url


_LIMIT = 1_500_000
_SLOTS = threading.BoundedSemaphore(6)
_TYPES = ('text/html', 'application/xhtml+xml', 'text/plain')
_WORD = re.compile(r'[^\W_]{2,}')
_STOP = set('the an and or to of for in is as with on by at what why when how does do are it this that from'.split())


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


def _get(url, deadline, state):
    parts = urlsplit(url)
    safe = "/%:@!$&'()*+,;=-._~"
    target = quote(parts.path or '/', safe=safe)
    if parts.query:
        target += '?' + quote(parts.query, safe=safe + '?')
    request = (f'GET {target} HTTP/1.1\r\nHost: {parts.netloc}\r\n'
               'User-Agent: LocalAI/1.0 (public document reader)\r\n'
               'Accept: text/html, application/xhtml+xml, text/plain\r\n'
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
                    mime = page.getheader('Content-Type', '').split(';')[0].strip().lower()
                    if (page.status != 200 or mime not in _TYPES
                            or page.getheader('Content-Encoding', 'identity').lower() != 'identity'
                            or not 0 <= int(page.getheader('Content-Length', '0')) <= _LIMIT):
                        raise ValueError('Unsupported page')
                    data = page.read(_LIMIT + 1)
                    if len(data) > _LIMIT or (page.length or 0) > 0:
                        raise ValueError('Oversized or incomplete page')
                    charset = page.headers.get_content_charset()
                    encoding = 'cp1252' if charset in ('iso-8859-1', 'windows-1252') else 'utf-8-sig'
                    return mime, data.decode(encoding, 'replace')
    raise OSError('Page unavailable')


def _extract(url, mime, document, query):
    title = urlsplit(url).hostname
    if mime == 'text/plain':
        blocks = document.splitlines()
    else:
        if document.count('<') > 60_000:
            return None
        soup = BeautifulSoup(document, 'html.parser')
        for node in soup.select('nav, aside, footer, script, style, form, noscript, template, '
                                'svg, iframe, canvas, [hidden], [aria-hidden=true]'):
            node.decompose()
        heading = soup.title or soup.find('h1')
        if heading:
            title = heading.get_text(' ', strip=True) or title
        main = soup.find('main') or soup.find('article') or soup.find(role='main') or soup.body or soup
        fragment = unquote(urlsplit(url).fragment)
        anchor = main.find(id=fragment) if fragment else None
        if anchor:
            # Technical manuals often put the link target on the term, not its definition.
            if anchor.name == 'dt':
                main = anchor.parent
            elif anchor.name in ('section', 'article', 'div'):
                main = anchor
            elif anchor.parent.name == 'section':
                main = anchor.parent
        nodes = main.find_all(['p', 'li', 'pre', 'dd', 'tr', 'blockquote'], limit=2500)
        blocks = (node.get_text(' ', strip=True) for node in nodes or [main]
                  if node.name in ('p', 'pre') or not node.find(['p', 'pre'], recursive=False))
    words = set(_WORD.findall(query[:600].casefold())) - _STOP
    passages = {}
    lead = None
    for block in blocks:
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
            version_note = re.search(r'(?i)\b(?:added|introduced|changed|deprecated|new|since)\b.{0,30}\b\d+\.\d+', passage)
            if (len(passage) >= 32 or version_note) and passage not in passages:
                matches = words.intersection(_WORD.findall(passage.casefold()))
                score = sum(min(len(word), 12) for word in matches) + (15 if version_note else 0)
                if matches and len(passage) >= 90 and lead is None:
                    lead = passage
                if words & {'when','date','year','end','ended','version','introduced','release'}:
                    if re.search(r'\b(?:1[5-9]\d{2}|20\d{2}|\d{1,2}\.\d{1,2})\b',passage):
                        score += 12
                        if 'end' in words and re.search(r'(?i)\b(?:end(?:ed|ing|s)?|final|concluded|completion)\b',passage):
                            score += 14
                if any(term in passage.casefold() for term in ('retrieved from','archived from','doi :','isbn ')):
                    score -= 20
                passages[passage] = score
    best = sorted(passages, key=passages.get, reverse=True)[:3]
    if lead and lead not in best:
        best.insert(1, lead)
        best = best[:3]
    if not best:
        return None
    return {'url': url, 'title': _clean(title, 180), 'text': '\n\n'.join(best), 'kind': 'page'}


def fetch_page(url, query='', timeout=8):
    """Return up to three plain-text passages, or None on rejection or timeout."""
    if (not _public_url(url) or not isinstance(query, str) or type(timeout) not in (int, float)
            or not 0 < timeout <= 30 or not _SLOTS.acquire(blocking=False)):
        return None
    deadline = time.monotonic() + timeout
    state = {}

    def read():
        try:
            current, seen = url, set()
            for _ in range(4):
                if current in seen or not _public_url(current):
                    return
                seen.add(current)
                _left(deadline)
                value, document = _get(current, deadline, state)
                if document is not None:
                    _left(deadline)
                    state['result'] = _extract(current, value, document, query)
                    return
                current = value
        except (OSError, ValueError, UnicodeError, HTTPException, RecursionError, AssertionError):
            pass
        finally:
            _SLOTS.release()

    # Socket timeouts alone do not bound DNS lookups or a slow stream of headers.
    worker = threading.Thread(target=read, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        if (sock := state.get('sock')) is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
        return None
    return state.get('result')
