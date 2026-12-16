"""Public search tests with local synthetic responses. No live network is used."""
import io
import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import web_search as w


def organic(title, url, text, cls=''):
    return (f'<div class="result {cls}"><a class="result__a" href="{url}">{title}</a>'
            f'<div class="result__snippet">{text}</div></div>').encode()


def api(*items):
    return json.dumps({'results': list(items)}).encode()


class Raw(io.BytesIO):
    def read1(self, size, decode_content=False):
        return super().read1(size)


class Response:
    def __init__(self, content=b'', code=200, **headers):
        self.raw = Raw(content)
        self.status_code = code
        self.headers = {'Content-Type': 'text/html', **headers}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


class PublicSearch(unittest.TestCase):
    def setUp(self):
        cooldown = patch.object(w, '_COOLDOWN', {})
        cooldown.start()
        self.addCleanup(cooldown.stop)
        stop_net = patch('requests.adapters.HTTPAdapter.send', side_effect=AssertionError('unexpected network'))
        self.send = stop_net.start()
        self.addCleanup(stop_net.stop)

    def test_ddg_organic_dedupe_and_public_only(self):
        page = b''.join((
            organic('Saturn ad', 'https://ads.example.org/', 'Saturn', 'result--ad'),
            organic('Saturn &amp; rings', '//duckduckgo.com/l/?uddg=https%3A%2F%2Fscience.nasa.gov%2Fsaturn%2F%3Futm_source%3Ddemo', 'Saturn has <b>rings</b>.'),
            organic('Another Saturn result', 'https://science.nasa.gov/saturn/#details', 'Saturn rings'),
            organic('Saturn table', 'https://astro.example.org/planets', 'Rings of Saturn'),
            organic('Local Saturn', 'https://127.0.0.1/', 'Saturn rings'),
            organic('Legacy Saturn', 'http://example.org/', 'Saturn rings'),
            organic('Token', 'https://example.org/?token=test', 'Saturn rings'),
            organic('Sun', 'https://example.org/other', 'Photosphere'),
            organic('X', 'https://[malformed', 'Rings of Saturn'),
        ))
        with patch.object(w, '_get', return_value=page) as backend:
            rows = w.search('Saturn rings')
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['title'], 'Saturn & rings')
        self.assertEqual(rows[0]['url'], 'https://science.nasa.gov/saturn/')
        self.assertEqual(rows[0]['kind'], 'search')
        self.assertNotIn('<b>', rows[0]['text'])
        self.assertEqual(backend.call_count, 1)

    def test_html_fallback_uses_organic_results_only(self):
        page=b"""<table><tr><td><a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fcatalog.example.org%2Fitem">Travel adapter</a></td></tr>
        <tr><td class="result-snippet">European travel adapter comparison</td></tr>
        <tr><td><a class="result-link" href="https://invalid.example.org">Missing excerpt</a></td></tr></table>"""
        with patch.object(w, '_get', side_effect=lambda url,*a:page if url==w._LITE else b''):
            rows=w.search('travel adapter')
        self.assertEqual([x['url'] for x in rows],['https://catalog.example.org/item'])

    def test_providers_and_types(self):
        wiki = {'pages': [{'key': 'Blue_whale', 'title': 'Blue whale',
                           'excerpt': 'A <span class="searchmatch">blue whale</span> is a marine mammal.'}, None]}
        extra = api({'url': 'https://marine.example.edu/blue', 'title': 'Blue whale range', 'content': 'Blue whale data.'},
                    {'url': 'https://marine.example.edu/red', 'title': 'Cedar', 'content': 'Forest.'}, {})
        with patch.object(w, '_get', side_effect=[b'',b'', json.dumps(wiki).encode(), extra]) as get:
            result = w.search('blue whale')
        self.assertEqual([x.args[0] for x in get.call_args_list], [w._DDG, w._LITE, w._WIKI, w._MWMBL])
        self.assertEqual(len(result), 2)
        self.assertIn('https://en.wikipedia.org/wiki/Blue_whale', [r['url'] for r in result])
        for r in result:
            self.assertEqual(set(r), {'kind', 'url', 'text', 'title'})
            self.assertNotIn('<span', r['text'])

    def test_technical_routing_and_backoff(self):
        for tech, host in [('Python', 'stackoverflow.com'), ('Linux', 'unix.stackexchange.com')]:
            data = dict(backoff=12, items=[dict(title=f'{tech} examples', excerpt='one &amp; two', question_id=123)])
            with patch.object(w, '_get', side_effect=[b'', b'', json.dumps(data).encode(), b'']) as get:
                rows = w.search(tech)
            self.assertEqual(get.call_args_list[2].args[0], w._STACK)
            self.assertEqual(urlsplit(rows[0]['url']).hostname, host)
            self.assertEqual(rows[0]['text'], 'one & two')
            self.assertGreater(w._COOLDOWN[w._STACK], time.monotonic())

    def test_empty_offline_filters_and_limits(self):
        with patch.object(w, '_get', side_effect=w.requests.ConnectionError) as get:
            for text in ('', ' ', None, '?', 'x' * 351):
                self.assertEqual(w.search(text), [])
            for k in (0, -1, True):
                self.assertEqual(w.search('tea', limit=k), [])
                self.assertEqual(w.search('tea', timeout=k), [])
            get.assert_not_called()
            self.assertEqual(w.search('site:example.org tea'), [])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(w.search('tea'), [])
        with patch.object(w, '_get', return_value=b'{corrupt'):
            self.assertEqual(w.search('tea'), [])

    def test_rank_and_size_limits(self):
        source = [('Violet ' + str(i) + 'x'*200, f'https://domain{i}.org/test', 'violet ' * 200)
                  for i in range(20)]
        rows = w._rank(source, ['violet'], 5)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(len(r['title']) <= 180 and len(r['text']) <= 550 for r in rows))
        self.assertEqual(w._rank([('How do', 'https://example.org/', 'how do you do')],
                                 ['install', 'python'], 5), [])

    def test_match_subject_not_generic_question_words(self):
        rows = [('Thermal cycle', 'https://other.example.org/', 'How does the thermal cycle work?'),
                ('Water cycle', 'https://climate.example.edu/', 'Water circulates in a cycle.')]
        q = 'How does the water cycle work?'
        self.assertEqual(w._subject(q), 'water cycle')
        self.assertEqual([r['title'] for r in w._rank(rows, w._words(q), 5, q)], ['Water cycle'])

    def test_transport(self):
        test = Response(b'harmless')
        self.send.side_effect = [test]
        self.assertEqual(w._get(w._DDG, {'q': 'snow'}, time.monotonic()+1), b'harmless')
        prepared = self.send.call_args.args[0]
        self.assertEqual(urlsplit(prepared.url).hostname, 'html.duckduckgo.com')
        self.assertNotIn('Authorization', prepared.headers)
        self.assertNotIn('Cookie', prepared.headers)
        self.assertEqual(self.send.call_args.kwargs['proxies'], {})
        self.assertTrue(self.send.call_args.kwargs['verify'])
        self.assertTrue(self.send.call_args.kwargs['stream'])

    def test_reject_redirect_size_encoding_and_challenge(self):
        for response in (Response(code=302, Location='https://example.org/'),
                         Response(b'X' * (w._MAX_BYTES+1)),
                         Response(b'X', **{'Content-Length': str(w._MAX_BYTES + 1)}),
                         Response(b'X', **{'Content-Encoding': 'gzip'}),
                         Response(b'X', **{'Content-Type': 'application/octet-stream'}),
                         Response(b'X', code=429, **{'Retry-After': '250'})):
            self.send.side_effect = [response]
            self.assertEqual(w._get(w._DDG, {'q': 'snow'}, time.monotonic()+1), b'')
        self.assertGreater(w._COOLDOWN[w._DDG], time.monotonic()+240)
        self.send.reset_mock()
        self.assertEqual(w._get(w._DDG, {'q': 'snow'}, time.monotonic()+1), b'')
        self.send.assert_not_called()

    def test_caller_deadline(self):
        release = threading.Event()
        done = threading.Event()
        def stalled(*args):
            release.wait(1)
            done.set()
            return b''
        with patch.object(w, '_get', side_effect=stalled):
            start = time.monotonic()
            try:
                self.assertEqual(w.search('planets', timeout=.08), [])
                self.assertLess(time.monotonic()-start, .55)
            finally:
                release.set()
                self.assertTrue(done.wait(1))

    def test_api_version_uses_specific_anchor(self):
        questions = json.dumps({'items': [
            dict(question_id=701, title='Python and Collection', excerpt='Collection elements'),
            dict(question_id='7/redirect', title='bad', excerpt='bad'),
            dict(question_id=-1, title='bad', excerpt='bad')]}).encode()
        target = 'https://docs.python.org/3/library/collection.html#collection.merge_items'
        links = [target, 'https://docs.python.org/3/library/collection.html#collection.other',
                 'https://docs.python.org/3/library/collection.html',
                 'https://127.0.0.1/docs/python/collection.merge_items',
                 'https://docs.example.org/redirect?url=https://docs.python.org/collection.merge_items',
                 'http://docs.python.org/collection.merge_items',
                 'https://docs.python.org/collection.merge_items?token=test',
                 'https://docs.python.org/library/other.html?highlight=collection.merge_items']
        answers = json.dumps({'items': [dict(question_id=701, score=15,
                             body=''.join(f'<a href="{u}">Source</a>' for u in links))]}).encode()
        with patch.object(w, '_get', side_effect=[b'', b'', questions, answers, b'']) as get:
            result = w.search('Is collection.merge_items available in Python 3.14?')
        self.assertEqual(get.call_args_list[2].args[1]['q'], 'collection.merge_items')
        self.assertEqual(get.call_args_list[3].args[0], w._ANSWERS + '701/answers')
        self.assertEqual([row['url'] for row in result], [target])
        self.assertIn('citation', result[0]['text'])
        self.assertEqual(w._symbol('Which Python version introduced the samplemodule module?'), 'samplemodule')

    def test_answers_require_relevant_public_documentation(self):
        questions = json.dumps({'items': [dict(question_id=31, title='Python sorting', excerpt='Sort list')]}).encode()
        ok = 'https://docs.python.org/howto/sorting.html'
        data = dict(items=[
            dict(question_id=31, score=4, body=f'<a href="{ok}">Sorting</a>'),
            dict(question_id=31, score=6, body='<a href="https://docs.example.org/java/sorting">Sort</a>'),
            dict(question_id=31, score=0, body='<a href="https://docs.python.org/howto/socket">Details</a>'),
            dict(question_id=31, score=-1, body='<a href="https://docs.python.org/howto/sorts">Sort</a>'),
            dict(question_id=32, score=2, body='<a href="https://docs.python.org/howto/sort">Sort</a>'),
            dict(question_id=[], score=3, body='ignored')], backoff=42)
        with patch.object(w, '_get', return_value=json.dumps(data).encode()):
            refs = w._cited_docs(questions, 'stackoverflow', 'How do I sort a list in Python?', time.monotonic()+2)
        self.assertEqual([r['url'] for r in refs], [ok])
        self.assertGreater(w._COOLDOWN[w._STACK], time.monotonic() + 40)

    def test_no_answer_lookup_after_deadline_or_backoff(self):
        questions = dict(items=[dict(question_id=4, title='Python')])
        with patch.object(w, '_get') as get:
            for body, seconds in [(questions, .01), (dict(questions, backoff=1), 2),
                                  (dict(questions, quota_remaining=0), 2),
                                  (dict(items=[dict(question_id='123', title='Test')]), 2)]:
                self.assertEqual(w._cited_docs(json.dumps(body).encode(), 'stackoverflow',
                                               'Python list', time.monotonic()+seconds), [])
            get.assert_not_called()
