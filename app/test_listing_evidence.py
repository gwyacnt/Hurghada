"""Entirely offline listing, transport and local OCR fixtures."""
from contextlib import ExitStack
import gzip
import io
import json
import socket
import ssl
import threading
import unittest
from unittest.mock import patch

import listing_evidence as listing


URL = 'https://store.example.org/item'
PHOTO = 'https://photos.example.org/label.jpg'


def markup(schema, visible=''):
    return '<script type="application/ld+json">' + json.dumps(schema) + '</script>' + visible


def product(**kw):
    return {'@type': 'Product', 'name': 'Example kit', **kw}


class Listing(unittest.TestCase):
    def test_graph_offer_and_limits(self):
        page = markup({'@graph': [
            {'@type': 'WebPage', 'mainEntity': {'@id': '#main'}},
            product(**{'@id': '#main'}, brand={'name': 'Example'}, model='Kit',
                    mpn='EX-123', sku='A-1', gtin13='0000000000000',
                    image=['/photo.jpg', {'contentUrl': PHOTO}, '/photo.jpg', 'http://example.org/a',
                           'https://127.0.0.1/a', 'https://example.org/?token=abc', 'javascript:void(0)'],
                    offers={'@id': '#a'}),
            product(name='Another product', offers={'price': '1.00'}),
            {'@type': 'Offer', '@id': '#a', 'price': '1.299,99', 'priceCurrency': 'EUR',
             'availability': 'https://schema.org/InStock', 'itemCondition': 'NewCondition',
             'shippingDetails': {'shippingRate': {'value': 0, 'currency': 'EUR'},
                                 'shippingDestination': {'addressCountry': 'NL'}}}]})
        row = listing.parse_listing(URL, page)
        self.assertEqual(row['kind'], 'page')
        self.assertEqual(row['url'], URL)
        self.assertEqual(row['price'], 1299.99)
        self.assertEqual(row['stock'], 'in_stock')
        self.assertEqual(row['condition'], 'new')
        self.assertEqual(row['shipping'], 'EUR 0 (NL)')
        self.assertEqual(row['model'], 'EX-123')
        self.assertEqual(row['sku'], 'A-1')
        self.assertEqual(row['brand'], 'Example')
        self.assertEqual(row['gtin'], '0000000000000')
        self.assertEqual(row['images'], ['https://store.example.org/photo.jpg', PHOTO])
        self.assertIn('JSON-LD', row['provenance']['price'])
        self.assertIn('EUR 1299.99', row['text'])
        json.dumps(row, allow_nan=False)

    def test_classified_and_wrong_prices(self):
        page = '''<h1>Example memory</h1>
           <del>430 €</del><div id="viewad-price">229 € VB</div>
           <p class="boxedarticle--details--shipping">+ Versand ab 6,19 €</p>
           <ul><li class="addetailslist--detail">Zustand <span>Sehr Gut</span></li></ul>
           <p id="viewad-description-text">Set of two. example@example.org</p>
           <div class="aditem"><span itemprop="price">1</span></div>
           <img id="viewad-image" data-imgsrc="/large.jpg" src="/pixel.gif">'''
        row = listing.parse_listing(URL, page)
        self.assertEqual(row['price'], 229)
        self.assertEqual(row['currency'], 'EUR')
        self.assertEqual(row['stock'], 'unknown')
        self.assertEqual(row['shipping'], '+ Versand ab 6,19 €')
        self.assertEqual(row['condition'], 'used')
        self.assertIn('Set of two.', row['text'])
        self.assertNotIn('@', row['text'])
        self.assertEqual(row['images'], ['https://store.example.org/large.jpg'])

    def test_sidebar_trade_never_uses_shipping_or_bundle_price(self):
        page = markup(product(), '''<aside id="seller-sidebar-root">
             <span class="ListingHeader-module-price">Zie omschrijving</span>
             <p class="ShippingInformation-module-shipping">Verzending € 4,95</p></aside>
             <div class="Description-module-description">Bundle € 800, trades considered</div>
             <div class="Attributes-module-item">Conditie <span>Zo goed als nieuw</span></div>''')
        row = listing.parse_listing(URL, page)
        self.assertEqual(row['price_note'], 'Zie omschrijving')
        self.assertIsNone(row['price'])
        self.assertIn('€ 800', row['context'])
        self.assertIn('€ 4,95', row['shipping'])
        self.assertEqual(row['condition'], 'used')

    def test_meta_and_table(self):
        page = '''<meta property="og:title" content="Kit"><meta property="product:price:amount" content="88.25">
            <meta property="product:price:currency" content="EUR">
            <link itemprop="availability" href="https://schema.org/OutOfStock">
            <table><tr><td>Fabrikantcode</td><td>EX-456</td></tr></table>'''
        row = listing.parse_listing(URL, page)
        self.assertEqual(row['price'], 88.25)
        self.assertEqual(row['currency'], 'EUR')
        self.assertEqual(row['model'], 'EX-456')
        self.assertEqual(row['stock'], 'out_of_stock')

    def test_aggregate_and_multiple_offers_do_not_invent_fixed_price(self):
        row = listing.parse_listing(URL, markup(product(offers={
            '@type': 'AggregateOffer', 'lowPrice': 89, 'highPrice': 120, 'priceCurrency': 'EUR'})))
        self.assertIsNone(row['price'])
        self.assertIn('89', row['price_note'])
        self.assertEqual(row['offers'][0]['high_price'], 120)
        row = listing.parse_listing(URL, markup(product(offers=[
            {'price': '15', 'availability': 'OutOfStock', 'url': 'https://localhost/a'},
            {'price': '50', 'availability': 'PreOrder'}])))
        self.assertIsNone(row['price'])
        self.assertEqual(row['stock'], 'unknown')
        self.assertEqual(row['offers'][0]['url'], URL)
        self.assertEqual(row['offers'][1]['stock'], 'preorder')

    def test_contradictions_and_locales(self):
        for value, expected in [('1,205.00', 1205), ('1 250,95', 1250.95), ('€ 29,-', 29),
                                ('€ 10 per maand', None), ('€ 3 - € 5', None), ('0', None),
                                ('€ 10.00 + 4 shipping', None), ('SKU 9', None)]:
            self.assertEqual(listing._price(value), expected, value)
        for value, expected in [('Niet op voorraad', 'out_of_stock'), ('Verkocht', 'sold'),
                                ('Nicht auf Lager', 'out_of_stock'), ('SoldOut', 'out_of_stock'),
                                ('BackOrder', 'backorder'), ('Op voorraad', 'in_stock')]:
            self.assertEqual(listing._stock(value), expected, value)
        page = markup(product(offers={'price': 120, 'availability': 'InStock'}),
                      '<div class="product-price">€ 150</div><div class="stock">Uitverkocht</div>')
        row = listing.parse_listing(URL, page)
        self.assertIsNone(row['price'])
        self.assertIn('Conflicting', row['price_note'])
        self.assertEqual(row['stock'], 'out_of_stock')

    def test_reject_ambiguous_walls_malformed_and_oversize(self):
        for page in [markup([product(), product()]), '<title>Consent</title>',
                     '<h1>Just a moment</h1><div class="product-price">€ 2</div>',
                     '<script type="application/ld+json">{bad}</script>',
                     '<h1>Search</h1><div class="aditem"><p class="product-price">€ 1</p></div>',
                     '<' * 61_000, 'x' * 3_000_001]:
            self.assertIsNone(listing.parse_listing(URL, page))
        self.assertIsNone(listing.parse_listing('file:///etc/passwd', markup(product())))

    def test_ocr_off_by_default_bounded_separate_evidence(self):
        page = markup(product(image=[f'/pic{x}.jpg' for x in range(20)]))
        with patch.object(listing, '_request', return_value=('text/html', page)), patch.object(
                listing, 'ocr_image', return_value={'url': PHOTO, 'text': 'EX-999'}) as recognize:
            row = listing.fetch_listing(URL)
            self.assertFalse(recognize.called)
            self.assertEqual(len(row['images']), 8)
            row = listing.fetch_listing(URL, ocr=True)
            self.assertEqual(recognize.call_count, 2)
            self.assertEqual(row['image_evidence'][0]['url'], PHOTO)
            self.assertIn('unverified', row['text'])
            self.assertEqual(row['model'], '')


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
                        response(markup(product(offers={'price': 48})).encode())]
        row = listing.fetch_listing(URL, query='private query')
        self.assertEqual(row['price'], 48)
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
            self.assertIsNone(listing.fetch_html(url))
            self.assertIsNone(listing.fetch_image(url))
        self.assertFalse(self.resolve.called)
        self.replies = [response(status=302, headers='Location: https://other.example.org/pic.jpg\r\n')]
        self.resolve.side_effect = [dns('93.184.216.34'), dns('93.184.216.34') + dns('10.0.0.1')]
        self.assertIsNone(listing.fetch_image(PHOTO))
        self.assertEqual(self.connect.call_count, 1)
        self.resolve.side_effect = None
        self.wrap.side_effect = ssl.SSLCertVerificationError('bad certificate')
        self.assertIsNone(listing.fetch_html(URL))
        self.assertEqual(self.tls.sendall.call_count, 1)

    def test_mime_compression_redirect_and_dns_bounds(self):
        with patch.object(listing, '_HTML', 160):
            for reply in (response(b'x'*161), response(b'x', headers='Content-Length: 15\r\n'),
                          response(b'x', mime='application/json'), response(b'x', status=403),
                          response(gzip.compress(b'x'*199), headers='Content-Encoding: gzip\r\n')):
                self.replies = [reply]
                self.assertIsNone(listing.fetch_html(URL))
            self.replies = [response(gzip.compress(b'<h1>Test</h1>'), headers='Content-Encoding: gzip\r\n')]
            self.assertEqual(listing.fetch_html(URL), (URL, '<h1>Test</h1>'))
        self.replies = [response(status=301, headers=f'Location: /hop{i}\r\n') for i in range(6)]
        self.assertIsNone(listing.fetch_html(URL))
        self.assertEqual(len(self.replies), 2)
        gate = threading.Event()
        self.resolve.side_effect = lambda *a, **k: gate.wait(2) and dns('93.184.216.34')
        try:
            self.assertIsNone(listing.fetch_html(URL, .03))
        finally:
            gate.set()

    def test_image_metadata_and_invalid_media(self):
        from PIL import Image, PngImagePlugin
        stream = io.BytesIO()
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text('Author', 'private metadata')
        Image.new('RGB', (2400, 250)).save(stream, 'PNG', pnginfo=metadata)
        self.replies = [response(stream.getvalue(), 'image/png')]
        url, data = listing.fetch_image(PHOTO)
        self.assertEqual(url, PHOTO)
        self.assertNotIn(b'private metadata', data)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.format, 'JPEG')
            self.assertLessEqual(max(image.size), 1800)
        for reply in (response(b'<svg/>', 'image/svg+xml'), response(b'not an image', 'image/png'),
                      response(stream.getvalue(), 'image/jpeg')):
            self.replies = [reply]
            self.assertIsNone(listing.fetch_image(PHOTO))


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
        with patch.object(listing, '_request', return_value=('image/png', stream.getvalue())):
            row = listing.ocr_image(PHOTO)
        self.assertEqual(row['url'], PHOTO)
        self.assertIn('EXAMPLE 1234', row['text'])


if __name__ == '__main__':
    unittest.main()
