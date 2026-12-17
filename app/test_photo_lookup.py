"""Offline fixtures only. No person photos, network traffic or model calls."""
import base64
from io import BytesIO
import json
import threading
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from PIL import Image

import photo_lookup as photos


# A fixed one-pixel PNG tests file validation and the tracking-pixel guard.
_PIXEL = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
_URL = 'https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a8/Example_hall.jpg/960px-Example_hall.jpg'


def statement(prop, value, rank='normal'):
    return {'rank': rank, 'mainsnak': {'property': prop, 'snaktype': 'value',
                                       'datavalue': {'value': value}}}


def hit(qid='Q123', text='Example Hall', kind='label', lang='en'):
    return {'id': qid, 'match': {'text': text, 'language': lang, 'type': kind}}


def entity(qid='Q123', kind='Q5', title='Example Hall'):
    return {'id': qid, 'sitelinks': {'enwiki': {'title': title}},
            'claims': {'P31': [statement('P31', {'id': kind})],
                       'P18': [statement('P18', 'Example hall.jpg')]}}


def commons():
    info = {'thumburl': _URL + '?utm_source=example#discard', 'mime': 'image/jpeg',
            'extmetadata': {'Artist': {'value': '<a href="https://invalid.example/">A. Photographer</a>'},
                            'LicenseShortName': {'value': 'CC BY 4.0'}}}
    return {'query': {'pages': [{'ns': 6, 'title': 'File:Example hall.jpg', 'imagerepository': 'local',
                                 'imageinfo': [info]}]}}


