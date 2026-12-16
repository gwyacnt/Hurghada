"""Bounded public listing snapshots. No search terms, browser state or prompts leave the PC."""
from contextlib import suppress
from base64 import b64encode
from http.client import HTTPException, HTTPSConnection
import json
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


def _read(url, timeout, *, image=False, ocr=False, listing_query=None):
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
                if listing_query is not None:
                    state['result'] = parse_listing(current, payload, listing_query)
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
    """Return local OCR as unverified, separately attributed text, never as product facts."""
    result = _read(url, timeout, image=True, ocr=True)
    return {'url': result[0], 'text': result[1]} if result else None


def _str(value, length=160):
    if isinstance(value, dict):
        value = value.get('name') or value.get('value') or value.get('@id')
    return _clean(str(value) if type(value) in (float, int) else value, length)


def _many(value):
    return value if isinstance(value, list) else [value]


def _type(obj, kind):
    return isinstance(obj, dict) and any(_str(x).rsplit('/', 1)[-1] == kind
                                         for x in _many(obj.get('@type')))


def _schema(soup):
    """Only top-level schema entities and local @id references. Never dereference a context."""
    nodes = []
    for tag in soup.find_all('script', type=re.compile(r'^application/ld\+json\b', re.I), limit=50):
        raw = tag.string or ''
        if len(raw) > 800_000:
            continue
        try:
            for obj in _many(json.loads(raw))[:100]:
                if isinstance(obj, dict):
                    nodes.append(obj)
                    nodes.extend(n for n in _many(obj.get('@graph'))[:100] if isinstance(n, dict))
        except (ValueError, RecursionError):
            continue
        if len(nodes) > 500:
            break
    refs = {n['@id']: n for n in nodes if isinstance(n.get('@id'), str)}

    def resolve(x):
        if not isinstance(x, dict):
            return {}
        return refs.get(_str(x.get('@id'), 2048), x) if set(x) == {'@id'} else x

    products = [n for n in nodes if _type(n, 'Product')]
    main = [resolve(n.get('mainEntity')) for n in nodes if _type(n, 'WebPage') or _type(n, 'ItemPage')]
    primary = next((p for p in main if _type(p, 'Product')), None)
    offers = [n for n in nodes if _type(n, 'Offer') or _type(n, 'AggregateOffer')]
    if not primary and len(products) > 1:
        return None, [], []
    product = primary or (products[0] if products else {})
    if product:
        offers = [resolve(x) for x in _many(product.get('offers'))[:12] if isinstance(x, dict)]
    elif len(offers) == 1:
        product = resolve(offers[0].get('itemOffered'))
    elif len(offers) > 1:
        return None, [], []
    images = [resolve(x) or x for x in _many(product.get('image'))[:12]]
    images.extend(n for n in nodes if _type(n, 'ImageObject') and n.get('representativeOfPage') is True)
    return product, offers, images


_CURRENCIES = {'€': 'EUR', '£': 'GBP'}
_MONEY = re.compile(r'(?<!\w)(?:EUR|USD|GBP|CHF|CAD|AUD)(?!\w)|[€£$]', re.I)
_NUM = re.compile(r"(?<![\d.,])(?:\d{1,3}(?:[. ,'’]\d{3})+|\d+)(?:[.,](?:\d{1,2}|[-–]))?(?!\d)")


def _currency(value):
    value = _str(value, 12).upper()
    return _CURRENCIES.get(value, value if re.fullmatch('[A-Z]{3}', value) else '')


def _price(value):
    """Parse a single amount. Reject ranges, installment plans and unrelated numbers."""
    raw = _str(value, 90)
    if not raw or len(raw) >= 90 or re.search(r'(?i)month|monat|maand|/mo\b|vanaf|\bfrom\b|\bab\b', raw):
        return None
    numbers = _NUM.findall(raw)
    if (len(numbers) != 1 or re.search(r'[-−]\s*\d', raw)
            or not re.fullmatch(r'(?i)[\s,.:–-]*(?:VB|VHB|incl\.? BTW|inc\.? BTW|incl\.? VAT|'
                                r'vraagprijs|negotiable|festpreis)?[\s,.:–-]*',
                                _MONEY.sub('', raw.replace(numbers[0], '', 1)).strip())):
        return None
    number = re.sub(r"[ '’]", '', numbers[0]).rstrip('-–')
    if re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+', number):
        number = re.sub('[.,]', '', number)
    elif '.' in number and ',' in number:
        number = number.replace('.' if number.rfind(',') > number.rfind('.') else ',', '')
    try:
        price = float(number.replace(',', '.'))
    except ValueError:
        return None
    return price if 0 < price < 1_000_000_000 else None


