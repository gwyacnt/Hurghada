"""Bounded public page metadata. No search terms, browser state or prompts leave the PC."""
from contextlib import suppress
from base64 import b64encode
from http.client import HTTPException, HTTPSConnection
import json
import math
import re
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit, quote
import zlib

from bs4 import BeautifulSoup
from evidence import _clean, _public_url
from web_pages import _addresses, _left


_HTML = 3_000_000
_IMAGE = 4_000_000
_MIME = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}
_SLOTS = threading.BoundedSemaphore(6)
_IMAGING = threading.BoundedSemaphore(2)


def _url(base, href):
    if not isinstance(href, str) or not href or len(href) > 2048 or any(ord(c) < 33 for c in href):
        return ''
    try:
        dest = urljoin(base, href)
    except ValueError:
        return ''
    return dest if _public_url(dest) else ''


def _request(url, image, deadline, state):
    """Direct verified TLS, pin a checked numeric IP, preserve Host and SNI."""
    parts = urlsplit(url)
    limit = _IMAGE if image else _HTML
    types = _MIME if image else ('text/html', 'application/xhtml+xml')
    safe = "/%:@!$&'()*+,;=-._~"
    target = quote(parts.path or '/', safe=safe)
    if parts.query:
        target += '?' + quote(parts.query, safe=safe + '?')
    for family, ip in _addresses(parts.hostname):
        with socket.socket(family, socket.SOCK_STREAM) as raw:
            raw.settimeout(_left(deadline))
            try:
                raw.connect((ip, 443))
            except OSError:
                continue
            # Assign the live TLS socket before request(). No second DNS resolution.
            context = ssl.create_default_context()
            connection = HTTPSConnection(parts.hostname, context=context)
            connection.auto_open = False
            try:
                raw.settimeout(_left(deadline))
                connection.sock = state['sock'] = context.wrap_socket(
                    raw, server_hostname=parts.hostname)
                connection.sock.settimeout(_left(deadline))
                connection.request('GET', target, headers={
                    'Host': parts.netloc, 'User-Agent': 'LocalAI/1.0 (public document reader)',
                    'Accept': ', '.join(types), 'Accept-Encoding': 'identity', 'Connection': 'close'})
                with connection.getresponse() as response:
                    if response.status in (301, 302, 303, 307, 308):
                        return _url(url, response.getheader('Location')), None
                    mime = response.headers.get_content_type()
                    encoding = response.getheader('Content-Encoding', 'identity').strip().lower()
                    if (response.status != 200 or mime not in types or encoding not in ('identity', 'gzip')
                            or not 0 <= int(response.getheader('Content-Length', '0')) <= limit):
                        raise ValueError('Unsupported response')
                    data = response.read(limit + 1)
                    if len(data) > limit or (response.length or 0) > 0:
                        raise ValueError('Oversized or incomplete response')
                    if encoding == 'gzip':
                        decoder = zlib.decompressobj(zlib.MAX_WBITS + 16)
                        data = decoder.decompress(data, limit + 1)
                        if len(data) > limit or not decoder.eof or decoder.unused_data:
                            raise ValueError('Invalid compressed response')
                    if image:
                        return mime, data
                    charset = response.headers.get_content_charset()
                    codec = 'cp1252' if charset in ('iso-8859-1', 'windows-1252') else 'utf-8-sig'
                    return mime, data.decode(codec, 'replace')
            finally:
                connection.close()
    raise OSError('No public destination available')


_DECODE = b"""
from base64 import b64decode
from PIL import Image, ImageOps
import io, sys
with Image.open(io.BytesIO(b64decode(encoded)), formats=[kind]) as image:
    w, h = image.size
    if min(w, h) < 40 or max(w, h) > 8192 or w*h > 16_000_000 or getattr(image, 'is_animated', False):
        raise ValueError('Unsupported image dimensions')
    image.thumbnail((1800, 1800))
    image = ImageOps.exif_transpose(image)
    if image.has_transparency_data:
        image = image.convert('RGBA')
        clean = Image.new('RGB', image.size, 'white')
        clean.paste(image, mask=image.getchannel('A'))
    else:
        clean = image.convert('RGB')
    clean.info.clear()
    clean.save(sys.stdout.buffer, 'JPEG', quality=90)
"""


def _jpeg(mime, data, deadline):
    # Keep untrusted raster decoders in the same no-network sandbox as OCR. Only
    # the fixed format allowlist and a base64 bytes literal enter the worker.
    from localtools import _sandbox
    variables = b'kind = %r\nencoded = %r\n' % (_MIME[mime], b64encode(data))
    return _sandbox('python', stdin=variables + _DECODE, timeout=_left(deadline), max_output=_IMAGE)


