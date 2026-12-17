"""Entirely offline page metadata, transport and local OCR fixtures."""
from contextlib import ExitStack
import gzip
import io
import json
import socket
import ssl
import threading
import unittest
from unittest.mock import patch

import page_metadata as metadata


URL = 'https://pages.example.org/item'
PHOTO = 'https://photos.example.org/label.jpg'


def markup(schema, visible=''):
    return '<script type="application/ld+json">' + json.dumps(schema).replace("<", r"\u003c") + '</script>' + visible


def article(**kw):
    return {'@type': 'Article', 'headline': 'Sample article', **kw}


class PageMetadata(unittest.TestCase):
    def test_graph_primary_entity_and_local_refs(self):
        page = markup({'@graph': [
            {'@type': 'WebPage', 'mainEntity': {'@id': '#main'}},
            article(**{'@id': '#main'}, author={'@id': '#author'}, image=[{'@id': '#photo'}, PHOTO],
                    datePublished='2023-08-03', description='A short summary. author@example.org'),
            {'@type': 'Person', '@id': '#author', 'name': 'Staff', 'email': 'hidden@example.org'},
            {'@type': 'ImageObject', '@id': '#photo', 'contentUrl': PHOTO},
            article(headline='Unrelated work', datePublished='2050-01-01')]})
        row = metadata.parse_page(URL, page)
        self.assertEqual((row['kind'], row['url'], row['title']), ('page', URL, 'Sample article'))
        self.assertIn('2023-08-03', row['text'])
        self.assertIn('Staff', row['text'])
        self.assertIn('A short summary.', row['text'])
        self.assertNotIn('2050', row['text'])
        self.assertNotIn('@example.org', json.dumps(row))
        self.assertEqual(row['images'], [PHOTO])

    def test_disjoint_entities_never_merged(self):
        page = markup([article(datePublished='2019-01-01'), article(datePublished='2022-01-01')],
                      '<h1>Overview</h1><meta name="description" content="Archive index">')
        row = metadata.parse_page(URL, page)
        self.assertEqual(row['text'], 'Archive index')
        self.assertEqual(row['metadata'], {})

    def test_article_attribution_cannot_come_from_another_document(self):
        other = article(headline='Unrelated paper', datePublished='2026-01-03',
                        author={'name':'Other writer'}, mainEntityOfPage='/different#webpage')
        visible = ('<h1>Visible title</h1><meta name="description" content="Primary report">'
                   '<meta property="og:url" content="/other"><meta property="og:title" content="Other title">'
                   '<meta property="og:type" content="article"><meta property="article:published_time" content="2026-02-14">')
        row = metadata.parse_page(URL, markup(other, visible))
        self.assertEqual(row['title'], 'Visible title')
        self.assertEqual(row['text'], 'Primary report')
        self.assertEqual(row['metadata'], {})

    def test_canonical_page_identity_selects_a_single_matching_article(self):
        primary = article(headline='Primary report', datePublished='2025-06-04',
                          mainEntityOfPage={'@id':'https://pages.example.org/item/#webpage'})
        extra = article(headline='Other story', datePublished='2026-02-03', mainEntityOfPage='/other')
        response = markup([primary, extra], '<link rel="canonical" href="/item">')
        row = metadata.parse_page(URL + '/amp', response)
        self.assertEqual(row['title'], 'Primary report')
        self.assertIn('2025-06-04', row['text'])
        self.assertNotIn('2026', row['text'])

    def test_schema_fields_stay_nested_and_verbatim(self):
        # Multiple values, future validity and units remain associated in the source.
        entity = {'@type': 'Event', 'name': 'Synthetic event', 'offers': [
            {'@type': 'Offer', 'price': '12.00', 'priceCurrency': 'GBP', 'validFrom': '2031-06-07'},
            {'@type': 'Offer', 'price': '2.10', 'priceCurrency': 'USD',
             'priceSpecification': {'unitText': 'hour'}, 'availability': 'https://schema.org/PreOrder'}]}
        row = metadata.parse_page(URL, markup(entity, '<p>Another amount 50000</p>'))
        self.assertEqual(row['metadata']['offers'][0], entity['offers'][0])
        self.assertEqual(row['metadata']['offers'][1]['availability'], 'PreOrder')
        self.assertIn('hour', row['text'])
        self.assertNotIn('50000', row['text'])
        self.assertNotIn('price', row)

    def test_non_primary_graph_objects_are_resolved_without_remote_lookups(self):
        row = metadata.parse_page(URL, markup({'@graph': [
            article(author={'@id': 'https://other.example.org/author'}),
            {'@type': 'Person', '@id': 'https://other.example.org/author', 'name': 'Staff'}]}))
        self.assertIn('Staff', row['text'])
        self.assertNotIn('other.example.org', row['text'])

    def test_duplicate_reference_is_never_assigned_by_document_order(self):
        page = markup({'@graph': [
            article(author={'@id': '#credit'}),
            {'@type': 'Person', '@id': '#credit', 'name': 'Uncertain A'},
            {'@type': 'Person', '@id': '#credit', 'name': 'Uncertain B'}]})
        row = metadata.parse_page(URL, page)
        self.assertNotIn('Uncertain', row['text'])

    def test_microdata_values_scoped_and_exclude_deleted(self):
        page = """<main itemscope itemtype="https://schema.org/Dataset">
          <h1 itemprop="name">Experiment</h1>
          <div itemprop="variableMeasured" itemscope itemtype="https://schema.org/PropertyValue">
          <del><span itemprop="value">23</span></del>
          <meta itemprop="value" content="12"><span itemprop="unitText">cm</span></div>
          <img itemprop="image" src="/fig.jpg"></main><span itemprop="value">99</span>"""
        row = metadata.parse_page(URL, page)
        self.assertEqual(row['metadata']['variableMeasured']['value'], '12')
        self.assertIn('cm', row['text'])
        self.assertNotIn('23', row['text'])
        self.assertNotIn('99', row['text'])
        self.assertEqual(row['images'], ['https://pages.example.org/fig.jpg'])

    def test_unrelated_html_fields_never_create_values(self):
        page = '<h1>Example</h1><aside><span itemprop="price">1</span></aside><p>Text only.</p>'
        self.assertIsNone(metadata.parse_page(URL, page))
        self.assertIsNone(metadata.parse_page(URL, markup([article(), article()])))

    def test_open_graph_and_figure_images(self):
        page = """<meta property="og:type" content="article">
          <meta property="og:title" content="A field note">
          <meta property="article:published_time" content="2012-01-02">
          <meta property="og:description" content="Study of the river">
          <meta property="og:image" content="/figure.png">
          <meta name="csrf" content="unrelated"><meta property="article:token" content="unrelated">
          <img src="/tracking.gif"><article><figure><img src="/diagram.jpg"></figure></article>"""
        row = metadata.parse_page(URL, page)
        self.assertIn('2012-01-02', row['text'])
        self.assertIn('Study of the river', row['text'])
        self.assertNotIn('unrelated', json.dumps(row))
        self.assertEqual(row['images'], ['https://pages.example.org/figure.png',
                                         'https://pages.example.org/diagram.jpg'])

    def test_unsafe_images_untrusted_urls_and_markup(self):
        body = markup(article(image=['http://example.org/a', 'https://127.0.0.1/a',
                                     'https://example.org/?token=abc', 'javascript:void(0)', PHOTO],
                              description='<script>bad()</script><p>A paragraph.</p>'))
        row = metadata.parse_page(URL, body)
        self.assertEqual(row['images'], [PHOTO])
        self.assertEqual(row['text'], 'A paragraph.')
        self.assertIsNone(metadata.parse_page('file:///etc/passwd', body))

    def test_malformed_and_oversize_inputs(self):
        for page in ['<title>Title only</title>', '<script type="application/ld+json">{bad}</script>',
                     '<' * 61_000, 'x' * 3_000_001, None, False]:
            self.assertIsNone(metadata.parse_page(URL, page))
        recursive = markup({'@graph': [article(**{'@id': '#a'}, author={'@id': '#a'})]})
        row = metadata.parse_page(URL, recursive)
        self.assertLess(len(json.dumps(row)), 2000)

    def test_ocr_off_by_default_bounded_separate_evidence(self):
        page = markup(article(image=[f'/pic{x}.jpg' for x in range(20)]))
        with patch.object(metadata, '_request', return_value=('text/html', page)), patch.object(
                metadata, 'ocr_image', return_value={'url': PHOTO, 'text': 'Figure 2'}) as recognize:
            row = metadata.fetch_page(URL)
            self.assertFalse(recognize.called)
            self.assertEqual(len(row['images']), 8)
            row = metadata.fetch_page(URL, ocr=True)
            self.assertEqual(recognize.call_count, 2)
            self.assertEqual(row['image_evidence'][0]['url'], PHOTO)
            self.assertIn('unverified', row['text'])
            self.assertNotIn('Figure 2', json.dumps(row['metadata']))