def _stock(value):
    text = _str(value, 300).casefold().rsplit('schema.org/', 1)[-1]
    for status, pattern in (
            ('out_of_stock', r'outofstock|out of stock|sold[ -]?out|unavailable|not (?:available|in stock)|'
             r'nicht (?:mehr )?(?:verfügbar|lieferbar|auf lager)|ausverkauft|vergriffen|discontinued|'
             r'uitverkocht|niet (?:meer )?(?:beschikbaar|leverbaar|op voorraad)|geen voorraad'),
            ('sold', r'sold|verkocht|verkauft'),
            ('preorder', r'pre[ -]?order|presale|vorbestellbar|voorbestellen'),
            ('backorder', r'back[ -]?order|nabestelling'),
            ('in_stock', r'instock|in stock|op voorraad|auf lager|sofort lieferbar|limitedavailability')):
        if re.search(r'\b(?:' + pattern + r')\b', text):
            return status
    return 'unknown'


def _condition(value):
    text = _str(value).casefold()
    for status, pattern in (
            ('damaged', r'damaged(?:condition)?|defect|defekt|beschädigt|beschadigd|voor onderdelen'),
            ('refurbished', r'refurbished(?:condition)?|generalüberholt|gereviseerd'),
            ('used', r'used(?:condition)?|second[ -]?hand|like new|zo goed als nieuw|tweedehands|'
             r'gebruikt|gebraucht|wie neu|sehr gut|gut|akzeptabel|neuwertig'),
            ('new', r'new(?:condition)?|nieuw|neu|ungeöffnet|ongebruikt')):
        if re.search(r'\b(?:' + pattern + r')\b', text):
            return status
    return 'unknown'


def _shipping(offer):
    entries = []
    for item in _many(offer.get('shippingDetails'))[:4]:
        if not isinstance(item, dict):
            continue
        rate = item.get('shippingRate')
        if not isinstance(rate, dict):
            continue
        value, currency = _str(rate.get('value')), _currency(rate.get('currency') or offer.get('priceCurrency'))
        if not currency or not re.fullmatch(r'\d{1,8}(?:[.,]\d{1,2})?', value):
            continue
        dest = item.get('shippingDestination')
        country = _str(dest.get('addressCountry'), 50) if isinstance(dest, dict) else ''
        entries.append(f'{currency} {value}' + (f' ({country})' if country else ''))
    return ' / '.join(entries)


def _offer(url, data):
    spec = data.get('priceSpecification')
    if not isinstance(spec, dict) or 'strikethrough' in _str(spec.get('priceType')).lower():
        spec = {}
    amount = data.get('price', spec.get('price'))
    return {'url': _url(url, data.get('url')) or url, 'price': _price(amount),
            'currency': _currency(data.get('priceCurrency') or spec.get('priceCurrency')),
            'low_price': _price(data.get('lowPrice')), 'high_price': _price(data.get('highPrice')),
            'stock': _stock(data.get('availability')), 'condition': _condition(data.get('itemCondition')),
            'shipping': _shipping(data), 'valid_until': _str(data.get('priceValidUntil'), 40)}


_WALL = re.compile(r'(?i)just a moment|captcha|access denied|robot check|consent required|'
                   r'privacy (?:gate|instellingen)|verify (?:that )?you are human|toegang geweigerd')
_CLOSED = re.compile(r'(?i)\b(?:advertentie (?:is )?(?:verwijderd|verlopen|niet meer beschikbaar)|'
                     r'anzeige (?:wurde )?(?:gelöscht|deaktiviert|ist nicht mehr verfügbar)|'
                     r'listing (?:has )?(?:expired|ended|been removed)|ad (?:has been )?removed)\b')
_CONTACT = re.compile(r'(?i)https?://\S+|\S+@\S+|(?:\+\d{1,3}|0\d)[\d ()-]{7,16}\d\b')


def _text(tag, length=180):
    if not tag:
        return ''
    return _str(tag.get('content') or tag.get('href') or tag.get_text(' ', strip=True), length)


def _description(value, query):
    # Keep consequential passages, especially prices embedded in a bundle description.
    value = _CONTACT.sub(' ', _str(value, 5000))
    words = set(re.findall(r'\w{3,}', query[:400].casefold()))
    parts = re.split(r'(?<=[.!?])\s+', value)
    if len(value) <= 850:
        return value
    score = lambda part: (int(bool(_MONEY.search(part))) * 3 +
                          len(words.intersection(re.findall(r'\w{3,}', part.casefold()))))
    chunks = [p[i:i+350] for p in parts for i in range(0, len(p), 350)]
    best = sorted(range(len(chunks)), key=lambda i: score(chunks[i]), reverse=True)[:3]
    return ' … '.join(chunks[i] for i in sorted(best))[:850]