def _read(url, timeout, *, image=False, ocr=False, page_query=None):
    if (type(timeout) not in (int, float) or not 0 < timeout <= 30 or not _public_url(url)
            or not _SLOTS.acquire(blocking=False)):
        return None
    deadline = time.monotonic() + timeout
    state = {}

    def run():
        try:
            current, seen = url, set()
            for _ in range(4):
                if current in seen or not _public_url(current):
                    return
                seen.add(current)
                _left(deadline)
                mime, payload = _request(current, image, deadline, state)
                if payload is None:
                    current = mime
                    continue
                _left(deadline)
                if image:
                    if not _IMAGING.acquire(timeout=_left(deadline)):
                        return
                    try:
                        payload = _jpeg(mime, payload, deadline)
                        if ocr:
                            from localtools import _sandbox
                            result = _sandbox('ocr', stdin=payload, args=('--psm', '11'),
                                              timeout=_left(deadline), max_output=32_768)
                            # Sparse text mode locates labels in photos. Drop isolated noise.
                            lines = result.decode('utf-8', 'replace').splitlines()
                            payload = _clean(' '.join(t for t in lines if re.search(r'\w{3}', t)), 900)
                    finally:
                        _IMAGING.release()
                if page_query is not None:
                    state['result'] = parse_page(current, payload, page_query)
                elif payload:
                    state['result'] = (current, payload)
                return
        except (OSError, ValueError, UnicodeError, HTTPException, ImportError, zlib.error, RuntimeError,
                SyntaxError, IndexError, TypeError, OverflowError):
            pass
        finally:
            _SLOTS.release()

    # DNS, slow headers and optional OCR all share one caller-visible deadline.
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        with suppress(OSError, KeyError):
            state['sock'].shutdown(socket.SHUT_RDWR)
        return None
    return state.get('result')


def fetch_html(url, timeout=8):
    """Return (final public HTTPS URL, decoded HTML), or None. Never executes scripts."""
    return _read(url, timeout)


def fetch_image(url, timeout=5):
    """Return (final public HTTPS URL, bounded, metadata-free JPEG bytes), or None."""
    return _read(url, timeout, image=True)


def ocr_image(url, timeout=8):
    """Return local OCR as unverified, separately attributed text, never as verified data."""
    result = _read(url, timeout, image=True, ocr=True)
    return {'url': result[0], 'text': result[1]} if result else None


def _str(value, length=160):
    if isinstance(value, dict):
        value = value.get('name') or value.get('value') or value.get('@id')
    if type(value) is float and not math.isfinite(value):
        return ''
    return _clean(str(value) if type(value) in (float, int) else value, length)


def _many(value):
    return value if isinstance(value, list) else [value]


# Restrict structured data to public descriptive fields. In particular do not
# ingest raw JSON-LD, scripts, contact details, account identifiers or links.
_FIELDS = frozenset("""
    @type name headline alternativeHeadline version datePublished dateCreated dateModified
    author creator publisher inLanguage temporalCoverage spatialCoverage startDate endDate
    location duration measurementTechnique variableMeasured value minValue maxValue
    valueReference unitText unitCode additionalProperty model brand sku mpn gtin
    offers price priceCurrency lowPrice highPrice offerCount priceSpecification
    priceType billingDuration referenceQuantity validFrom validThrough priceValidUntil
    itemCondition availability shippingDetails shippingRate shippingDestination
    addressCountry currency
""".split())
_CONTACT = re.compile(r'(?i)https?://\S+|\S+@\S+|(?:\+\d{1,3}|0\d)[\d ()-]{7,16}\d\b')


def _plain(value, limit=160):
    value = _str(value, limit * 2)
    if '<' in value:
        value = BeautifulSoup(value, 'html.parser').get_text(' ', strip=True)
    return _clean(_CONTACT.sub(' ', value), limit)


def _article(entity):
    return any(isinstance(kind, str) and re.fullmatch(
        r'(?:https?://schema\.org/)?(?:[A-Za-z]*Article|BlogPosting|LiveBlogPosting|Report)', kind)
        for kind in _many(entity.get('@type'))[:12])


def _page_ids(soup, url):
    """Compare local document identifiers only. Never fetch a canonical or schema URL."""
    def key(value):
        if not isinstance(value, str) or not value.strip() or len(value) > 2048:
            return None
        try:
            part = urlsplit(urljoin(url, value.strip()))
            if (part.scheme not in ('http', 'https') or not part.hostname or part.username is not None
                    or part.port not in (None, 80, 443)):
                return None
            return (part.hostname.removeprefix('www.'), part.path.rstrip('/'), part.query)
        except ValueError:
            return None

    page = key(url)
    identities = {page}
    canonical = soup.find('link', rel='canonical', href=True)
    alias = key(canonical['href']) if canonical else None
    if page and alias and alias[0] == page[0]:
        identities.add(alias)

    def matches(value):
        if isinstance(value, dict):
            value = value.get('url') or value.get('@id')
        target = key(value)
        return bool(target and target in identities)
    return matches