def response(data=b'', mime='text/html', status=200, headers=''):
    return (f'HTTP/1.1 {status} Test\r\nContent-Type: {mime}\r\n{headers}\r\n').encode() + data


def dns(ip):
    return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', (ip, 443))]


class Transport(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.resolve = stack.enter_context(patch('socket.getaddrinfo', return_value=dns('93.184.216.34')))
        raw = stack.enter_context(patch('socket.socket')).return_value.__enter__.return_value
        self.connect = raw.connect
        self.wrap = stack.enter_context(patch('ssl.create_default_context')).return_value.wrap_socket
        self.tls = self.wrap.return_value
        self.replies = []
        self.tls.makefile.side_effect = lambda *a, **k: io.BytesIO(self.replies.pop(0))

    def test_redirect_tls_and_no_private_data(self):
        self.replies = [response(status=302, headers='Location: https://other.example.org/i\r\n'
                                                   'Set-Cookie: session=private\r\n'),
                        response(markup(article(datePublished='2024-01-05')).encode())]
        row = metadata.fetch_page(URL, query='private query')
        self.assertEqual(row['metadata']['datePublished'], '2024-01-05')
        self.assertEqual(row['url'], 'https://other.example.org/i')
        self.assertEqual(self.resolve.call_count, 2)
        self.connect.assert_called_with(('93.184.216.34', 443))
        self.assertEqual(self.wrap.call_args.kwargs['server_hostname'], 'other.example.org')
        request = self.tls.sendall.call_args.args[0]
        self.assertIn(b'Host: other.example.org', request)
        for value in (b'private', b'Cookie:', b'Referer:', b'Authorization:'):
            self.assertNotIn(value, request)

    def test_public_dns_every_step_and_certificate_errors(self):
        for url in ('http://example.org', 'https://test.local', 'https://user@store.example.org',
                    'https://127.1', 'https://[::1]', URL+'?token=abc', URL+'%0aevil'):
            self.assertIsNone(metadata.fetch_html(url))
            self.assertIsNone(metadata.fetch_image(url))
        self.assertFalse(self.resolve.called)
        self.replies = [response(status=302, headers='Location: https://other.example.org/pic.jpg\r\n')]
        self.resolve.side_effect = [dns('93.184.216.34'), dns('93.184.216.34') + dns('10.0.0.1')]
        self.assertIsNone(metadata.fetch_image(PHOTO))
        self.assertEqual(self.connect.call_count, 1)
        self.resolve.side_effect = None
        self.wrap.side_effect = ssl.SSLCertVerificationError('bad certificate')
        self.assertIsNone(metadata.fetch_html(URL))
        self.assertEqual(self.tls.sendall.call_count, 1)

    def test_mime_compression_redirect_and_dns_bounds(self):
        with patch.object(metadata, '_HTML', 160):
            for reply in (response(b'x'*161), response(b'x', headers='Content-Length: 15\r\n'),
                          response(b'x', mime='application/json'), response(b'x', status=403),
                          response(gzip.compress(b'x'*199), headers='Content-Encoding: gzip\r\n')):
                self.replies = [reply]
                self.assertIsNone(metadata.fetch_html(URL))
            self.replies = [response(gzip.compress(b'<h1>Test</h1>'), headers='Content-Encoding: gzip\r\n')]
            self.assertEqual(metadata.fetch_html(URL), (URL, '<h1>Test</h1>'))
        self.replies = [response(status=301, headers=f'Location: /hop{i}\r\n') for i in range(6)]
        self.assertIsNone(metadata.fetch_html(URL))
        self.assertEqual(len(self.replies), 2)
        gate = threading.Event()
        self.resolve.side_effect = lambda *a, **k: gate.wait(2) and dns('93.184.216.34')
        try:
            self.assertIsNone(metadata.fetch_html(URL, .03))
        finally:
            gate.set()

    def test_image_metadata_and_invalid_media(self):
        from PIL import Image, PngImagePlugin
        stream = io.BytesIO()
        info = PngImagePlugin.PngInfo()
        info.add_text('Author', 'private metadata')
        Image.new('RGB', (2400, 250)).save(stream, 'PNG', pnginfo=info)
        self.replies = [response(stream.getvalue(), 'image/png')]
        url, data = metadata.fetch_image(PHOTO)
        self.assertEqual(url, PHOTO)
        self.assertNotIn(b'private metadata', data)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertLessEqual(max(image.size), 1800)
        for reply in (response(b'<svg/>', 'image/svg+xml'), response(b'not an image', 'image/png'),
                      response(stream.getvalue(), 'image/jpeg')):
            self.replies = [reply]
            self.assertIsNone(metadata.fetch_image(PHOTO))


class LocalOCR(unittest.TestCase):
    def test_actual_sandboxed_ocr_if_installed(self):
        from PIL import Image, ImageDraw, ImageFont
        import localtools
        if not localtools.capabilities()['ocr']:
            self.skipTest('No local OCR worker')
        image = Image.new('RGB', (960, 210), 'white')
        try:
            font = ImageFont.truetype('DejaVuSans-Bold.ttf', 64)
        except OSError:
            self.skipTest('No local test font')
        ImageDraw.Draw(image).text((40, 60), 'MODEL EXAMPLE 1234', fill='black', font=font)
        stream = io.BytesIO()
        image.save(stream, format='PNG')
        with patch.object(metadata, '_request', return_value=('image/png', stream.getvalue())):
            row = metadata.ocr_image(PHOTO)
        self.assertEqual(row['url'], PHOTO)
        self.assertIn('EXAMPLE 1234', row['text'])


if __name__ == '__main__':
    unittest.main()
