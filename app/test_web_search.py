"""Provider-independent search fixtures. No live network, third-party accounts or local chat data."""
import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import web_search as w


HTML = dict(endpoint='https://find.example.com/web', format='html', row='.result:not(.ad)',
            link='a.hit[href]', snippet='.summary', exclude='.sponsored', link_parameter='destination')
TABLE = dict(endpoint='https://table.example.com/web', format='html', row='tr', link='a.hit[href]',
             following_row=True, snippet='.summary')
JSON = dict(endpoint='https://api.example.com/results', format='json', results='items',
            title='name', url='link', snippet='summary', parameter='term')
RSS = dict(endpoint='https://feeds.example.com/find?format=rss', format='rss')


def organic(title, url, text, cls=''):
    return (f'<div class="result {cls}"><a class="hit" href="{url}">{title}</a>'
            f'<div class="summary">{text}</div></div>')


class PublicSearch(unittest.TestCase):
    def setUp(self):
        config = patch.object(w, '_providers', return_value=[HTML, TABLE, JSON, RSS])
        self.providers = config.start()
        self.addCleanup(config.stop)
        cooldown = patch.object(w, '_COOLDOWN', {})
        cooldown.start()
        self.addCleanup(cooldown.stop)
        network = patch.object(w.web_pages, '_get', return_value=('text/html', ''))
        self.send = network.start()
        self.addCleanup(network.stop)

    def test_organic_dedupe_and_public_only(self):
        page = ''.join((
            organic('Violet ad', 'https://ads.example.org/', 'Violet light', 'ad'),
            organic('Violet &amp; light', '//find.example.com/go?destination=https%3A%2F%2Fexample.org%2Fviolet%2F%3Futm_source%3Ddemo', 'Violet <b>light</b>'),
            organic('Violet light duplicate', 'https://example.org/violet#terms', 'Violet light'),
            organic('Violet light local', 'https://localhost/a', 'Violet light'),
            organic('Violet token', 'https://example.org/?token=test', 'Violet light'),
            organic('Unrelated', 'https://example.org/other', 'Photosphere'),
            organic('X', 'https://[malformed', 'Violet light'),
        ))
        self.providers.return_value = [HTML]
        self.send.return_value = ('text/html', page)
        rows = w.search('Violet light')
        self.assertEqual(rows, [dict(title='Violet & light', url='https://example.org/violet/',
                                     kind='search', text='Violet light')])

    def test_configurable_table_markup(self):
        table = '''<table><tr><td><a class="hit" href="https://catalog.example.org/item">Travel adapter</a></td></tr>
        <tr><td class="summary">European travel adapter comparison</td></tr>
        <tr><td><a class="hit" href="https://invalid.example.org">Missing excerpt</a></td></tr></table>'''
        self.providers.return_value = [TABLE]
        self.send.return_value = ('text/html', table)
        self.assertEqual([x['url'] for x in w.search('travel adapter')], ['https://catalog.example.org/item'])

    def test_json_and_rss_fallback(self):
        payload = {'items': [{'link': 'https://example.org/item', 'name': 'Paper lantern',
                              'summary': 'Paper lantern how-to.'}, None, {'link': 'javascript:alert(1)'}]}
        feed = '''<rss><channel><item><title>History of paper lanterns</title>
        <link>https://example.edu/paper-lantern</link>
        <description>Paper &lt;b&gt;lantern&lt;/b&gt; history.</description></item></channel></rss>'''
        self.send.side_effect = [OSError(), ('text/html', ''), ('application/json', json.dumps(payload)),
                                 ('text/xml', feed)]
        rows = w.search('paper lantern')
        self.assertEqual(len(rows), 2)
        self.assertEqual({row['kind'] for row in rows}, {'search'})
        self.assertNotIn('<b>', str(rows))
        self.assertIn('term=paper+lantern', self.send.call_args_list[2].args[0])
        self.assertIn('format=rss&q=paper+lantern', self.send.call_args_list[3].args[0])
        self.assertFalse(list(w._rows(RSS, '<!DOCTYPE x [<!ENTITY x "unsafe">]>' + feed)))

    def test_windowed_feed_is_discovery_only_and_unwraps_only_provider_links(self):
        window = {'start':'2026-03-01','end':'2026-03-30'}
        feed = dict(RSS, window_only=True, link_parameter='dest')
        self.providers.return_value = [feed]
        xml = '<rss><channel>'
        for link in ('http://feeds.example.com/go?dest=https%3A%2F%2Fpublisher.org%2Forbit',
                     'http://feeds.example.com/go?dest=https%3A%2F%2Flocalhost%2Forbit',
                     'https://other.example.net/document?dest=https%3A%2F%2Funrelated.org%2Forbit'):
            xml += ('<item><title>Solar cycle studies</title><link>'+link+'</link>'
                    '<description>Solar cycle research.</description><pubDate>Sat, 07 Mar 2026 10:00:00 GMT</pubDate></item>')
        self.send.return_value = ('text/xml',xml+'</channel></rss>')
        self.assertFalse(w.search('solar cycle',discovery=True))
        self.assertFalse(w.search('solar cycle',window=window))
        self.assertFalse(w.search('solar cycle',discovery=True,window=dict(window,start='bogus')))
        self.send.assert_not_called()
        rows = w.search('solar cycle',window=window,discovery=True)
        urls = [row['url'] for row in rows]
        self.assertIn('https://publisher.org/orbit',urls)
        self.assertNotIn('https://unrelated.org/orbit',urls)
        self.assertNotIn('localhost',str(urls))
        self.assertEqual(rows[0]['priority'],1)
        self.assertNotIn('published',rows[0])

    def test_window_reranks_full_discovery_pool_without_exposing_other_data(self):
        provider = dict(JSON, endpoint=JSON['endpoint']+'?index=pages&limit=5', published='stamp',
                        start_parameter='from',end_parameter='to',window_size_parameter='limit')
        self.providers.return_value = [provider]
        items = [dict(link=f'https://example{i}.org/solar', name=f'Solar cycle {i} report',
                      summary='Solar cycle research.',stamp='2023-01-15') for i in range(60)]
        items.extend([dict(link='https://current.example.org/paper',name='Solar cycles',
                           summary='Solar observations.',stamp='2026-03-08'),
                      dict(link='https://unrelated.example.org/paper',name='Discounts for March 2026',
                           summary='March 2026.',stamp='2026-03-08')])
        self.send.return_value = ('application/json',json.dumps({'items':items}))
        window = dict(start='2026-03-01',end='2026-03-30',other='private')
        row, = w.search('solar cycle March 2026',limit=1,discovery=True,window=window)
        self.assertEqual(row['url'],'https://current.example.org/paper')
        self.assertNotIn('published',row)
        self.assertEqual(parse_qs(urlsplit(self.send.call_args.args[0]).query),
                         {'term':['solar cycle March 2026'],'limit':['75'],'index':['pages'],
                          'from':['2026-03-01'],'to':['2026-03-30']})
        w.search('solar cycle',discovery=True)
        self.assertEqual(parse_qs(urlsplit(self.send.call_args.args[0]).query),
                         {'term':['solar cycle'],'index':['pages'],'limit':['5']})

    def test_no_topic_or_site_specific_overrides(self):
        endpoints = [p['endpoint'].split('?')[0] for p in (HTML, TABLE, JSON, RSS)]
        for query in ('Example.new_method() API version', 'Rivers and islands', 'Commercial product license',
                      'A district population 2024', 'Fine art materials'):
            self.send.reset_mock()
            self.assertEqual(w.search(query), [])
            urls = [call.args[0] for call in self.send.call_args_list]
            self.assertEqual([url.split('?')[0] for url in urls], endpoints)
            for url in urls:
                params = parse_qs(urlsplit(url).query)
                self.assertEqual(params.get('q') or params.get('term'), [query])

    def test_bounds_and_invalid_arguments(self):
        for text in ('', ' ', None, '?', 'x'*351):
            self.assertEqual(w.search(text), [])
        for k in (0, -1, True):
            self.assertEqual(w.search('tea', limit=k), [])
            self.assertEqual(w.search('tea', timeout=k), [])
        self.send.assert_not_called()
        self.send.return_value = ('application/json', '{bad')
        self.assertEqual(w.search('tea'), [])
        rows = [('Violet '+str(i)+'x'*200, f'https://domain{i}.org/test', 'violet '*200) for i in range(20)]
        found = w._rank(rows, ['violet'], 5)
        self.assertEqual(len(found), 5)
        self.assertTrue(all(len(r['title']) <= 180 and len(r['text']) <= 550 for r in found))

    def test_match_subject_not_generic_question_words(self):
        rows = [('Heat transfer', 'https://other.example.org/', 'How does the heat transfer work?'),
                ('Energy transfer', 'https://college.example.edu/', 'Energy transfer and propagation.')]
        q = 'How does energy transfer work?'
        self.assertEqual(w._subject(q), 'energy transfer')
        self.assertEqual([r['title'] for r in w._rank(rows, w._words(q), 5, q)], ['Energy transfer'])

    def test_generic_symbol_matching_across_all_provider_formats(self):
        target = 'https://manual.example.org/guide'
        table = ('<table><tr><td><a class="hit" href="' + target + '">Widget Member</a></td></tr>'
                 '<tr><td class="summary">Interface notes</td></tr></table>')
        data = json.dumps({'items': [{'link': target, 'name': 'WIDGET.MEMBER', 'summary': 'Interface notes'}]})
        feed = ('<rss><channel><item><title>widget_member</title><link>' + target +
                '</link><description>Interface notes</description></item></channel></rss>')
        for provider, body in [(HTML, organic('Widget.member()', target, 'Interface notes')),
                               (TABLE, table), (JSON, data), (RSS, feed)]:
            self.providers.return_value = [provider]
            self.send.return_value = ('unused', body)
            self.assertEqual([r['url'] for r in w.search('WIdget.MeMBer')], [target])

    def test_old_index_urls_and_missing_snippets_are_uncitable_leads_only(self):
        rows = [('Widget handbook', 'http://example.org/book', 'Stale content about widgets.'),
                ('Widget measurements', 'https://other.example.org/metrics', ''),
                ('Widget unsafe', 'http://user:pass@example.org/secret', 'Widget details'),
                ('Widget private', 'http://192.168.10.11/local', 'Widget data')]
        self.assertFalse(w._rank(rows, ['widget'], 8))
        found = w._rank(rows, ['widget'], 8, discovery=True)
        self.assertEqual({r['url'] for r in found},
                         {'https://example.org/book', 'https://other.example.org/metrics'})
        self.assertTrue(all(r['kind'] == 'lead' and not r['text'] for r in found))

    def test_redirect_never_followed_and_rate_limit_respected(self):
        self.providers.return_value = [HTML]
        self.send.return_value = ('https://unrelated.example.org/', None)
        self.assertEqual(w.search('violet'), [])
        self.assertEqual(self.send.call_count, 1)

        def limited(url, deadline, state, **kwargs):
            self.assertEqual(kwargs['limit'], w._MAX_BYTES)
            state.update(status=429, retry_after='250')
            raise ValueError('limited')
        self.send.side_effect = limited
        self.assertEqual(w.search('violet'), [])
        self.assertGreater(w._COOLDOWN[HTML['endpoint']], time.monotonic()+240)
        self.send.reset_mock()
        self.assertEqual(w.search('another topic'), [])
        self.send.assert_not_called()

    def test_deadline_and_cancellation(self):
        release = threading.Event()
        done = threading.Event()

        def stalled(*args, **kwargs):
            release.wait(1)
            done.set()
            return 'text/html', ''
        self.send.side_effect = stalled
        self.assertEqual(w.search('violet', cancel=lambda: True), [])
        self.send.assert_not_called()
        start = time.monotonic()
        try:
            self.assertEqual(w.search('violet', timeout=.08), [])
            self.assertLess(time.monotonic()-start, .6)
        finally:
            release.set()
            self.assertTrue(done.wait(1))