def _schema(soup, url):
    """Use one unambiguous main entity. Resolve references within the page only."""
    nodes = []
    for tag in soup.find_all('script', type=re.compile(r'^application/ld\+json\b', re.I), limit=50):
        if tag.find_parent(['aside', 'nav', 'footer', 'template', 'blockquote']):
            continue
        raw = tag.string or ''
        if len(raw) > 800_000:
            continue
        try:
            for obj in _many(json.loads(raw))[:100]:
                if isinstance(obj, dict):
                    nodes.append(obj)
                    nodes.extend(n for n in _many(obj.get('@graph'))[:100] if isinstance(n, dict))
                if len(nodes) > 500:
                    break
        except (ValueError, RecursionError):
            continue
        if len(nodes) > 500:
            break
    refs = {}
    for node in nodes:
        key = node.get('@id')
        if isinstance(key, str) and len(node) > 1:
            # Never resolve an ambiguous identifier by trusting script order.
            refs[key] = {} if key in refs else node

    def resolve(x):
        if isinstance(x, dict) and set(x) == {'@id'} and isinstance(x['@id'], str):
            return refs.get(x['@id'], {})
        return x

    main = [resolve(x) for n in nodes for x in _many(n.get('mainEntity'))[:8] if isinstance(x, dict)]
    if not main:
        main = [n for n in nodes if n.get('mainEntityOfPage')]
    if not main:
        referenced = {ref['@id'] for node in nodes for key, value in node.items()
                      if key in _FIELDS or key in ('image', 'primaryImageOfPage')
                      for ref in _many(value)[:12]
                      if isinstance(ref, dict) and isinstance(ref.get('@id'), str)
                      and ref['@id'] != node.get('@id')}
        main = [n for n in nodes if n.get('@type') and
                (not isinstance(n.get('@id'), str) or n['@id'] not in referenced)]
    # Templates sometimes embed another article's dates, author, and headline.
    # A sole Article object is not proof that it describes the fetched URL.
    matches = _page_ids(soup, url)
    candidates = []
    for node in main:
        if not _article(node):
            continue
        locations = [v for k in ('mainEntityOfPage', 'url') for v in _many(node.get(k))[:8]
                     if isinstance(v, str) or isinstance(v, dict) and ('url' in v or '@id' in v)]
        if locations and all(matches(v) for v in locations):
            candidates.append(node)
        elif not locations and len(main) == 1:
            candidates.append(node)
    entity = candidates[0] if len(candidates) == 1 else {}
    if len(main) == 1 and not _article(main[0]):
        entity = main[0]
    return entity, resolve


def _microdata(soup):
    """Read explicitly scoped schema.org microdata, excluding unrelated siblings."""
    def typename(node):
        for value in (node.get('itemtype') or '').split():
            match = re.fullmatch(r'https?://schema\.org/([A-Za-z]+)/*', value)
            if match:
                return match[1]
        return ''

    def entity(scope, depth=0):
        result = {'@type': typename(scope)}
        if depth > 4:
            return result
        for elem in scope.find_all(attrs={'itemprop': True}, limit=250):
            if elem.find_parent(attrs={'itemscope': True}) is not scope:
                continue
            if elem.has_attr('itemscope'):
                value = entity(elem, depth + 1)
            else:
                value = _str(elem.get('content') or elem.get('href') or elem.get('src') or
                             elem.get('value') or elem.get('datetime') or elem.get_text(' ', strip=True), 2048)
            for key in elem['itemprop'].split()[:8]:
                if not key.startswith('@') and len(key) <= 64:
                    if key not in result:
                        result[key] = value
                    else:
                        result[key] = (_many(result[key]) + [value])[:12]
        return result

    scopes = [s for s in soup.find_all(attrs={'itemscope': True, 'itemtype': True}, limit=300)
              if typename(s) and not s.find_parent(attrs={'itemscope': True})]
    if len(scopes) != 1:
        return {}
    root = entity(scopes[0])
    return root['mainEntity'] if isinstance(root.get('mainEntity'), dict) else root


