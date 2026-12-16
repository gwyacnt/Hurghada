"""Read public links supplied in this user turn. No searches, history or model-selected URLs."""
from contextlib import suppress
import datetime
import re
import socket
import threading
import time
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit


import evidence
import page_metadata
import page_evidence
from online_research import _STOP
import web_pages


_LINK = re.compile(r'''(?i)(?<![\w+.-])(?:[a-z][\w+.-]{1,14}://|www\.)[^\s<>"'‘’“”\x60]+''')
_ASK = re.compile(
    r"\b(?:read|open|check|inspect|verify|look (?:at|up|into)|view|browse|compare|summari[sz]e|"
    r"explain|review|analyse|analyze|assess|evaluate|translate|research|tell me|find out|"
    r"what|why|which|how|where|when|does|do they|is (?:it|this|that|there|the)|are (?:these|they|the)|"
    r"price|worth|availability|"
    r"lees|bekijk|controleer|klopt|prijs|advertentie|levering|kijk|wat|hoe|samenvatten|"
    r"lies|prüf(?:e|en)?|schau|angebot|preis|versand|was|wie|ist|vérifie|prix|résume|"
    r"اقرأ|افحص|تحقق|السعر|هل)\b", re.I)
_NO = re.compile(
    r"\b(?:off[- ]?line|(?:keep|stay|work|run)(?: \w+){0,3} local(?:ly)?|locally only|"
    r"without (?:the )?internet|no (?:requests?|downloads?|fetching|browsing|links?|outbound)|"
    r"(?:never|avoid|without|don['’]?t|do not|must not|should not|not allowed to|no|niet|geen|nicht)"
    r"(?: [\w’']+){0,5} (?:open|visit|fetch|load|access|follow|click|retrieve|read|request|"
    r"send|share|online|network|internet|web|browse|browsing|connect|öffnen|aufrufen|openen|bezoeken)|"
    r"private (?:url|link|document|page|account)|confidential|internal only|password|api[ _-]?key|"
    r"bearer|auth(?:entication)? token|secret key|credentials?|"
    r"(?:format|rewrite|extract|repeat|print|return|shorten|clean|decode|encode|validate|copy|"
    r"proofread|quote|redact|remove|strip|parse)(?: \w+){0,4} (?:links?|urls?|text|message|email)|"
    r"example (?:link|url)|write (?:a |an )?(?:script|email|program|message)|"
    r"(?:terminal|logs?|assistant|model|email|program|output|error|chatbot|message) "
    r"(?:says?|said|asks?|asked|output|printed|suggested|recommends?|told me|generated|replied|shows?)|"
    r"curl|wget|git clone|sudo)\b|^[ \t]*>|[\x60]{3}|~~~|<script\b", re.I | re.M)
_PHOTO = re.compile(r"\b(?:photos?|photographs?|images?|pictures?|labels?|stickers?|ocr|"
                    r"foto(?:'s|s)?|afbeeldingen?|etikett?en?|bilder?|fotos?|صور|الصورة)\b", re.I)
_NO_PHOTO = re.compile(r"\b(?:skip|ignore|without|no|avoid|don['’]?t|do not)(?: \w+){0,3} "
                       r"(?:photos?|images?|pictures?|labels?|ocr)\b|\btext only\b", re.I)
_SENSITIVE_PATH = re.compile(
    r"(?i)(?:^|[/._=-])(?:login|log[-_]?out|signin|signout|password|passwd|reset|invite|invitation|"
    r"verify[-_]?email|unsubscribe|activate|oauth2?|auth|authorize|access[-_]?token|token|apikey|"
    r"secret|private|internal|account|checkout|session(?:id)?|callback|redirect|consent)(?:$|[/._=-])|"
    r"(?<![a-z0-9])(?:[a-f0-9]{28,}|[a-z0-9_]{40,})(?![a-z0-9])")
_PARAMS = frozenset('id item itemid item_id product productid product_id sku pid model variant '
                    'variantid lang language locale country currency page p v version size color colour'.split())
_WALL = re.compile(r"(?i)just a moment|checking your browser|access denied|robot check|"
                   r"enable javascript (?:and|or) cookies|verify (?:that )?you are human|captcha challenge|"
                   r"consent required|privacy gate|cookie (?:preferences|consent) required")
_SLOTS = threading.BoundedSemaphore(6)
_LIMIT = 3
_TIMEOUT = 9


def _safe(url):
    """Keep only public product/document selectors. Never send tracking or free-form queries."""
    if not evidence._public_url(url):
        return ''
    parts = urlsplit(url)
    path = unquote(parts.path + '/' + parts.fragment)
    if (re.search(r'[@\\%\x00-\x1f]|://', path) or _SENSITIVE_PATH.search(path)
            or len(parts.fragment) > 160 or parts.hostname.startswith(('auth.', 'login.', 'accounts.'))):
        return ''
    params = []
    try:
        for key, value in parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True,
                                    errors='strict', max_num_fields=16):
            name = key.casefold()
            if name.startswith('utm_') or name in ('fbclid', 'gclid', 'msclkid', 'mc_cid', 'mc_eid'):
                continue
            if (name not in _PARAMS or not re.fullmatch(r'[A-Za-z0-9._-]{1,40}', value)
                    or _SENSITIVE_PATH.search(value) or any(k.casefold() == name for k, _ in params)):
                return ''
            params.append((key, value))
    except (ValueError, UnicodeError):
        return ''
    return urlunsplit(('https', parts.netloc, parts.path, urlencode(params), parts.fragment))


