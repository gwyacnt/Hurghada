"""Reproduce a whole research round without consulting providers, personal data or a model."""
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import evidence
import research_reader as reader
import web_pages


ROOT = 'https://docs.example.org/guide/'
ARTICLE = 'https://docs.example.org/guide/chapters/42'
EXTERNAL = 'https://independent.example.net/solar-cycle'
TEXT = 'The solar cycle repeats over a span of years and can be studied through historical records.'


def hit(url, title='Solar cycle', text=TEXT):
    return {'url': url, 'title': title, 'text': text, 'kind': 'search'}


class Reader(unittest.TestCase):
    def setUp(self):
        searches = patch.object(reader.web_search, 'search', return_value=[])
        self.search = searches.start()
        self.addCleanup(searches.stop)
        requests = patch.object(web_pages, '_get', return_value=('text/html', ''))
        self.request = requests.start()
        self.addCleanup(requests.stop)
        self.job, self.seen = {}, set()

    def collect(self, queries=('solar cycle',), **kwargs):
        return reader.collect_round(list(queries), self.job, self.seen, **kwargs)

    def test_filter_before_rank_and_do_not_expand_approved_searches(self):
        queries=['solar cycle studies']
        self.job.update(_approvedTopics=queries,_publicationWindow={'start':'2026-01-01','end':'2026-04-02'})
        self.search.return_value=[hit(ROOT),hit(ARTICLE),hit(EXTERNAL)]
        def document(url,*args,**kwargs):
            stamp={ROOT:'2025-01-01',ARTICLE:'2026-03-30'}.get(url)
            meta=f'<meta property="article:published_time" content="{stamp}">' if stamp else ''
            return 'text/html',f'<html><head>{meta}<title>Solar cycle studies</title></head><body><p>{TEXT}</p></body></html>'
        self.request.side_effect=document
        rows=self.collect(queries)
        self.assertEqual([r['url'] for r in rows],[ARTICLE])
        self.assertEqual(self.job['web']['outsideWindow'],1)
        self.assertEqual(self.job['web']['dateUnknown'],1)
        self.assertEqual([c.args[0] for c in self.search.call_args_list],queries)

        self.assertIsNone(self.search.call_args.kwargs.get('window'))

    def test_window_discovery_hints_are_never_publication_evidence(self):
        window = {'start':'2026-03-01','end':'2026-03-30'}
        self.job.update(_publicationWindow=window)
        self.search.return_value = [dict(hit(ROOT),priority=1,published='2026-03-08'),
                                    dict(hit(EXTERNAL),priority=-1,published='2024-01-10')]
        def response(url,*args):
            meta='<meta property="article:published_time" content="2026-03-03">' if url==EXTERNAL else ''
            return 'text/html',meta+'<title>Solar cycle</title><article><p>'+TEXT+'</p></article>'
        self.request.side_effect=response
        row, = self.collect(['solar cycle March 2026'])
        self.assertEqual(row['url'], EXTERNAL)
        self.assertEqual(row['published'],'2026-03-03')
        self.assertNotIn('priority',row)
        self.assertEqual(self.job['web']['dateUnknown'],1)
        self.assertEqual(self.search.call_args.kwargs['window'],window)
        self.assertEqual(self.search.call_count,1)
        self.assertFalse(self.collect(['March 2026']))
        self.assertEqual(self.search.call_count,1)

    def test_dated_page_cannot_match_by_headline_and_year_alone(self):
        self.job['_publicationWindow']={'start':'2026-03-01','end':'2026-03-30'}
        self.search.return_value = [hit(ROOT)]
        self.request.return_value = ('text/html','<meta property="article:published_time" content="2026-03-03">'
                                    '<title>Solar cycle 2031</title><article><p>'
                                    'A concert is planned for 2031 in the main city auditorium.</p></article>')
        self.assertFalse(self.collect(['solar cycle 2031 March 2026']))
        self.request.assert_called_once()

    def test_page_publication_survives_ranking_prompt_and_citation(self):
        self.search.return_value = [dict(hit(ROOT), published='2026-12-10')]
        self.request.return_value = ('text/html', '<meta property="article:published_time" '
                                     'content="2026-11-30T12:05:12Z"><article><p>'+TEXT+'</p></article>')
        rows = self.collect()
        self.assertEqual(rows[0]['published'], '2026-11-30')
        self.assertEqual(evidence.normalize_sources(rows), rows)
        self.assertIn('published 2026-11-30', evidence.prompt_sources(rows))
        self.assertIn('title="Published 2026-11-30"', evidence.link_citations('[1]', rows))
        for kind, day in [('search','2026-11-29'), ('offline','2026-10-25'),
                          ('page','2026-02-30'), ('page','2026-11-19" onclick="bad')]:
            source = dict(hit(ROOT), kind=kind, published=day)
            self.assertNotIn('published', evidence.normalize_sources([source])[0])
            self.assertNotIn('title=', evidence.link_citations('[1]', [source]))
        self.assertNotIn('published', reader._normalize(dict(hit(ROOT), published='2026-11-29'), 'search'))

    def test_generic_primary_source_prioritized_distinct_pages_and_duplicate_text(self):
        blog = 'https://blog.example.com/article'
        copy = 'https://mirror.example.net/article'
        self.search.return_value = [hit(blog), hit(copy), hit(ROOT)]

        def response(url, *args):
            title = 'Solar cycle observations'
            text = TEXT if url == ROOT else 'A solar cycle overview discusses the role of changing magnetic activity.'
            return 'text/html', f'<title>{title}</title><article><p>{text}</p></article>'
        self.request.side_effect = response
        rows = self.collect()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['url'], ROOT)
        self.assertTrue(all(set(r) == {'kind','title','url','text'} and r['kind'] == 'page' for r in rows))
        self.assertEqual(self.seen, {blog, copy, ROOT})
        self.assertEqual(self.collect(), [])
        self.assertEqual(self.request.call_count, 3)

    def test_relative_same_site_index_and_queryless_single_hop(self):
        self.search.return_value = [hit(ROOT)]
        menu = '''<title>Solar cycle manual</title><nav>
          <a href="chapters/42">Solar cycle chapter</a>
          <a href="login">Solar cycle registration</a>
          <a href="delete/1">Solar cycle delete</a>
          <a href="/auth">Solar cycle</a>
          <a href="/topic?return=private">Solar cycle</a>
          <a href="https://arbitrary.example.net/random">Solar cycle</a>
          <a href="http://example.org/solar-cycle">Solar cycle</a>
          <a href="https://127.0.0.1/solar-cycle">Solar cycle</a></nav>'''

        def response(url, *args):
            return ('text/html', menu if url == ROOT else
                    '<title>Solar cycle</title><p>' + TEXT + '</p><a href="/third">Solar cycle links</a>')
        self.request.side_effect = response
        rows = self.collect()
        self.assertEqual([r['url'] for r in rows], [ARTICLE])
        self.assertEqual([c.args[0] for c in self.request.call_args_list], [ROOT, ARTICLE])
        self.assertEqual(self.seen, {ROOT, ARTICLE})

    def test_external_reference_without_a_publisher_whitelist(self):
        self.search.return_value = [hit(ROOT)]
        parent = f'<title>Solar cycle</title><p>{TEXT}</p><a href="{EXTERNAL}">Solar cycle readings</a>'
        child = '<title>Solar cycle</title><p>Solar cycle measurements are compiled from independent instruments.</p>'
        self.request.side_effect = [('text/html', parent), ('text/html', child)]
        self.assertEqual({row['url'] for row in self.collect()}, {ROOT, EXTERNAL})

    def test_canonical_lead_not_a_citation_on_failure(self):
        self.request.return_value = ('text/html', '<title>Not relevant</title><p>Some unrelated text.</p>')
        self.assertFalse(self.collect(candidates=[EXTERNAL]))
        self.assertEqual(self.seen, {EXTERNAL})
        self.request.reset_mock()
        self.seen.clear()
        for bad in (EXTERNAL+'?q=x', EXTERNAL+'#sample', EXTERNAL+'/login', 'https://127.0.0.1/docs',
                    'https://user:pw@example.org', 'https://other.example.net/unknown'):
            self.assertFalse(self.collect(candidates=[bad]))
        self.request.assert_not_called()

    def test_canonical_fallback_on_provider_failure_and_redirect_guard(self):
        self.search.side_effect = OSError('provider outage')
        self.request.return_value = ('text/html', f'<title>Solar cycle</title><p>{TEXT}</p>')
        rows = self.collect(candidates=[EXTERNAL])
        self.assertEqual([r['url'] for r in rows], [EXTERNAL])
        self.seen.clear()
        self.request.reset_mock()
        self.request.return_value = (EXTERNAL + '?x=bad', None)
        self.assertEqual(self.collect(candidates=[EXTERNAL]), [])
        self.assertEqual(self.request.call_count, 1)

    def test_strict_version_path_only(self):
        for path in ('module@3.14', 'module@v2.3/reference', 'api-guide@10.5.0.7/chapters/1'):
            self.assertEqual(reader._url(ROOT+path), ROOT+path)
            self.assertTrue(reader._read_only(ROOT+path))
        for path in ('@3.14', 'module@first', 'name@example.org', 'name%40example.org',
                     'name%2540example.org', 'module@1', 'module@v2.3.4.5.6', 'module@2.3-preview',
                     'module@2.3#name@3.14', 'module?name=api@3.14'):
            self.assertFalse(reader._url(ROOT+path), path)
        self.assertFalse(reader._url('https://name@docs.example.org/module@1.2'))

    def test_discovery_leads_need_an_actual_matching_page(self):
        self.search.return_value = [dict(hit(ROOT), kind='lead', text='')]
        self.request.return_value = ('text/html', '<title>Only a headline.</title>')
        self.assertFalse(self.collect())
        self.seen.clear()
        self.request.return_value = ('text/html', f'<title>Solar cycle</title><p>{TEXT}</p>')
        row, = self.collect()
        self.assertEqual(row['kind'], 'page')
        self.assertEqual(row['text'], TEXT)

    def test_shorter_queries_use_only_literal_terms_and_are_logged(self):
        query = 'solar cycle archival telescope observation records'
        self.job['web'] = {'queries': [query]}
        self.search.side_effect = lambda q, **kwargs: [hit(ROOT)] if q == 'solar cycle' else []
        self.request.return_value = ('text/html', f'<title>Solar cycle</title><p>{TEXT}</p>')
        row, = self.collect([query])
        self.assertEqual(row['kind'], 'page')
        actual = [call.args[0] for call in self.search.call_args_list]
        self.assertGreater(len(actual), 1)
        self.assertLessEqual(len(actual), 3)
        self.assertCountEqual(actual, self.job['web']['queries'])
        self.assertTrue(all(set(q.split()) <= set(query.split()) for q in actual))
        self.assertFalse(reader._shorten(['"solar cycle" archival records'], []))
        self.assertFalse(reader._shorten(['solar cycle'], []))

    def test_shorter_terms_never_relax_evidence_requirements(self):
        q = 'solar cycle observational records physical measurements'
        weak = hit(ROOT, text='An illustration of a solar cycle appeared in the original exhibition on climate.')
        self.search.side_effect = lambda query, **kwargs: [weak] if query != q else []
        self.request.return_value = ('text/html', '<title>Solar cycle</title><p>'
                                     'A solar cycle is the subject of this illustration.</p>')
        self.assertFalse(self.collect([q]))

    def test_multiple_public_identifiers_matter_independently(self):
        query = 'AcmeKit SignalMap widget performance'
        terms = {query: reader._terms(query)}
        broad = hit(ROOT, title='AcmeKit widget performance', text='A general discussion.')
        exact = hit(ROOT, title='AcmeKit SignalMap', text='Widget performance analysis.')
        self.assertGreater(reader._precision(exact, [query], terms), reader._precision(broad, [query], terms))

    def test_unsupported_pages_and_fallback_type(self):
        self.search.return_value = [hit(ROOT), hit(EXTERNAL, text='Short unusable result.')]
        self.request.return_value = ('text/html', '<title>Access denied</title><p>' + TEXT + '</p>')
        rows = self.collect()
        self.assertEqual(rows, [hit(ROOT)])
        self.assertEqual(rows[0]['kind'], 'search')
        self.assertNotIn('Access denied', rows[0]['text'])

    def test_routing_never_emits_local_data_and_dedupes(self):
        self.job.update(history='NEVER SEND', text='NEVER SEND', tools=['NEVER SEND'])
        self.search.return_value = [hit(ROOT + '?utm_source=social'), hit(ROOT+'#section'),
                                    hit('https://localhost/solar'), hit('http://example.net/safe')]
        self.request.return_value = ('text/html', f'<title>Solar cycle</title><p>{TEXT}</p>')
        rows = self.collect([' Solar   cycle ', 'solar cycle', 'https://example.net', 'a@example.org',
                             '/tmp/notes', 'password 123', {}, None])
        self.assertEqual([r['url'] for r in rows], [ROOT])
        self.assertEqual(self.request.call_count, 1)
        self.assertEqual([x.args[0] for x in self.search.call_args_list], ['Solar cycle'])
        self.assertNotIn('NEVER SEND', str(self.request.call_args))

    def test_mixed_case_member_and_unrelated_version_notes(self):
        self.search.return_value = [hit(ROOT, 'Acme module', 'Acme member documentation and examples.')]
        self.request.return_value = ('text/html', '''<title>Acme module reference</title><dl>
            <dt id="acme.unrelated">acme.unrelated</dt><dd><p>Added in version 1.0.</p></dd>
            <dt id="Acme.Member">Acme.Member</dt><dd><p>Added in version 5.3.</p>
            <p>This method applies the requested transformation to every item in the collection.</p></dd></dl>''')
        row, = self.collect(['ACME.member version', 'Acme module'])
        self.assertIn('Added in version 5.3.', row['text'])
        self.assertNotIn('version 1.0', row['text'])
        self.assertEqual(row['kind'], 'page')

    def test_limits_and_concurrent_completion_order(self):
        def results(query, **kwargs):
            return [hit(f'https://org{query[-1]}{i}.org/{query[-1]}{i}', 'Solar cycle '+query[-1],
                        'Solar cycle source ' + query) for i in range(10)]

        def response(url, *args):
            key = urlsplit(url).path[1:]
            words = ' '.join(f'entry{key}-{i} other{key}' for i in range(450))
            return 'text/html', f'<title>Solar cycle {key[0]}</title><p>Solar cycle {key[0]} {words}</p>'
        self.search.side_effect, self.request.side_effect = results, response
        rows = self.collect([f'solar cycle {i}' for i in range(9)])
        self.assertEqual(self.search.call_count, 4)
        self.assertLessEqual(self.request.call_count, 16)
        self.assertEqual(len(rows), 12)
        self.assertTrue(all(len(r['text']) <= 2600 for r in rows))

    def test_cancel_stops_scheduling_more_work(self):
        self.job['cancel'] = True
        with self.assertRaises(InterruptedError):
            self.collect()
        self.search.assert_not_called()
        self.job.clear()
        gate = threading.Event()
        entered = threading.Event()

        def wait_for_cancel(*args, **kwargs):
            entered.set()
            self.job['cancel'] = True
            gate.wait(2)
            return [hit(ROOT)]
        self.search.side_effect = wait_for_cancel
        start = time.monotonic()
        try:
            with self.assertRaises(InterruptedError):
                self.collect()
            self.assertTrue(entered.is_set())
            self.assertLess(time.monotonic()-start, .6)
            self.request.assert_not_called()
        finally:
            gate.set()
