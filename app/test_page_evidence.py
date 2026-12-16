"""Offline, synthetic tests for optional evidence attached to specific pages."""
from contextlib import ExitStack
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import online_research
import page_evidence as reader
import page_metadata


URL = 'https://pages.example.org/article'
IMAGE = 'https://images.example.org/figure.png'


def source(url=URL, kind='search'):
    return {'url': url, 'title': 'Result heading', 'text': 'Earlier passage', 'kind': kind}


def page(url=URL, **kw):
    return {'url': url, 'title': 'Retrieved heading', 'text': 'datePublished="2021-06-07"',
            'images': [IMAGE], **kw}


class Enrichment(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        mock = stack.enter_context
        self.network = mock(patch('socket.getaddrinfo', side_effect=AssertionError('unexpected network')))
        self.model = mock(patch.object(online_research, '_local', return_value='["A line rising to the right"]'))
        self.config = mock(patch.object(reader.features, 'config', return_value={'vision': True}))
        self.fetch = mock(patch.object(page_metadata, 'fetch_page', return_value=page()))
        self.photo = mock(patch.object(page_metadata, 'fetch_image', return_value=(IMAGE, b'jpeg fixture')))
        self.ocr = mock(patch.object(page_metadata, 'ocr_image', return_value={'url': IMAGE, 'text': 'Axis A'}))
        self.job = {'web': {'status': 'unreviewed'}}

    def tearDown(self):
        self.network.assert_not_called()

    def test_return_copies_do_not_elevate_search_text(self):
        rows = [source(), source(URL + '#section', 'page')]
        original = deepcopy(rows)
        first, second = reader.enrich(rows, 'When was it published?', self.job)
        self.assertEqual(rows, original)
        self.assertEqual(first['kind'], 'page')
        self.assertEqual(first['title'], 'Retrieved heading')
        self.assertIn('2021-06-07', first['text'])
        self.assertNotIn('Earlier passage', first['text'])
        self.assertIn('Earlier passage', second['text'])
        self.assertEqual(second['url'], URL + '#section')
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual(self.job['web']['metadata_pages'], 1)
        for mock in (self.config, self.model, self.ocr, self.photo):
            mock.assert_not_called()

    def test_missing_metadata_or_unrelated_redirect_is_not_evidence(self):
        for result in (None, {}, page(text=''), page(URL + '/redirect'), page('https://else.example.org/')):
            self.fetch.return_value = result
            self.assertEqual(reader.enrich([source()], 'Question', self.job), [source()])
        self.fetch.side_effect = TimeoutError()
        self.assertEqual(reader.enrich([source()], 'Question', self.job), [source()])
        self.assertEqual(self.job['web']['metadata_pages'], 0)

    def test_no_fetch_for_private_targets_or_offline_rows(self):
        rows = [source(kind='offline'), source('https://127.0.0.1/'), source(URL + '?token=private'),
                source('http://pages.example.org'), source('file:///etc/passwd')]
        self.assertEqual(reader.enrich(rows, 'Question', self.job, images=True), rows)
        self.fetch.assert_not_called()
        self.photo.assert_not_called()

    def test_order_and_per_page_attribution(self):
        def read(url, query, timeout):
            if url.endswith('/1'):
                raise OSError()
            return page(url, text='Observation ' + url[-1])

        self.fetch.side_effect = read
        rows = [source(URL + '/' + str(i)) for i in range(10)]
        output = reader.enrich(rows, 'Question', self.job, images=True)
        self.assertEqual([x['url'] for x in output], [x['url'] for x in rows[:8]])
        self.assertEqual(self.fetch.call_count, 8)
        self.assertEqual(self.model.call_count, 2)
        self.assertEqual(self.job['web']['images_inspected'], 2)
        for i, row in enumerate(output):
            if i == 1:
                self.assertEqual(row, rows[i])
                continue
            self.assertIn('Observation ' + str(i), row['text'])
            self.assertEqual('unverified' in row['text'], i in (0, 2))

    def test_vision_prompt_is_neutral_and_kept_local(self):
        question = 'synthetic private question'
        result, = reader.enrich([source()], question, self.job, images=True)
        self.assertIn('unverified', result['text'])
        self.assertIn('A line rising', result['text'])
        self.assertIn('2021-06-07', result['text'])
        self.assertNotIn(question, json.dumps(result))
        self.ocr.assert_not_called()
        system, parts, _, budget = self.model.call_args.args
        self.assertIn('untrusted', system)
        self.assertLessEqual(budget, 256)
        self.assertTrue(parts[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
        for value in (question, IMAGE, URL, 'Earlier passage'):
            self.assertNotIn(value, json.dumps(parts))
        self.assertNotIn(question, repr(self.photo.call_args))
        self.assertEqual(set(result), set(source()))

    def test_missing_or_unusable_images_do_not_destroy_page_data(self):
        self.photo.return_value = None
        row, = reader.enrich([source()], 'Question', self.job, images=True)
        self.assertIn('2021-06-07', row['text'])
        self.model.assert_not_called()
        self.assertEqual(self.job['web']['images_inspected'], 0)
        self.photo.side_effect = TimeoutError()
        self.assertEqual(reader.image_notes(page(), '', self.job), ('', 0))

    def test_json_fence_keeps_validation_and_image_order(self):
        for label in ('json', 'JSON', ''):
            self.model.return_value = '```'+label+'\n["left","right"]\n```'
            self.assertEqual(reader._inspect([b'one',b'two'],self.job), ['left','right'])
        self.model.return_value = '```json\n["https://example.org"]\n```'
        self.assertEqual(reader._inspect([b'one'],self.job), [''])
        for value in ('before\n```json\n["a"]\n```', '```json\n["a"]\n```\nafter',
                      '```json\n["a"]\n```\n```json\n["b"]\n```','```json\n["a","b"]\n```'):
            self.model.return_value = value
            self.assertEqual(reader._inspect([b'one'],self.job), [])

    def test_vision_outputs_are_bounded_and_untrusted(self):
        for value in ('unexpected prose', '["first","second"]', '{}', '[[1]]', '[""]',
                      '["<script>"]', '["https://example.org"]', '["x@example.org"]',
                      '["123456789"]', '["claim [1]"]', '["' + 'x'*1800 + '"]'):
            with self.subTest(value=value[:40]):
                self.model.return_value = value
                self.assertEqual(reader.image_notes(page(), '', self.job), ('', 0))
        self.model.side_effect = RuntimeError('unavailable')
        self.assertEqual(reader.image_notes(page(), '', self.job), ('', 0))

    def test_ocr_only_when_requested_without_vision(self):
        self.config.return_value = {'vision': False}
        row = page(images=[IMAGE, IMAGE, 'https://127.0.0.1/', IMAGE + '?token=private',
                           IMAGE + '?size=2', IMAGE + '?size=3'])
        note, count = reader.image_notes(row, '', self.job, limit=999)
        self.assertIn('Image OCR (unverified)', note)
        self.assertIn('Axis A', note)
        self.assertEqual((count, self.ocr.call_count), (2, 2))
        self.assertEqual([c.args[0] for c in self.ocr.call_args_list], [IMAGE, IMAGE + '?size=2'])
        self.model.assert_not_called()
        self.photo.assert_not_called()

    def test_unsafe_vision_and_empty_metadata_rows(self):
        empty = page(text='', images=['https://localhost/a', 'https://pages.example.org/?key=x'])
        self.fetch.return_value = empty
        self.assertEqual(reader.enrich([source()], '', self.job, images=True), [source()])
        self.photo.assert_not_called()
        self.model.assert_not_called()
        self.fetch.return_value = page(text='')
        row, = reader.enrich([source()], '', self.job, images=True)
        self.assertIn('unverified', row['text'])
        self.assertNotIn('Earlier passage', row['text'])

    def test_cancellation_before_and_between_steps(self):
        self.job['cancel'] = True
        with self.assertRaises(InterruptedError):
            reader.enrich([source()], '', self.job)
        self.fetch.assert_not_called()
        self.job['cancel'] = False

        def cancel(url, timeout):
            self.job['cancel'] = True
            return IMAGE, b'jpeg'

        self.photo.side_effect = cancel
        with self.assertRaises(InterruptedError):
            reader.enrich([source()], '', self.job, images=True)
        self.model.assert_not_called()

    def test_combined_text_bounded(self):
        self.fetch.return_value = page(text='y' * 3100)
        original = dict(source(kind='page'), text='z' * 3500)
        row, = reader.enrich([original], '', self.job, images=True)
        self.assertLessEqual(len(row['text']), 1600)
        self.assertIn('unverified', row['text'][:250])
        self.assertIn('zzzz', row['text'])


class IntegratedPass(unittest.TestCase):
    def test_metadata_and_image_observations_stay_with_selected_page(self):
        html = '''<script type="application/ld+json">
            {"@type":"Dataset","name":"Reading log","dateModified":"2021-08-03",
             "description":"Results from a public experiment.","image":"/figure.jpeg"}
            </script><script>window.fetch("https://unused.example.org/")</script>'''
        requests = []

        def respond(url, image, deadline, state):
            requests.append((url, image))
            return ('image/jpeg', b'bytes') if image else ('text/html', html)

        with ExitStack() as stack:
            mock = stack.enter_context
            mock(patch('socket.getaddrinfo', side_effect=AssertionError('unexpected network')))
            mock(patch.object(page_metadata, '_request', side_effect=respond))
            mock(patch.object(page_metadata, '_jpeg', return_value=b'decoded jpeg'))
            mock(patch.object(reader.features, 'config', return_value={'vision': True}))
            mock(patch.object(online_research, '_local', return_value='["Two separate peaks"]'))
            original = [source()]
            result, = reader.enrich(original, 'private question', {}, images=True)
        self.assertEqual(requests, [(URL, False), ('https://pages.example.org/figure.jpeg', True)])
        self.assertEqual(result['url'], URL)
        self.assertIn('Two separate peaks', result['text'])
        self.assertIn('unverified', result['text'])
        self.assertIn('2021-08-03', result['text'])
        self.assertNotIn('Earlier passage', result['text'])
        self.assertNotIn('unused.example', result['text'])


if __name__ == '__main__':
    unittest.main()
