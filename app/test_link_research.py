"""Offline tests for explicit-link routing. The fixture never contacts a real site."""
import json
import threading
import unittest
from unittest.mock import patch

import link_research as links


ITEM = 'https://store.example.org/item-123'
DOC = 'https://docs.example.org/guide'
PHOTO = 'https://photos.example.org/gallery/img.jpg?rule=%24_4.JPG'
AD = '''<html><head><meta property="og:country-name" content="Germany">
<meta property="og:image" content="''' + PHOTO + '''">
<meta property="og:latitude" content="irrelevant"></head><body>
<h1>Example kit EX-123456</h1>
<main><div id="viewad-price">123 € VB</div>
<div class="boxedarticle--details--shipping">Nur Abholung</div>
<div id="viewad-description-text">The price is per stick. Two modules in the photo.</div>
<a href="https://unrelated.example.org/">Other items</a></main></body></html>'''
MANUAL = '''<title>Example documentation</title><article>
<p>First line explaining the library in enough detail to serve as a useful passage.</p>
<p id="cache">The cache can be emptied with the explicit reset option.</p>
<script>fetch("https://unrelated.example.org/")</script></article>'''


class DirectLinks(unittest.TestCase):
    def setUp(self):
        requests = patch.object(links.listing, '_request', return_value=('text/html', AD))
        self.request = requests.start()
        self.addCleanup(requests.stop)
        ocr = patch.object(links.listing, 'ocr_image', return_value={
            'url': PHOTO, 'text': 'EX-123456 unrelated OCR data'})
        self.ocr = ocr.start()
        self.addCleanup(ocr.stop)

    def check_link(self, question):
        job = {}
        self.assertTrue(links.research(question, job))
        self.assertTrue(job['web']['query'])
        return job

    def test_no_link_or_history_is_not_a_request(self):
        job = {'text': 'Assistant link: ' + ITEM, 'history': [{'content': ITEM}]}
        self.assertFalse(links.research('Is this a good deal?', job))
        self.request.assert_not_called()
        self.assertNotIn('web', job)

    def test_per_stick_price_country_shipping_and_provenance(self):
        job = self.check_link('Can you check this listing and tell me if the price is per stick? ' + ITEM)
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual(self.request.call_args.args[0], ITEM)
        self.assertFalse(self.ocr.called)
        self.assertEqual(job['web']['status'], 'unreviewed')
        self.assertEqual((job['web']['pages'], job['web']['sites']), (1, 1))
        self.assertNotIn('per stick', json.dumps(job['web']))
        row, = job['sources']
        self.assertEqual(row['kind'], 'page')
        self.assertEqual(row['url'], ITEM)
        self.assertIn('EUR 123.00', row['text'])
        self.assertIn('123 € VB', row['text'])
        self.assertIn('per stick', row['text'])
        self.assertIn('Nur Abholung', row['text'])
        self.assertIn('Listing country: Germany', row['text'])
        self.assertNotIn('irrelevant', row['text'])
        self.assertNotIn('unrelated', row['text'])

    def test_bare_markdown_and_tracking_removed(self):
        for text in [ITEM, '<' + ITEM + '>', '[Example](' + ITEM + ')', 'Please check (' + ITEM + ').',
                     ITEM + '?utm_source=social&gclid=tracking', ITEM + '\n' + ITEM]:
            with self.subTest(text=text):
                self.request.reset_mock()
                job = self.check_link(text)
                self.assertEqual(job['web']['status'], 'unreviewed')
                self.assertEqual(self.request.call_count, 1)
                self.assertEqual(self.request.call_args.args[0], ITEM)
        self.assertEqual(self.check_link(ITEM + '?sku=X-78&utm_source=abc')['sources'][0]['url'],
                         ITEM + '?sku=X-78')

    def test_public_documentation_and_fragments(self):
        self.request.return_value = ('text/html', MANUAL)
        row, = self.check_link('Read the cache section ' + DOC + '#cache')['sources']
        self.assertIn('reset option', row['text'])
        self.assertEqual(row['url'], DOC + '#cache')
        self.assertNotIn('fetch', row['text'])
        self.assertEqual(self.request.call_count, 1)

    def test_an_explicit_photo_request_checks_only_the_listing_image(self):
        job = self.check_link('Check the model in the photos on ' + ITEM)
        self.assertEqual(self.ocr.call_count, 1)
        self.assertEqual(self.ocr.call_args.args[0], PHOTO)
        self.assertEqual(job['web']['photos'], 1)
        text = job['sources'][0]['text']
        self.assertIn('OCR also appears to show EX-123456 (unverified)', text)
        self.assertNotIn('unrelated OCR data', text)
        self.ocr.reset_mock()
        self.check_link('Read this page, no images ' + ITEM)
        self.ocr.assert_not_called()

    def test_no_network_and_no_fallthrough_for_unsafe_links(self):
        for link in ['http://example.org/a', 'file:///local', 'ftp://example.org/foo',
                     'https://admin:x@example.org', 'https://example.org:8443/i',
                     'https://example.local', 'https://localhost/a', 'https://10.0.0.1/a',
                     'https://[::1]/a', 'https://private.ts.net/a', 'https://127.0.0.1.nip.io/',
                     ITEM + '?password=bad', ITEM + '?api_key=bad', ITEM + '?%74oken=bad',
                     ITEM + '?session=bad', ITEM + '?email=name%40example.org', ITEM + '?q=private',
                     ITEM + '#access_token=bad', ITEM + '/reset/abc', ITEM + '/%2574oken/bad',
                     ITEM + '/demo%40example.org', ITEM + '?sku=A&sku=B', ITEM + '%0A']:
            with self.subTest(link=link):
                job = self.check_link('Please check ' + link)
                self.assertEqual(job['web']['status'], 'skipped')
                self.assertTrue(job['web']['query'], 'Skipped turns must suppress tool fallback')
                self.assertEqual(job['sources'], [])
                self.assertNotIn(link, json.dumps(job))
        self.request.assert_not_called()
        self.ocr.assert_not_called()

    def test_offline_nonrequests_code_email_and_mixed_links_are_local(self):
        for text in ['Offline only, check ', 'Never go online to read ', 'Read without network access ',
                     'No internet. Check ', 'Do not click ', "Don't open this listing ",
                     'Review without opening the web page ', 'Geen internet, lees ', 'Ohne Internet, prüfe ',
                     'This is an example URL ', 'Please rewrite this message with ', 'curl ',
                     'The terminal says read ', 'From: Example\nSubject: check this listing\n',
                     'Here is an example link ', '> Please check ', 'Read this code:\n```\n',
                     'Check https://user:pass@store.example.org/ and ', 'Check ' + DOC + ' ' + DOC + ' ' + DOC + ' ']:
            with self.subTest(text=text):
                job = self.check_link(text + ITEM)
                self.assertEqual(job['web']['status'], 'skipped')
                self.assertFalse(job['sources'])
        self.request.assert_not_called()

    def test_each_redirect_rechecked_no_link_crawl_and_no_query_disclosure(self):
        for other in ['http://other.example.org/', 'https://192.168.3.2/', DOC + '?q=user',
                      DOC + '?password=no', DOC + '/login', DOC + '/consent']:
            self.request.reset_mock()
            self.request.return_value = (other, None)
            job = self.check_link(ITEM)
            self.assertEqual(job['web']['status'], 'unavailable')
            self.assertEqual(self.request.call_count, 1)
        self.request.reset_mock()
        self.request.side_effect = [(DOC, None), ('text/html', MANUAL)]
        job = self.check_link('Read this page for my project gamma99 ' + ITEM)
        self.assertEqual([call.args[0] for call in self.request.call_args_list], [ITEM, DOC])
        self.assertEqual(job['sources'][0]['url'], DOC)
        self.assertNotIn('gamma99', json.dumps(job))

    def test_bounded_parallel_retrieval_and_challenge(self):
        def responder(url, *_):
            if url == ITEM:
                return 'text/html', AD
            if url == DOC:
                return 'text/html', MANUAL
            return 'text/html', '<title>Just a moment</title><p>Please enable cookies to continue reading.</p>'
        self.request.side_effect = responder
        job = self.check_link('Compare ' + DOC + ' and ' + ITEM + ' with ' + DOC + '/third')
        self.assertEqual([row['url'] for row in job['sources']], [DOC, ITEM])
        self.assertEqual(job['web']['sites'], 2)
        self.assertEqual(job['web']['pages'], 2)

    def test_outage_and_cancellation(self):
        with self.assertRaises(InterruptedError):
            links.research(ITEM, {'cancel': True})
        self.request.assert_not_called()
        self.request.side_effect = OSError('network unavailable')
        self.assertEqual(self.check_link(ITEM)['web']['status'], 'unavailable')
        gate = threading.Event()
        self.request.side_effect = lambda *a: gate.wait(2) and ('text/html', AD)
        try:
            with patch.object(links, '_TIMEOUT', .03):
                job = self.check_link(ITEM)
                self.assertEqual(job['web']['status'], 'unavailable')
                self.assertFalse(job['sources'])
        finally:
            gate.set()


if __name__ == '__main__':
    unittest.main()
