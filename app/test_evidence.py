"""Synthetic, offline tests for search snapshots and reference formatting."""
import json
import re
import unittest
from unittest.mock import patch

from evidence import MAX_PROMPT, link_citations, normalize_sources, prompt_sources


URL = 'https://docs.example.org/guide?chapter=1&lang=en#details'
ROWS = [{'title': 'Guide', 'url': URL, 'text': 'First excerpt.'},
        {'title': 'Manual', 'url': 'https://example.com/manual', 'text': 'Second excerpt.',
         'kind': 'offline'}]


class SnapshotTests(unittest.TestCase):
    def test_round_trip_and_no_network(self):
        with patch('socket.getaddrinfo', side_effect=AssertionError('unexpected DNS')), \
                patch('socket.socket', side_effect=AssertionError('unexpected network')):
            rows = normalize_sources(ROWS)
            self.assertEqual(rows, [dict(ROWS[0], kind='search'), ROWS[1]])
            saved = json.loads(json.dumps(rows))
            self.assertEqual(normalize_sources(saved), rows)
            self.assertEqual(prompt_sources(saved), prompt_sources(rows))
            self.assertIn('href=', link_citations('[1]', saved))
        self.assertNotIn('kind', ROWS[0])

    def test_legacy_and_cutoff(self):
        old = '[1] Guide\n' + URL + '\nFirst excerpt.\n\n[2] Manual\nhttps://example.com/manual\nSecond excerpt.'
        rows = normalize_sources(old)
        self.assertEqual([r['url'] for r in rows], [r['url'] for r in ROWS])
        self.assertEqual(rows[1]['text'], 'Second excerpt.')
        self.assertEqual(normalize_sources(old.replace('\n', '\r\n')), rows)
        self.assertEqual(normalize_sources(old.split('/manual')[0]), rows[:1])
        self.assertEqual(normalize_sources(old.replace('[2]', '[3]')), rows[:1])
        self.assertEqual(normalize_sources(old.replace(URL, 'http://localhost/')), [])
        self.assertEqual(normalize_sources('[1] Empty\n' + URL + '\n')[0]['text'], '')

    def test_whole_links_and_bounded_prompt(self):
        long_url = 'https://' + 'a' * 52 + '.example.org/' + 'b' * 1900
        rows = normalize_sources([dict(title='T' * 2000, url=long_url, text='S' * 3000)] * 12)
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(r['url'] == long_url for r in rows))
        prompt = prompt_sources(rows)
        self.assertLessEqual(len(prompt), MAX_PROMPT)
        self.assertNotIn(long_url, prompt)
        self.assertEqual(re.findall(r'^\[(\d+)\]', prompt, re.M), list(map(str,range(1,11))))
        self.assertEqual(normalize_sources([{'url': long_url + 'x' * 500}]), [])
        self.assertIn('[2] offline', prompt_sources(ROWS))
        self.assertIn('Second excerpt.', prompt_sources(ROWS))

    def test_reject_unsafe_destinations(self):
        for url in [
                'javascript:alert(1)', 'data:text/html,test', 'file:///tmp/test', '/file?id=1',
                '//example.org/x', 'http://example.org/', 'https://', 'https://localhost:443/',
                'https://box.local/', 'https://machine/', 'https://demo.lan/', 'https://home.arpa/',
                'https://127.0.0.1/', 'https://127.1/', 'https://0177.0.0.1/', 'https://0x7f000001/',
                'https://2130706433/', 'https://10.0.0.10/', 'https://169.254.169.254/',
                'https://100.64.5.8/', 'https://[::1]/', 'https://[fc00::1]/',
                'https://[::ffff:127.0.0.1]/', 'https://127.0.0.1.nip.io/',
                'https://u:pw@example.org/', 'https://u@example.org/', 'https://@example.org/',
                'https://example.org/?access_token=fake', 'https://example.org/#api%5Fkey=fake',
                'https://example.org:8080/', 'https://[oops/', 'https://bad-.example.com/',
                'https://example.org/%0a', 'https://example.org/%00', 'https://example.org/%5c',
                'https://example.org/\nabc', 'https://example.org/\u202e', 'https://example.org/%zz',
                'https://example.org/"><script>', 'https://example.org\\@localhost/',
                'https://example.org/%E2%80%AE', ' https://example.org/']:
            with self.subTest(url=url):
                self.assertEqual(normalize_sources([{'url': url}]), [])
                self.assertEqual(link_citations('[1]', [{'url': url}]), '[1]')

    def test_bad_types_and_text_cleaning(self):
        for bad in (None, True, 8, {}, [False, {}, {'url': 1}], 'pasted personal note'):
            self.assertEqual(normalize_sources(bad), [])
            self.assertEqual(prompt_sources(bad), '')
        row = normalize_sources([dict(url=URL, title='\x00', text='A\tB\nC\u202eD',
                                      kind='not a kind', extra='ignored')])[0]
        self.assertEqual(row, {'url': URL, 'title': 'docs.example.org', 'text': 'A B C D',
                               'kind': 'search'})
        url = 'https://Docs.Example.org:443/é?q=test%20entry'
        self.assertEqual(normalize_sources([{'url': url}])[0]['url'], url)


class CitationTests(unittest.TestCase):
    def test_visible_references_only(self):
        html = ('<p title="[1]">A &amp; B [1][2], then [8] and [0].</p>\n'
                '<p>Quoted &lt;tag&gt; [2].</p><!-- [1] -->')
        linked = link_citations(html, ROWS)
        self.assertEqual(linked.count('class="citation"'), 3)
        self.assertIn('href="https://docs.example.org/guide?chapter=1&amp;lang=en#details"', linked)
        self.assertIn('rel="noreferrer noopener"', linked)
        self.assertIn('then [8] and [0]', linked)
        self.assertIn('title="[1]"', linked)
        self.assertIn('<!-- [1] -->', linked)
        self.assertEqual(link_citations(linked, ROWS), linked)
        self.assertEqual(re.sub(r'<a class="citation" [^>]+>(\[\d\])</a>', r'\1', linked), html)

    def test_skip_existing_links_code_and_graphics(self):
        html = ('<a href="https://example.org/"><strong>[1]</strong></a>'
                '<code>[1]</code><pre><code>[1]</code> [1]</pre>'
                '<svg viewBox="0 0 20 20"><text>[1]</text></svg><kbd>[1]</kbd>'
                '<math><mi>[1]</mi></math>')
        self.assertEqual(link_citations(html, ROWS), html)
        self.assertEqual(link_citations(html + '<p>[1]</p>', ROWS).count('class="citation"'), 1)

    def test_source_data_never_injected(self):
        rows = [dict(url="https://example.org/abc'def?t=1&b=2", title='<img src=x>',
                     text='<script>never()</script>')]
        linked = link_citations('<p>See [1].</p>', rows)
        self.assertNotIn('<img', linked)
        self.assertNotIn('<script', linked)
        self.assertIn('abc&#x27;def?t=1&amp;b=2', linked)
        self.assertEqual(link_citations('<p>[1]</p>', []), '<p>[1]</p>')
        self.assertLessEqual(link_citations('[1]' * 10000, ROWS).count('class="citation"'), 128)


if __name__ == '__main__':
    unittest.main()