def _parse(url, html, query):
    soup = BeautifulSoup(html, 'html.parser')
    product, schemas, images = _schema(soup)
    if product is None:
        return None
    for tag in soup.select('nav, footer, aside:not(#seller-sidebar-root), script, style, noscript, template, iframe, svg, '
                           '[hidden], [aria-hidden=true], del, s, strike'):
        tag.decompose()
    meta = {}
    for tag in soup.find_all('meta', limit=400):
        key = _str(tag.get('property') or tag.get('name')).casefold()
        if key and tag.get('content'):
            meta.setdefault(key, tag['content'])
    heading = _text(soup.find('h1'), 220)
    title = heading or _str(product.get('name')) or _str(meta.get('og:title')) or _text(soup.title)
    if not title or _WALL.search(title + ' ' + _text(soup.title)):
        return None
    root = soup.find('main') or soup.body or soup
    # Avoid prices/stock of recommendations and other result cards.
    for tag in root.select('.recommendations, .related-products, .aditem, [id*="recommendation"], '
                           '[class*="related-products"], [class*="Recommendations-module"]'):
        tag.decompose()
    if not product and not schemas and len(root.select('[itemtype$="/Product"]', limit=2)) > 1:
        return None
    data = {'url': url, 'title': title, 'kind': 'page', 'price': None, 'currency': '',
            'stock': 'unknown', 'condition': 'unknown', 'shipping': '', 'price_note': '',
            'model': '', 'sku': '', 'brand': '', 'gtin': '', 'images': [], 'image_evidence': [],
            'offers': [_offer(url, row) for row in schemas if row], 'provenance': {}}

    def put(key, value, source):
        if value and value != 'unknown' and data.get(key) in ('', None, 'unknown'):
            data[key] = value
            data['provenance'][key] = source

    def prop(name):
        return _text(soup.find(itemprop=name))

    def select(selector, length=180):
        return _text(root.select_one(selector), length)

    for key, names in {'model': ['mpn', 'model'], 'brand': ['brand'], 'sku': ['sku'],
                       'gtin': ['gtin', 'gtin13', 'gtin14', 'gtin12', 'gtin8']}.items():
        for name in names:
            put(key, _str(product.get(name), 110), 'JSON-LD Product.' + name)
        for name in names:
            put(key, prop(name), 'itemprop=' + name)
    if len(data['offers']) == 1:
        for key in ('price', 'currency', 'stock', 'condition', 'shipping', 'valid_until'):
            put(key, data['offers'][0][key], 'JSON-LD Offer.' + key)
        offer = data['offers'][0]
        if offer['low_price'] and not offer['price']:
            data['price_note'] = f'From {offer["currency"]} {offer["low_price"]:g} (aggregate offer)'
    elif len(data['offers']) > 1:
        data['price_note'] = 'Multiple offers. See individual prices and availability.'
    put('condition', _condition(product.get('itemCondition')), 'JSON-LD Product.itemCondition')
    put('condition', _condition(prop('itemCondition') or meta.get('product:condition')), 'Product metadata')
    put('currency', _currency(prop('priceCurrency') or prop('currency') or meta.get('product:price:currency')
                               or meta.get('og:price:currency')), 'Product metadata')
    if not data['price_note']:
        put('price', _price(prop('price') or meta.get('product:price:amount')
                            or meta.get('og:price:amount')), 'Product metadata')
        put('stock', _stock(prop('availability') or meta.get('product:availability')), 'Product metadata')
    visible = select('#viewad-price, .ListingHeader-module-price, .product-price, .price-current, '
                     '.current-price, #priceblock_ourprice, .final-price .price, #tle-details-price-section .price', 135)
    if not visible and (product or meta.get('og:type') == 'product') and len(root.select('.price', limit=2)) == 1:
        visible = select('.price', 135)
    if visible:
        data['visible_price'] = visible
        currency = _MONEY.search(visible)
        amount = _price(visible) if currency else None
        if amount and not data['price_note']:
            if data['price'] and abs(data['price'] - amount) > .005:
                data['price_note'] = 'Conflicting amounts on page. Visible price: ' + visible
                data['price'] = None
                data['provenance'].pop('price', None)
            else:
                put('price', amount, 'Visible item price')
                put('currency', _currency(currency[0]), 'Visible item price')
        elif not data['price'] and not data['price_note']:
            data['price_note'] = visible
    availability = select('.availability-text, .product-availability, .stock-status, .stock, '
                          '#availability, #viewad-status, .ListingHeader-module-status, .sold-out')
    if availability:
        data['availability_text'] = availability
        status = _stock(availability)
        if status in ('sold', 'out_of_stock'):
            data['stock'] = 'unknown'
        if len(data['offers']) <= 1:
            put('stock', status, 'Visible availability')
    if _CLOSED.search(title + ' ' + select('.alert, .warning, #viewad-inactive-message, [role=alert]')):
        data['stock'] = 'out_of_stock'
        data['provenance']['stock'] = 'Listing closed notice'
    shipping = select('#shipping-price, #viewad-shipping, .boxedarticle--details--shipping, '
                      '.ShippingInformation-module-shipping, .shipping-costs, .shipping, '
                      '.product-shipping, .shipping-price, [itemprop="shippingDetails"]', 280)
    if not shipping:
        snippet = root.find(string=re.compile(r'(?i)^\s*(?:gratis (?:standaard )?verzending|versandkostenfrei|'
                                              r'nur abholung|ophalen of verzenden|free shipping)\b.{0,75}$'))
        shipping = _str(snippet)
    if shipping and data['shipping'] and shipping != data['shipping']:
        data['shipping'] = shipping + ' | ' + data['shipping']
        data['provenance']['shipping'] = 'Visible shipping terms and JSON-LD Offer.shippingDetails'
    else:
        put('shipping', shipping, 'Visible shipping terms')
    for row in root.select('tr, .addetailslist--detail, .Attributes-module-item, dt', limit=200):
        line = _text(row, 180)
        if row.name == 'dt':
            line += ' ' + _text(row.find_next_sibling('dd'), 110)
        match = re.fullmatch(r'(?i)(conditie|zustand|condition|mpn|fabrikantcode|herstellernummer|'
                             r'model(?:nummer)?|part number|sku|ean(?: code)?|gtin)\s*:?\s+(.+)', line)
        if not match:
            continue
        name, value = match[1].casefold(), match[2].strip()
        source = 'Visible ' + name
        if name in ('conditie', 'zustand', 'condition'):
            put('condition', _condition(value), source)
            data['condition_text'] = value
        elif name in ('ean', 'ean code', 'gtin'):
            put('gtin', value, source)
        else:
            put('sku' if name == 'sku' else 'model', value, source)
    if not (product or schemas or visible or data['price'] or data['price_note']
            or meta.get('og:type') == 'product' or root.select_one('[itemtype$="/Product"]')):
        return None
    for tag in soup.find_all('meta', property='og:image', limit=8):
        images.append(tag.get('content'))
    for tag in root.select('img[itemprop=image], .product-gallery img, img#viewad-image, '
                           '#viewad-image-box img, .Gallery-module-image img', limit=8):
        images.append(tag.get('data-imgsrc') or tag.get('data-src') or tag.get('src'))
    for item in images:
        if isinstance(item, dict):
            item = item.get('contentUrl') or item.get('url')
        link = _url(url, item)
        if (link and link not in data['images'] and not re.search(
                r'(?i)(?:^|[/_.-])(?:logo|placeholder|no-image|spacer|pixel)(?:[/_.-]|$)', urlsplit(link).path)):
            data['images'].append(link)
        if len(data['images']) == 8:
            break
    description = select('#viewad-description-text, .Description-module-description, '
                         '[itemprop=description], #product-description-tab, .product-description', 5000)
    if not description:
        description = _str(product.get('description') or meta.get('og:description'), 5000)
        if '<' in description:
            description = BeautifulSoup(description, 'html.parser').get_text(' ', strip=True)
    data['context'] = _description(description, query)
    data['text'] = _summary(data)
    return data