class PublicPhotoTests(unittest.TestCase):
    def setUp(self):
        self.search = [hit()]
        self.entities = {'Q123': entity()}
        self.commons = commons()
        self.page = self.commons['query']['pages'][0]
        self.info = self.page['imageinfo'][0]
        self.requests = []
        self.get = self.enterContext(patch.object(photos, '_fetch', side_effect=self.api))
        self.blob = self.enterContext(patch.object(photos, '_download', return_value=(b'validated', 'image/jpeg')))

    def api(self, url, state, *, types, limit):
        parsed = urlsplit(url)
        args = parse_qs(parsed.query)
        self.requests.append((parsed.hostname, args))
        self.assertIn(parsed.hostname, ('www.wikidata.org', 'commons.wikimedia.org'))
        self.assertEqual(types, ('application/json',))
        self.assertLessEqual(limit, 4_000_000)
        data = {'wbsearchentities': {'search': self.search},
                'wbgetentities': {'entities': self.entities}, 'query': self.commons}
        return 'application/json', json.dumps(data[args['action'][0]])

    def test_exact_match_one_source_no_tracking_or_chat_content(self):
        photo = photos.lookup('  example Hall ', {'private': 'do not transmit'})
        self.assertEqual(photo, photos.Photo(b'validated', 'image/jpeg', 'Example Hall',
            'https://commons.wikimedia.org/wiki/File:Example_hall.jpg', 'A. Photographer · CC BY 4.0'))
        self.assertEqual(len(self.requests), 3)
        self.assertNotIn('do not transmit', str(self.requests))
        self.blob.assert_called_once()
        self.assertEqual(self.blob.call_args.args[0], _URL)

    def test_multiple_people_ambiguous_even_with_primary_title(self):
        self.search.append(hit('Q234'))
        self.entities['Q234'] = entity('Q234', title='Example Hall (writer)')
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.blob.assert_not_called()

    def test_distinguishes_landmark_from_namesake_artwork(self):
        self.search.append(hit('Q234'))
        self.entities = {'Q123': entity(kind='Q839954'), 'Q234': entity('Q234', 'Q3305213', 'Example Hall (art)')}
        self.assertIsNotNone(photos.lookup('Example Hall', {}))
        self.entities['Q234']['sitelinks'] = self.entities['Q123']['sitelinks']
        self.assertIsNone(photos.lookup('Example Hall', {}))

    def test_disambiguation_inexact_name_and_unverified_alias(self):
        self.entities['Q123'] = entity(kind='Q4167410')
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.entities['Q123'] = entity(title='Another Name')
        self.assertIsNone(photos.lookup('Example', {}))
        self.search = [hit(kind='alias')]
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.blob.assert_not_called()

    def test_language_hint_and_english_fallback(self):
        name = 'قاعة المثال'
        self.search = [hit(text=name, lang='ar')]
        self.entities['Q123'] = entity(title=name)
        def local_then_fallback(url, *args, **kwargs):
            result = self.api(url, *args, **kwargs)
            return ('application/json', '{"search":[]}') if 'language=ar' in url else result
        self.get.side_effect = local_then_fallback
        self.assertEqual(photos.lookup(name, {}).title, name)
        self.assertEqual([args['language'][0] for _, args in self.requests if 'language' in args], ['ar', 'en'])

    def test_script_markup_and_non_photographic_claims_fail_closed(self):
        claims = self.entities['Q123']['claims']
        for values in ([], [statement('P18', 'Example hall.jpg', 'deprecated')],
                       [statement('P18', 'Logo.svg')], [statement('P18', 'https://host/path.jpg')]):
            claims['P18'] = values
            self.assertIsNone(photos.lookup('Example Hall', {}))
        claims['P18'] = [statement('P18', 'Example hall.jpg')]
        self.info['extmetadata']['ImageDescription'] = {'value': 'An engraving of the subject'}
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.blob.assert_not_called()

    def test_reject_foreign_mismatched_nonlocal_or_active_content(self):
        for url in ('https://127.0.0.1/x', 'https://thumb.wikimedia.org.other.example/img.jpg',
                    _URL.replace('https:', 'http:'), _URL.replace('Example_hall', 'Unrelated'),
                    _URL.replace('960px-', '960px-..%2f'), _URL.replace('thumb.', 'x@thumb.')):
            self.info['thumburl'] = url
            self.assertIsNone(photos.lookup('Example Hall', {}))
        self.info['thumburl'] = _URL
        self.info['mime'] = 'image/svg+xml'
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.info['mime'] = 'image/jpeg'
        self.page['title'] = 'File:Unrelated.jpg'
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.page['title'] = 'File:Example hall.jpg'
        self.page['imagerepository'] = 'other'
        self.assertIsNone(photos.lookup('Example Hall', {}))
        self.blob.assert_not_called()

    def test_small_photos_get_the_same_checked_original(self):
        src='https://upload.wikimedia.org/wikipedia/commons/a/a8/Example_hall.jpg'
        self.info.update(thumburl=src,url=src)
        self.assertIsNotNone(photos.lookup('Example Hall',{}))
        self.blob.assert_called_once()
        self.assertEqual(self.blob.call_args.args[0],src)
        self.info['url']=src.replace('Example','Other')
        self.assertIsNone(photos.lookup('Example Hall',{}))
        self.info.update(thumburl=self.info['url'])
        self.assertIsNone(photos.lookup('Example Hall',{}))
        self.blob.assert_called_once()

    def test_preflight_invalid_or_cancelled(self):
        for name in ('', ' ', None, 'foo\nbar', 'a' * 161, 'https://example.com', 'x|y', 'a@b.test'):
            self.assertIsNone(photos.lookup(name, {}))
        self.assertIsNone(photos.lookup('Example Hall', {'cancel': True}))
        self.get.assert_not_called()

    def test_reject_redirect_or_malformed_api(self):
        for response in [('https://127.0.0.1/no', None), ('application/json', 'wrong'),
                         ('application/json', '{"search":[null]}')]:
            self.get.side_effect = None
            self.get.return_value = response
            before = self.get.call_count
            self.assertIsNone(photos.lookup('Example Hall', {}))
            self.assertEqual(self.get.call_count, before + 1)
        self.blob.assert_not_called()

    def test_timeout_and_cancel_in_flight(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                job, finish, done = {}, threading.Event(), threading.Event()
                def stalled(*args, **kwargs):
                    if cancel:
                        job['cancel'] = True
                    finish.wait(2)
                    done.set()
                    return 'application/json', '{}'
                self.get.side_effect = stalled
                try:
                    with patch.object(photos, '_TIMEOUT', 3 if cancel else .05):
                        start = time.monotonic()
                        self.assertIsNone(photos.lookup('Example Hall', job))
                        self.assertLess(time.monotonic() - start, 1)
                finally:
                    finish.set()
                    self.assertTrue(done.wait(1))
        self.blob.assert_not_called()


class ImageTransportTests(unittest.TestCase):
    def test_decode_and_reencode_without_trailing_content(self):
        self.assertIsNone(photos._sanitize(_PIXEL, 'image/png'))
        self.assertIsNone(photos._sanitize(b'<svg/>', 'image/svg+xml'))
        with patch.object(photos, '_MIN_EDGE', 1):
            data, mime = photos._sanitize(_PIXEL + b'TRACKING_DATA', 'image/png')
            self.assertEqual(mime, 'image/png')
            self.assertNotIn(b'TRACKING_DATA', data)
            with Image.open(BytesIO(data)) as decoded:
                self.assertEqual(decoded.format, 'PNG')
                self.assertEqual(decoded.info, {})
                decoded.verify()
        with self.assertRaises(OSError):
            photos._sanitize(_PIXEL, 'image/jpeg')
        with self.assertRaises(OSError):
            photos._sanitize(b'<svg/>', 'image/png')

    def test_no_private_dns_connections(self):
        state = {'deadline': time.monotonic() + 1, 'job': {}}
        with patch.object(photos.socket, 'getaddrinfo', return_value=[
                (photos.socket.AF_INET, 1, 6, '', ('127.0.0.1', 443))]), patch.object(photos.socket, 'socket') as sock:
            with self.assertRaises(ValueError):
                photos._download(_URL, state)
            sock.assert_not_called()

    def test_rate_limit_cooldown_shared_without_retry_beyond_deadline(self):
        state = {'deadline': time.monotonic() + 1, 'job': {}, 'retry_after': '60'}
        with patch.object(photos, '_NOT_BEFORE', 0), \
                patch.object(photos, '_read', side_effect=ConnectionResetError) as read:
            with self.assertRaises(TimeoutError):
                photos._download(_URL, state)
            with self.assertRaises(TimeoutError):
                photos._download(_URL, dict(state, retried=False))
            read.assert_called_once()
            self.assertGreater(photos._NOT_BEFORE - time.monotonic(), 58)

    def test_temporary_failure_retries_once_only(self):
        state = {'deadline': time.monotonic() + 1, 'job': {}}
        with patch.object(photos, '_NOT_BEFORE', 0), patch.object(photos, '_wait_seconds', return_value=0), \
                patch.object(photos, '_read', side_effect=ConnectionResetError) as read:
            with self.assertRaises(ConnectionResetError):
                photos._download(_URL, state)
            self.assertEqual(read.call_count, 2)
        self.assertEqual(photos._wait_seconds(''), 5)
        self.assertEqual(photos._wait_seconds('17'), 17)

    def test_http_status_body_and_size_bounds(self):
        state = {'deadline': time.monotonic() + 3, 'job': {}}
        response = MagicMock()
        with patch.object(photos.web_pages, '_addresses', return_value=[(photos.socket.AF_INET, '1.1.1.1')]), \
                patch.object(photos.socket, 'socket'), patch.object(photos.ssl, 'create_default_context'), \
                patch.object(photos, 'HTTPResponse') as request:
            request.return_value.__enter__.return_value = response
            headers = {'Content-Type': 'image/png'}
            response.getheader.side_effect = headers.get
            response.length = 0
            for status, mime, size in [(302, 'image/png', '22'), (200, 'image/svg+xml', '22'),
                                       (200, 'image/png', str(photos._MAX_BYTES + 1))]:
                response.status = status
                headers.update({'Content-Type': mime, 'Content-Length': size})
                self.assertIsNone(photos._download(_URL, state))
            response.read.assert_not_called()
            headers.pop('Content-Length')
            response.read.return_value = _PIXEL
            with patch.object(photos, '_MAX_BYTES', len(_PIXEL) - 1):
                self.assertIsNone(photos._download(_URL, state))
            response.read.assert_called_once_with(len(_PIXEL))
            with patch.object(photos, '_MIN_EDGE', 1):
                self.assertEqual(photos._download(_URL, state)[1], 'image/png')


if __name__ == '__main__':
    unittest.main()