class Config(unittest.TestCase):
    def test_only_safe_configured_endpoints(self):
        bad = ['https://localhost/', 'https://127.0.0.1/', 'https://user:pass@example.org',
               'http://example.org/', 'https://example.org/?token=x', 'https://example.org/#foo']
        with patch.object(w, '_CONFIG') as config:
            config.is_symlink.return_value = False
            config.stat.return_value.st_size = 100
            config.read_text.return_value = json.dumps([HTML, *[dict(JSON, endpoint=x) for x in bad]])
            self.assertEqual(w._providers(), [HTML])
            config.read_text.return_value = '{bad'
            self.assertEqual(w._providers(), [])

    def test_operational_configuration(self):
        providers = w._providers()
        self.assertTrue(providers)
        self.assertTrue(all(p['format'] in w._TYPES and w._public_url(p['endpoint']) for p in providers))

class PacingTests(unittest.TestCase):
    def test_pacing_deadline_and_bad_settings(self):
        for interval in ('100','invalid',True):
            provider=dict(JSON,interval_ms=interval)
            with patch.object(w,'_NEXT_REQUEST',{provider['endpoint']:time.monotonic()+2}), \
                 patch.object(w.web_pages,'_get') as request:
                self.assertEqual(w._get(provider,'public phrase',time.monotonic()+.2,{}),'')
                request.assert_not_called()

    def test_no_query_text_in_pacing_state(self):
        provider=dict(JSON,interval_ms='300')
        with patch.object(w,'_NEXT_REQUEST',{}) as queue,patch.object(w,'_COOLDOWN',{}), \
             patch.object(w.web_pages,'_get',return_value=('application/json','{}')):
            self.assertEqual(w._get(provider,'public phrase',time.monotonic()+1,{}),'{}')
            self.assertEqual(list(queue),[provider['endpoint']])
            self.assertGreater(queue[provider['endpoint']],time.monotonic())