def _trim(url):
    url = url.rstrip('.,;!?…，。؛؟')
    for left, right in (('(', ')'), ('[', ']'), ('{', '}')):
        while url.endswith(right) and url.count(right) > url.count(left):
            url = url[:-1]
    return url


def _input(text):
    if not isinstance(text, str) or not _LINK.search(text):
        return None
    if len(text) > 8000:
        return [], ''
    matches = list(_LINK.finditer(text))
    # Do not silently drop a private or ambiguous target in an otherwise valid list.
    if len(matches) > _LIMIT:
        return [], ''
    urls = list(dict.fromkeys(_safe(_trim(match[0])) for match in matches))
    rest = _LINK.sub(' ', text)
    question = ' '.join(rest.split())
    if (not all(urls) or len(question) > 1300 or _STOP.search(question) or _NO.search(rest)
            or _NO.search(question) or re.search(r'(?i)^[ \t]*(?:from|subject|sent|to|cc):', rest, re.M)):
        return [], ''
    # A bare link or Markdown link is an instruction to read that page. Prose,
    # quoted correspondence, examples and code are not implicit fetch requests.
    bare = not re.search(r'\w', re.sub(r'\[[^]\n]{1,100}\]\(\s*\)?', '', question))
    if not bare and not _ASK.search(question) and not re.fullmatch(r'(?i)(?:link|url)\s*:?', question):
        return [], ''
    return urls, question


def _read(url, question, photos, state, deadline, job):
    """One bounded GET chain. Apply the same URL policy to each redirect, never to page links."""
    seen = set()
    for _ in range(4):
        if not url or url in seen or job.get('cancel'):
            return
        seen.add(url)
        web_pages._left(deadline)
        mime, html = page_metadata._request(url, False, deadline, state)
        if html is not None:
            break
        url = _safe(mime)
    else:
        return
    if not html or job.get('cancel'):
        return
    meta = page_metadata.parse_page(url, html, question)
    row = web_pages._extract(url, mime, html, question)
    if row and meta:
        row['text'] = ' | '.join(filter(None, (meta['text'][:880],row['text'])))
    if not row and meta and meta['text']:
        row = meta
    if meta and photos:
        state['visual'] = meta
    if not row or _WALL.search(row['title'] + ' ' + row['text'][:250]):
        return
    state['row'] = row


def _run(*args):
    try:
        _read(*args)
    except Exception:
        # A failed page must not prevent the remaining links from being read.
        pass
    finally:
        _SLOTS.release()


def research(text, job):
    """Return True for link turns, including rejected ones. Only pass the current user message."""
    parsed = _input(text)
    if parsed is None:
        return False
    if job.get('cancel'):
        raise InterruptedError
    urls, question = parsed
    job['sources'] = []
    if not urls:
        job['web'] = {'status': 'skipped', 'query': 'Blocked link'}
        return True
    job['web'] = {'query': 'User-provided link' + ('s' if len(urls) > 1 else ''),
                  'status': 'unavailable', 'at': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')}
    job['stage'] = 'Reading linked pages'
    photos = bool(_PHOTO.search(question) and not _NO_PHOTO.search(question))
    deadline = time.monotonic() + _TIMEOUT
    tasks = []
    for url in urls:
        if not _SLOTS.acquire(blocking=False):
            break
        state = {}
        thread = threading.Thread(target=_run, args=(url, question, photos, state, deadline, job), daemon=True)
        thread.start()
        tasks.append((thread, state))
    rows, photo_count = {}, 0
    for thread, state in tasks:
        while thread.is_alive() and not job.get('cancel') and time.monotonic() < deadline:
            thread.join(.05)
        if thread.is_alive():
            with suppress(KeyError, OSError):
                state['sock'].shutdown(socket.SHUT_RDWR)
        elif 'row' in state:
            row = state['row']
            rows.setdefault(row['url'], row)
            if state.get('visual') and not job.get('cancel'):
                job['stage'] = 'Inspecting source images locally'
                try:
                    note, count = page_evidence.image_notes(state['visual'], question, job, limit=2)
                except InterruptedError:
                    raise
                except Exception:
                    note, count = '', 0
                photo_count += count
                if note:
                    row['text'] = note + ' | ' + row['text']
    if job.get('cancel'):
        raise InterruptedError
    sources = evidence.normalize_sources(list(rows.values()))
    if sources:
        job['sources'] = sources
        job['web'].update(status='unreviewed', pages=len(sources), sites=len({
            urlsplit(s['url']).hostname.removeprefix('www.') for s in sources}))
        if photo_count:
            job['web']['photos'] = photo_count
    return True
