"""Reproduce the full HTTPS reader with synthetic DNS, TLS sockets and HTTP replies."""
from contextlib import ExitStack
import gzip
import os
import io
import socket
import ssl
import threading
import unittest
from unittest.mock import MagicMock, patch

import web_pages as pages


URL = 'https://docs.example.org/guide'
BODY = 'This is a public documentation paragraph with enough information to read.'


def answer(data=BODY, mime='text/plain', status=200, headers=''):
    return (f'HTTP/1.1 {status} Test\r\nContent-Type: {mime}\r\n{headers}\r\n{data}').encode()


def dns(ip='93.184.216.34'):
    family = socket.AF_INET6 if ':' in ip else socket.AF_INET
    return [(family, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, 443))]


class Pages(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.resolve = stack.enter_context(patch.object(socket, 'getaddrinfo', return_value=dns()))
        self.raw = stack.enter_context(patch.object(socket, 'socket'))
        self.connect = self.raw.return_value.__enter__.return_value.connect
        self.responses = [answer()]
        self.tls = MagicMock()
        self.tls.__enter__.return_value = self.tls
        self.tls.makefile.side_effect = lambda *a: io.BytesIO(self.responses.pop(0))
        self.wrap = stack.enter_context(patch.object(ssl.SSLContext, 'wrap_socket',
                                                     autospec=True, return_value=self.tls))

    def test_publication_day_from_article_fields_only(self):
        for markup in [
                '<meta property="article:published_time" content="2024-02-29T23:59:16-0700">',
                '<meta name="citation_publication_date" content="2024/02/29">',
                '<meta name="DC.Date.Issued" content="2024-02-29">',
                '<time itemprop="datePublished" datetime="2024-02-29T06:00:00Z">Yesterday</time>',
                '<script type="application/ld+json">{"@type":"NewsArticle",'
                '"datePublished":"2024-02-29","dateModified":"2026-04-15"}</script>',
                '<script type="application/ld+json">{"@graph":['
                '{"@type":"WebPage","mainEntity":{"@id":"#paper"}},'
                '{"@type":"ScholarlyArticle","@id":"#paper","datePublished":"2024-02-29"},'
                '{"@type":"Comment","datePublished":"2024-09-10"}]}</script>',
                '<p>Published online: 29 February 2024</p>',
                '<p>Publication date: <time datetime="2024-02-29">February 29, 2024</time></p>']:
            with self.subTest(markup=markup):
                self.responses = [answer(markup + '<p>' + BODY + '</p>', 'text/html',
                                         headers='Last-Modified: Thu, 27 Mar 2025 21:00:00 GMT\r\n')]
                row = pages.fetch_page(URL)
                self.assertEqual(row.get('published'), '2024-02-29')
                self.assertNotIn('dateModified', row['text'])
        for mime in ('text/plain', 'application/pdf'):
            self.assertEqual(pages._extract(URL, mime, 'Published: Feb 29, 2024\n\n'+BODY, '')['published'],
                             '2024-02-29')

    def test_ignore_unconfirmed_dates_and_conflicts(self):
        for markup in [
                '<meta property="article:modified_time" content="2026-02-28">',
                '<meta property="article:published_time" content="2026-02-29">',
                '<meta name="date" content="2026-02-01">',
                '<time datetime="2026-02-28">January</time>',
                '<p>Published: <time itemprop="dateModified" datetime="2026-02-28">Last update</time></p>',
                '<section itemscope itemtype="https://schema.org/Comment">Published February 28, 2026</section>',
                '<script type="application/ld+json">{"@type":"Article","dateModified":"2026-02-28"}</script>',
                '<script type="application/ld+json">{"@type":"Person","datePublished":"2026-02-28"}</script>',
                '<script type="application/ld+json">{"@type":"Article","datePublished":"2026-02-28"</script>',
                '<p>Published 02/03/2026</p>',
                '<p>Last updated 2026-02-28</p>',
                '<blockquote>Published: 2026-02-28</blockquote>',
                '<meta name="citation_publication_date" content="2026-01-02"><p>Published: 2026-02-04</p>']:
            with self.subTest(markup=markup):
                row = pages._extract(URL, 'text/html', markup + '<p>' + BODY + '</p>', '')
                self.assertNotIn('published', row)

    def test_date_belongs_to_the_article_being_read(self):
        body = '<main><article><h1>Test report</h1><p>' + BODY + '</p></article></main>'
        for extra in (
                '<script type="application/ld+json">{"@type":"Article","url":"/different",'
                '"datePublished":"2026-03-19"}</script>',
                '<script type="application/ld+json">{"@type":"Article","mainEntityOfPage":'
                '{"@id":"https://docs.example.org/other#webpage"},"datePublished":"2026-03-19"}</script>',
                '<meta property="og:url" content="/elsewhere">'
                '<meta property="article:published_time" content="2026-03-19">',
                '<article><meta itemprop="datePublished" content="2026-03-19"></article>',
                '<div itemscope itemtype="https://schema.org/Comment">'
                '<meta itemprop="datePublished" content="2026-03-19"></div>'):
            with self.subTest(extra=extra):
                row = pages._extract(URL, 'text/html', extra + body, 'documentation')
                self.assertNotIn('published', row)

    def test_labeled_dates_with_clock_and_adjacent_revisions(self):
        for markup in [
                '<p>Published: Monday, March 2, 2026 at 3:10 PM EST | Updated March 7, 2026</p>',
                '<p><strong>Published:</strong> 2nd March 2026, 15:10 GMT</p>',
                '<p>Originally published: Mar. 2, 2026 – Last updated: March 9, 2026</p>',
                '<meta name="published_at" content="2026-03-02T18:09:10+02:00">',
                '<time class="publish-date" datetime="2026-03-02">March 2, 2026</time>']:
            with self.subTest(markup=markup):
                row = pages._extract(URL, 'text/html', markup + '<p>' + BODY + '</p>', '')
                self.assertEqual(row.get('published'), '2026-03-02')

    def test_ignore_dates_and_passages_in_other_stories(self):
        other = ('<article><meta itemprop="datePublished" content="2026-09-10">'
                 '<p>Unrelated title mentions this topic many times in a teaser.</p></article>')
        html = ('<main>' + other + '<article><h1>Research</h1>'
                '<time itemprop="datePublished" datetime="2024-06-05"></time>'
                '<p>' + BODY + '</p>' + other +
                '<div role="complementary"><p>Unrelated newsletter subscription promotion.</p></div>'
                '<div class="comment-list"><p>Published: 2026-11-06</p></div></article></main>')
        row = pages._extract(URL, 'text/html', html, 'Unrelated title newsletter')
        self.assertEqual(row['published'], '2024-06-05')
        self.assertIn(BODY, row['text'])
        self.assertNotIn('Unrelated', row['text'])

    def test_pinned_verified_no_user_context(self):
        url = URL + '?topic=batteries#section'
        with patch.dict('os.environ', {'HTTPS_PROXY': 'https://invalid.invalid/'}):
            page = pages.fetch_page(url, 'NEVER-SEND-THIS-QUERY')
        self.assertEqual(page, {'title': 'docs.example.org', 'url': url, 'kind': 'page', 'text': BODY})
        self.resolve.assert_called_once()
        self.connect.assert_called_once_with(('93.184.216.34', 443))
        context = self.wrap.call_args.args[0]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(self.wrap.call_args.kwargs['server_hostname'], 'docs.example.org')
        request = self.tls.sendall.call_args.args[0]
        self.assertTrue(request.startswith(b'GET /guide?topic=batteries HTTP/1.1\r\nHost: docs.example.org\r\n'))
        for secret in (b'NEVER-SEND', b'Cookie:', b'Authorization:', b'Referer:', b'section', b'Proxy-'):
            self.assertNotIn(secret, request)

    def test_invalid_destinations_never_resolved(self):
        for url in ('file:///tmp/test', 'http://example.org/', 'https://user:pw@example.org/',
                    'https://127.0.0.1/', 'https://[::1]/', 'https://example.org:9000/',
                    'https://printer.local/', 'https://example.org/?token=fake', URL + '\nheader'):
            self.assertIsNone(pages.fetch_page(url))
        self.resolve.assert_not_called()
        self.raw.assert_not_called()

    def test_reject_all_if_any_dns_answer_is_not_public(self):
        for ip in ('127.0.0.1', '192.168.3.2', '169.254.169.254', '100.70.10.8', '0.0.0.0',
                   '224.0.0.1', '10.0.0.2', '::', '::1', 'fd12::2', 'fe80::44',
                   '::ffff:127.0.0.1', '64:ff9b::a00:1', '2002:7f00:1::1'):
            with self.subTest(ip=ip):
                self.resolve.return_value = dns() + dns(ip)
                self.assertIsNone(pages.fetch_page(URL))
        self.raw.assert_not_called()

    def test_redirect_rechecks_same_host_and_never_resolves_twice_per_hop(self):
        self.responses = [answer('', status=302, headers='Location: /new\r\n')]
        self.resolve.side_effect = [dns(), dns('127.0.0.1')]
        self.assertIsNone(pages.fetch_page(URL))
        self.assertEqual(self.resolve.call_count, 2)
        self.connect.assert_called_once_with(('93.184.216.34', 443))

    def test_redirect_rejects_bad_authority(self):
        for location in ('//127.0.0.1/h', 'https://a:b@example.org/', 'http://example.com/',
                         'https://localhost/', 'https://example.org:9090/', 'file:///tmp/file'):
            self.responses = [answer('', status=301, headers=f'Location: {location}\r\n')]
            self.assertIsNone(pages.fetch_page(URL))
        self.assertEqual(self.connect.call_count, 6)

    def test_redirect_pins_new_address_without_cookies(self):
        dest = 'https://manual.example.com/download'
        self.resolve.side_effect = [dns(), dns('2606:4700:4700::1111')]
        self.responses = [answer('', status=307, headers=f'Location: {dest}\r\nSet-Cookie: id=private\r\n'),
                          answer()]
        self.assertEqual(pages.fetch_page(URL)['url'], dest)
        self.connect.assert_called_with(('2606:4700:4700::1111', 443))
        self.assertEqual(self.wrap.call_args.kwargs['server_hostname'], 'manual.example.com')
        request = self.tls.sendall.call_args.args[0]
        self.assertNotIn(b'private', request)
        self.assertIn(b'Host: manual.example.com', request)

    def test_redirect_cap_and_no_tls_fallback(self):
        self.responses = [answer('', status=308, headers=f'Location: /hop{i}\r\n') for i in range(5)]
        self.assertIsNone(pages.fetch_page(URL))
        self.assertEqual(self.connect.call_count, 4)
        self.wrap.side_effect = ssl.SSLCertVerificationError('unknown issuer')
        self.assertIsNone(pages.fetch_page(URL))
        self.assertEqual(self.tls.sendall.call_count, 4)

    def test_bounded_content_and_status(self):
        with patch.object(pages, '_LIMIT', 100):
            for response in (answer(status=403), answer(mime='application/pdf'),
                             answer(headers='Content-Encoding: gzip\r\n'),
                             answer(headers='Content-Length: 101\r\n'),
                             answer(headers='Content-Length: 90\r\n'),
                             answer(headers='Content-Length: -1\r\n'),
                             answer('x' * 101), answer(''), b'not HTTP'):
                self.responses = [response]
                self.assertIsNone(pages.fetch_page(URL))

    def test_compressed_content_bounded_after_decoding_and_once_on_wire(self):
        compressed = gzip.compress(BODY.encode())
        headers = answer('', headers='Content-Encoding: gzip\r\n')
        self.responses = [headers + compressed, headers + gzip.compress(b'a'*10_000),
                          headers + compressed[:-4], headers + compressed*2]
        with patch.object(pages, '_LIMIT', 256):
            self.assertEqual(pages.fetch_page(URL)['text'], BODY)
            for _ in range(3):
                self.assertIsNone(pages.fetch_page(URL))

    def test_real_pdf_text_is_extracted_only_by_the_sandbox(self):
        import localtools
        if not localtools.capabilities().get('python'):
            self.skipTest('No isolated PDF fixture generator')
        data = localtools._sandbox('python', stdin=b"""
import sys, io
from reportlab.pdfgen import canvas
data = io.BytesIO()
c = canvas.Canvas(data)
c.drawString(55, 650, "An independent test manual")
c.showPage()
c.drawString(55, 650, "Optical alignment requires fine rotation of the reference assembly.")
c.showPage()
c.save()
sys.stdout.buffer.write(data.getvalue())
""", timeout=5)
        self.responses = [answer('', 'application/pdf') + data]
        with patch.object(localtools, '_sandbox', wraps=localtools._sandbox) as worker:
            row = pages.fetch_page(URL + '.pdf', 'optical alignment')
        self.assertIn('Optical alignment', row['text'])
        self.assertIn('PDF page 2', row['text'])
        self.assertEqual(row['kind'], 'page')
        self.assertEqual(worker.call_args.args[0], 'pdftext')
        self.assertLessEqual(worker.call_args.kwargs['max_output'], 2_000_000)
        self.assertFalse(os.path.exists(worker.call_args.kwargs['files']['source']))

    def test_pdf_rejection_and_failure_cleanup(self):
        import localtools
        self.responses = [answer('not a document', 'application/pdf'),
                          answer('%PDF-1.6 fake', 'application/pdf'),
                          answer('%PDF-1.6 fake %%EOF', 'application/octet-stream'),
                          answer('%PDF-1.6 fake %%EOF', 'application/pdf')]
        with patch.object(localtools, '_sandbox', side_effect=RuntimeError('worker unavailable')) as worker:
            for _ in range(3):
                self.assertIsNone(pages.fetch_page(URL))
            worker.assert_not_called()
            self.assertIsNone(pages.fetch_page(URL))
            self.assertFalse(os.path.exists(worker.call_args.kwargs['files']['source']))

    def test_visible_leaf_sections_and_figure_captions(self):
        html = '''<title>Field observations</title><article>
        <p>Introductory observations describe the observations in detail.</p>
        <div><div>Monthly measurements show a 24% decrease in chloride.</div></div>
        <figure><figcaption>The salinity axis uses a logarithmic scale.</figcaption></figure>
        <div hidden>private material</div></article>'''
        row = pages._extract(URL, 'text/html', html, 'chloride salinity')
        self.assertIn('24% decrease', row['text'])
        self.assertIn('logarithmic', row['text'])
        self.assertNotIn('private', row['text'])

    def test_reference_opening_beats_navigation_and_related_items(self):
        links = ''.join(f'<tr><td><a href="/detail{n}">Group::start_more{n}</a> (2.1)</td></tr>'
                        for n in range(45))
        html = (f'<title>Group::start</title><table>{links}</table>'
                '<table><tr><td>value <b>start</b> ( ) ;</td></tr>'
                '<tr><td>readonly <b>start</b> ( ) const ;</td></tr></table>'
                '<p>Returns an iterator referring to the opening position.</p>'
                '<p>Calling it on an uninitialized instance is invalid.</p>'
                '<h2>More information</h2><p>Group::start_more is a different operation entirely.</p>')
        row = pages._extract(URL, 'text/html', html, 'Group start start_more difference')
        for value in ('value start ( ) ;', 'readonly start ( ) const ;', 'Returns an iterator', 'uninitialized instance'):
            self.assertIn(value, row['text'][:320])
        self.assertNotIn('start_more0', row['text'])

    def test_actual_title_carries_the_subject_of_the_unnamed_lead(self):
        html = ('<title>Orbital drift</title><p>It is a gradual change in position relative to a reference frame.</p>'
                '<h2>Background</h2><p>Much later observations examined orbital drift in detail.</p>')
        row = pages._extract(URL, 'text/html', html, 'orbital drift')
        self.assertTrue(row['text'].startswith('Orbital drift — It is a gradual change'))

    def test_anchor_inside_summary_keeps_sibling_description(self):
        html = ('<title>Collection reference</title><details><summary><section id="head">'
                '<h4>head()</h4></section></summary><p>Returns the opening member, or nothing if the collection is empty.</p>'
                '</details><p>Other unrelated information belongs outside this section.</p>')
        row = pages._extract(URL+'#head', 'text/html', html, 'head() opening member')
        self.assertIn('if the collection is empty', row['text'])
        self.assertNotIn('Other unrelated', row['text'])

    def test_temporary_gateway_retry_rechecks_dns_but_rate_limits_never_retried(self):
        self.responses = [answer(status=502), answer()]
        self.assertEqual(pages.fetch_page(URL)['text'], BODY)
        self.assertEqual(self.resolve.call_count, 2)
        for code in (403, 429, 503):
            self.responses = [answer(status=code)]
            self.assertIsNone(pages.fetch_page(URL))
        self.assertEqual(self.resolve.call_count, 5)

    def test_queryless_redirect_guard_before_new_connection(self):
        self.responses = [answer(status=302, headers='Location: /action?private=true\r\n')]
        self.assertIsNone(pages.fetch_page(URL, allow_url=lambda url: '?' not in url))
        self.assertEqual(self.resolve.call_count, 1)

    def test_extract_rich_context_and_non_english_case(self):
        data = '''<title>Document</title><article>
        <h2>Section</h2><table><tr><th>Property</th><th>Measure</th></tr>
        <tr><td>Finesse</td><td>17.35</td></tr></table>
        <a href="/reference">Referenzübersicht</a>
        <a href="/reference?session=abc">Referenzübersicht</a>
        <a href="#section">Referenzübersicht</a>
        <a href="/download" download>Referenzübersicht</a></article>'''
        refs=[]
        row = pages._extract(URL, 'text/html', data, 'Finesse REFERENZÜBERSICHT', refs)
        self.assertIn('Property | Measure', row['text'])
        self.assertIn('17.35', row['text'])
        self.assertEqual(refs, [('https://docs.example.org/reference', 'Referenzübersicht')])

    def test_query_ranking_visible_text_and_fragment(self):
        html = ('<html><title>Quick &amp; easy</title><body>'
                '<nav>Never return this public navigation text.</nav><main>'
                '<script>Never execute this</script><p>' + BODY + '</p>'
                '<p hidden>Never return this rotor control paragraph.</p>'
                '<p>The rotor controller determines machine reliability and efficiency.</p>'
                '<dl><dt id="seal">Seal</dt><dd>Replace seals according to the maintenance calendar.</dd>'
                '</dl></main></body></html>')
        self.responses = [answer(html, 'text/html; charset=UTF-8')] * 2
        result = pages.fetch_page(URL, 'rotor controller')
        self.assertEqual(result['title'], 'Quick & easy')
        self.assertTrue(result['text'].startswith('The rotor controller'))
        self.assertNotIn('Never', result['text'])
        self.assertNotIn('<p', result['text'])
        section = pages.fetch_page(URL + '#seal', 'rotor controller')
        self.assertEqual(section['text'], 'Replace seals according to the maintenance calendar.')

    def test_version_note_inside_manual(self):
        html='<dl><dt id="func">Function</dt><dd><p>'+BODY+'</p><p>Added in version 2.4.</p></dd></dl>'
        snapshot=pages._extract(URL+'#func','text/html',html,'function version')
        self.assertIn('Added in version 2.4.',snapshot['text'])

    def test_dns_deadline_and_slots(self):
        gate = threading.Event()
        self.resolve.side_effect = lambda *a, **k: gate.wait(2) and dns()
        slots = threading.BoundedSemaphore(1)
        with patch.object(pages, '_SLOTS', slots):
            try:
                self.assertIsNone(pages.fetch_page(URL, timeout=.04))
                self.assertIsNone(pages.fetch_page(URL))
            finally:
                gate.set()
                self.assertTrue(slots.acquire(timeout=1))
                slots.release()
        self.connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