def _summary(data):
    facts = []
    if data['price'] is not None:
        facts.append(('Price: ' + data['currency'] + ' ' + f'{data["price"]:.2f}').strip())
    for field in ('price_note', 'stock', 'availability_text', 'valid_until', 'shipping', 'condition',
                  'condition_text', 'brand', 'model', 'sku', 'gtin'):
        if data.get(field) and data[field] != 'unknown':
            facts.append(field.replace('_', ' ').capitalize() + ': ' + data[field])
    facts.extend('Image OCR (unverified): ' + image['text'][:320] for image in data['image_evidence'])
    if data['context']:
        facts.append(data['context'])
    return _clean(' | '.join(facts), 1600)


def parse_listing(url, html, query=''):
    """Extract one public item without I/O. Never treat search-result cards as one offer."""
    if (not _public_url(url) or not isinstance(query, str) or not isinstance(html, str)
            or not html or len(html) > _HTML or html.count('<') > 60_000):
        return None
    try:
        return _parse(url, html, query)
    except (ValueError, RecursionError, AssertionError, UnicodeError, TypeError, IndexError):
        return None


def fetch_listing(url, query='', timeout=8, *, ocr=False):
    """Fetch one public item. Optional local OCR reads at most two product photos."""
    if not isinstance(query, str) or type(timeout) not in (int, float) or not 0 < timeout <= 30:
        return None
    deadline = time.monotonic() + timeout
    listing = _read(url, timeout, listing_query=query)
    if listing and ocr:
        for link in listing['images'][:2]:
            remaining = deadline - time.monotonic()
            if remaining < .25:
                break
            image = ocr_image(link, min(5, remaining))
            if image:
                listing['image_evidence'].append(image)
        listing['text'] = _summary(listing)
    return listing