def _metadata(entity, resolve):
    """Keep nested numbers together with their source labels, units and qualifiers."""
    remaining = 120

    def walk(value, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 5:
            return None
        value = resolve(value)
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                if key in _FIELDS:
                    part = walk(child, depth + 1)
                    if part is not None:
                        result[key] = part
                if remaining < 0:
                    break
            return result or None
        if isinstance(value, list):
            items = [walk(item, depth + 1) for item in value[:5]]
            return [item for item in items if item is not None] or None
        text = _str(value, 160)
        if re.fullmatch(r'https?://schema\.org/[A-Za-z0-9_-]+/?', text):
            text = text.rstrip('/').rsplit('/', 1)[-1]
        return _plain(text) or None

    return walk(entity, 0) or {}


def _description(value, query):
    value = _plain(value, 5000)
    if len(value) <= 850:
        return value
    words = set(re.findall(r'\w{3,}', query[:400].casefold()))
    chunks = [value[i:i+280] for i in range(0, len(value), 280)]
    score = lambda i: len(words.intersection(re.findall(r'\w{3,}', chunks[i].casefold())))
    best = sorted(range(len(chunks)), key=score, reverse=True)[:3]
    return ' … '.join(chunks[i] for i in sorted(best))


def _parse(url, html, query):
    soup = BeautifulSoup(html, 'html.parser')
    for tag in soup.select('nav, footer, style, noscript, template, iframe, svg, [hidden], [aria-hidden=true], del, s, strike'):
        tag.decompose()
    entity, resolve = _schema(soup, url)
    for tag in soup.find_all('script'):
        tag.decompose()
    if not entity:
        entity = _microdata(soup)
        resolve = lambda value: value
    tags = {}
    for tag in soup.find_all('meta', limit=400):
        key = _str(tag.get('property') or tag.get('name')).casefold()
        if key and tag.get('content'):
            tags.setdefault(key, tag['content'])
    if tags.get('og:url') and not _page_ids(soup, url)(tags['og:url']):
        tags = {key: value for key, value in tags.items() if not key.startswith('og:')}
    heading = soup.find('h1') or soup.title
    title = (_plain(entity.get('headline') or entity.get('name')) or _plain(tags.get('og:title'))
             or (_plain(heading.get_text(' ', strip=True), 180) if heading else ''))
    if not title:
        return None

    metadata = _metadata(entity, resolve)
    # Open Graph extension fields are qualified by the declared object type.
    ns = _str(tags.get('og:type'), 30).split('.')[0].casefold()
    extensions = {key.lower() for key in _FIELDS} | {
        'modifiedtime', 'publishedtime', 'expirationtime', 'section', 'tag', 'amount'}
    if re.fullmatch('[a-z]{2,24}', ns):
        for key, value in tags.items():
            if (key.startswith(ns + ':') and re.fullmatch('[a-z:_-]{3,72}', key)
                    and all(part.replace('_', '') in extensions for part in key.split(':')[1:])
                    and _plain(value) and len(metadata) < 32):
                metadata[key] = _plain(value)
    context = _description(entity.get('description') or entity.get('abstract') or
                           tags.get('og:description') or tags.get('description'), query)
    images = []
    links = (_many(entity.get('primaryImageOfPage'))[:8] + _many(entity.get('image'))[:8] +
             [tags.get('og:image:secure_url'), tags.get('og:image'), tags.get('twitter:image')])
    links.extend(img.get('src') for img in soup.select('main figure img[src], article figure img[src]', limit=8))
    for item in links:
        item = resolve(item)
        if isinstance(item, dict):
            item = item.get('contentUrl') or item.get('url')
        link = _url(url, item)
        if link and link not in images:
            images.append(link)
        if len(images) == 8:
            break

    if not (metadata or context or images):
        return None
    data = {'url': url, 'title': title, 'kind': 'page', 'metadata': metadata, 'context': context,
            'images': images, 'image_evidence': []}
    data['text'] = _summary(data)
    return data


def _summary(data):
    fields = []
    for key, value in data['metadata'].items():
        if key in ('@type', 'name', 'headline'):
            continue
        raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'))
        # Omit an oversized subtree instead of splitting amounts from conditions.
        if len(raw) < 680 and sum(map(len, fields)) + len(raw) + len(key) < 900:
            fields.append(key + '=' + raw)
    fields.extend('Image OCR (unverified) ' + image['text'][:320] for image in data['image_evidence'])
    if data['context']:
        fields.append(data['context'])
    return _clean(' | '.join(fields), 1600)


def parse_page(url, html, query=''):
    """Extract public page metadata and image references without performing I/O."""
    if (not _public_url(url) or not isinstance(query, str) or not isinstance(html, str)
            or not html or len(html) > _HTML or html.count('<') > 60_000):
        return None
    try:
        return _parse(url, html, query)
    except (ValueError, RecursionError, AssertionError, UnicodeError, TypeError, IndexError):
        return None


def fetch_page(url, query='', timeout=8, *, ocr=False):
    """Read one public document, optionally inspecting up to two declared images."""
    if not isinstance(query, str) or type(timeout) not in (int, float) or not 0 < timeout <= 30:
        return None
    deadline = time.monotonic() + timeout
    page = _read(url, timeout, page_query=query)
    if page and ocr:
        for link in page['images'][:2]:
            remaining = deadline - time.monotonic()
            if remaining < .25:
                break
            image = ocr_image(link, min(5, remaining))
            if image:
                page['image_evidence'].append(image)
        page['text'] = _summary(page)
    return page
