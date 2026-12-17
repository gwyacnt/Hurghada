"""No inference, service control, network requests or real chat records."""
import contextlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import stats


class DraftTests(unittest.TestCase):
    """Run the real stream parser and chat save/reopen path with synthetic SSE."""
    @staticmethod
    def stream(prompt, output, tool=False):
        delta = {'content': 'Fixture response'}
        if tool:
            delta = {'tool_calls': [{'index': 0, 'id': 'fixture', 'function': {
                'name': 'find_files', 'arguments': '{}'}}]}
        events = [{'choices': [{'delta': delta, 'finish_reason': 'tool_calls' if tool else 'stop'}]}]
        if prompt is not None:
            events.append({'choices': [], 'usage': {'prompt_tokens': prompt, 'completion_tokens': output}})
        class Reply:
            status_code = 200
            def iter_lines(self, **kw):
                for event in events:
                    yield b'data: ' + json.dumps(event).encode()
                yield b'data: [DONE]'
        return contextlib.nullcontext(Reply())

    def save(self, streams, *, reviewed=False):
        import chat, importer
        f = stats.features
        cfg = {'model': 'gemma-4-fixture', 'name': 'Test model', 'context': 8192, 'tools': True}
        text = 'Compare two plain examples of measuring the duration of a request in a test environment.'
        with tempfile.TemporaryDirectory() as td, contextlib.ExitStack() as stack:
            home = Path(td)
            for mock in (patch.object(chat, 'DB', home/'fixture.sqlite'), patch.object(f, 'DATA', home),
                         patch.object(f, 'config', return_value=cfg), patch.object(chat, 'lock'),
                         patch.object(chat, 'prepare_web', return_value=None),
                         patch.object(f, 'dispatch', return_value='Fixture tool output'),
                         patch.object(f, 'engine_request', side_effect=streams)):
                stack.enter_context(mock)
            chat.init()
            with contextlib.closing(chat.connect()) as c, c:
                c.execute("INSERT INTO chats VALUES('a','Sample',NULL,1,1,'local',NULL)")
                mid = importer.append(c, 'a', 'user', text)
            job = {'chat': 'a', 'user': mid, 'tools': []}
            d = {'text': text, 'mode': 'coding', 'tools': True, 'id': 'a'}
            if reviewed:
                job['web'] = {'rounds': 1, 'query': 'example'}
                d['_titleSource'] = text
                def auxiliary(*args):
                    return f.stream({'stream': True}, chat.online_research._PrivateJob(job))[0]
                stack.enter_context(patch.object(chat.online_research, 'review', side_effect=auxiliary))
                stack.enter_context(patch.object(chat.online_research, 'finalize', side_effect=lambda q, a, j: a))
                stack.enter_context(patch.object(chat.chat_titles, 'suggest', side_effect=auxiliary))
            chat.run(job, d)
            self.assertNotIn('error', job)
            with contextlib.closing(chat.connect()) as c:
                return chat.detail(c, {'id': 'a'})['messages'][-1]['trace']

    def test_latest_survives_private_review_and_naming(self):
        trace = self.save([self.stream(90, 8), self.stream(400, 40), self.stream(700, 50)], reviewed=True)
        self.assertEqual(trace['latest'], {'input': 400, 'output': 40, 'context': 8192})
        self.assertEqual(trace['usage'], {'input': 1190, 'output': 98, 'requests': 3})

    def test_latest_excludes_tools_and_does_not_inherit_missing_counts(self):
        trace = self.save([self.stream(310, 23, True), self.stream(800, 71)])
        self.assertEqual(trace['latest'], {'input': 800, 'output': 71, 'context': 8192})
        self.assertEqual(trace['usage'], {'input': 1110, 'output': 94, 'requests': 2})
        trace = self.save([self.stream(310, 23, True), self.stream(None, None)])
        self.assertNotIn('latest', trace)
        self.assertEqual(trace['usage']['requests'], 1)

    def test_invalid_counts_are_not_measurements(self):
        for value in (True, -3, 2**60, '7'):
            with self.subTest(value=value), patch.object(stats.features, 'engine_request', return_value=self.stream(value, 3)):
                job = {}
                stats.features.stream({'stream': True}, job)
                self.assertNotIn('usage', job)
                self.assertNotIn('_lastUsage', job)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {'model': 'sample-model', 'name': 'Sample · Strata HIP', 'context': 4096}
        self.entry = {'id': 'sample-model', 'owned_by': 'strata', 'status': {'value': 'loaded'}}
        self.data = {'models': {'data': [self.entry]}}
        self.calls = []
        def request(path, timeout):
            self.calls.append(path)
            response = stats.features.requests.Response()
            response.status_code = 200 if path in self.data else 404
            value = self.data.get(path)
            response._content = (value if isinstance(value, str) else json.dumps(value)).encode()
            response._content_consumed = True
            return response
        for mock in (patch.object(stats.features, 'engine_request', side_effect=request),
                     patch.object(stats.features, 'config', return_value=self.cfg),
                     patch.object(stats, '_host', return_value={'gpu': None, 'ram': None}),
                     patch.object(stats, '_process', return_value=None)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_strata_online_but_unloaded(self):
        self.data['../health'] = {'service': 'strata', 'max_context': 16384, 'loaded': False, 'api_key': 'never-return'}
        self.data['../metrics'] = {
            'live': {'state': 'unloaded'}, 'hardware': {'gpu_mem_total': 100, 'gpu_mem_used': 90, 'gpu_util': 40},
            'requests': [{'time': 100, 'prompt_tokens': 278, 'output_tokens': 95, 'duration_s': 2.4,
                          'decode_tok_s': 61.2, 'id': 'never-return', 'prompt': 'never-return'},
                         {'time': 1, 'prompt_tokens': 14, 'output_tokens': 1}]}
        result = stats.snapshot()
        self.assertTrue(result['online'])
        self.assertFalse(result['loaded'])
        self.assertEqual(result['backend'], 'Strata')
        self.assertEqual(result['context'], 16384)
        self.assertFalse(result['configured'])
        self.assertEqual(result['gpu'], {'total': 100, 'used': 90, 'busy': 40})
        self.assertEqual(result['request'], {'live': False, 'input': 278, 'output': 95, 'seconds': 2.4, 'speed': 61.2})
        self.assertNotIn('never-return', json.dumps(result))

    def test_running_with_different_selected_profile(self):
        self.data['models']['data'].insert(0, {'id': 'other-model', 'owned_by': 'strata', 'status': {'value': 'loaded'}})
        self.entry['status']['value'] = 'unloaded'
        self.data['../metrics'] = {'live': {'state': 'running', 'prompt_total': 300, 'prompt_read': 15,
                                           'generated': 13, 'elapsed_s': 1.4, 'tok_s': 18.4}}
        result = stats.snapshot()
        self.assertEqual(result['selected'], self.cfg['name'])
        self.assertEqual(result['model'], 'other-model')
        self.assertTrue(result['loaded'])
        self.assertEqual(result['request'], {'live': True, 'input': 300, 'output': 13, 'seconds': 1.4, 'speed': 18.4})

    def test_llama_props_and_optional_metrics(self):
        self.entry.update(id='local-model', owned_by='llamacpp', status=None)
        self.data['../props'] = {'is_sleeping': False, 'default_generation_settings': {'n_ctx': 8192},
                                'model_path': '/private/path', 'chat_template': 'never-return'}
        self.data['../metrics'] = 'llamacpp:n_tokens_max 900\nllamacpp:predicted_tokens_seconds 3.2e1\n'
        result = stats.snapshot()
        self.assertEqual(result['backend'], 'llama.cpp')
        self.assertEqual(result['context'], 8192)
        self.assertTrue(result['loaded'])
        self.assertEqual(result['averageSpeed'], 32)
        self.assertNotIn('request', result)
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('never-return', json.dumps(result))
        self.calls.clear()
        self.data['../props']['is_sleeping'] = True
        self.assertFalse(stats.snapshot()['loaded'])
        self.assertNotIn('../metrics', self.calls)

    def test_llama_only_exposes_active_decoding_counts(self):
        self.entry.update(id='local-model', owned_by='llamacpp', status=None)
        self.data['../slots'] = [
            {'is_processing': False, 'next_token': {'n_decoded': 91}},
            {'is_processing': True, 'params': {'prompt':'private'},
             'next_token': {'n_decoded': 7, 'token': 'private'}}]
        self.assertEqual(stats.snapshot()['request'], {'live': True, 'output': 7})
        self.assertNotIn('private', json.dumps(stats.snapshot()))
        self.data['../slots'][1]['next_token']['n_decoded'] = -1
        self.assertNotIn('request', stats.snapshot())
        self.data['../slots'] = {'live':True, 'output':'private'}
        self.assertNotIn('request', stats.snapshot())

    def test_vulkan_slot_array_excludes_already_counted_generated_tokens(self):
        self.entry.update(id='local-model', owned_by='llamacpp', status=None)
        self.data['../slots'] = [{'is_processing': True, 'n_prompt_tokens': 165,
            'n_prompt_tokens_cache': 10, 'n_prompt_tokens_processed': 105,
            'next_token': [{'n_decoded': 50, 'token': 'private'}]}]
        self.assertEqual(stats.snapshot()['request'], {'live': True, 'input': 115, 'output': 50})
        self.data['../slots'][0]['next_token'].append({'n_decoded': 7})
        self.assertNotIn('request', stats.snapshot())

    def test_offline_no_guessed_live_readings(self):
        self.data.clear()
        result = stats.snapshot()
        self.assertFalse(result['online'])
        self.assertIsNone(result['loaded'])
        self.assertTrue(result['configured'])
        self.assertEqual(self.calls, ['models'])
        with patch.object(stats.features, 'engine_request', side_effect=OSError('private')):
            self.assertEqual(result, stats.snapshot())

    def test_malformed_and_private_data(self):
        self.cfg['name'] = '/private/model'
        self.entry.update(id='https://private/path?q=a', context_length=True)
        self.data['../metrics'] = {'hardware': {'gpu_mem_total': 200, 'gpu_mem_used': -1},
                                   'live': {'state': 'running', 'generated': True, 'elapsed_s': float('nan'),
                                            'tok_s': float('inf'), 'prompt_tokens': 'secret'}}
        result = stats.snapshot()
        self.assertIsNone(result['model'])
        self.assertIsNone(result['gpu'])
        self.assertTrue(result['configured'])
        self.assertIsNone(result['request']['output'])
        self.assertNotIn('private', json.dumps(result, allow_nan=False))
        self.assertNotIn('secret', json.dumps(result))
        self.data['models'] = '<p>unknown server</p>'
        self.assertFalse(stats.snapshot()['online'])


class LinuxTests(unittest.TestCase):
    def test_host_and_unit_process(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            uid = os.getuid()
            def put(name, value):
                p = base/name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(value)
            put('meminfo', 'MemTotal:  8200 kB\nMemAvailable: 6000 kB\n')
            for n, value in enumerate((220, 1000)):
                put(f'class/drm/card{n}/device/mem_info_vram_total', str(value))
                put(f'class/drm/card{n}/device/mem_info_vram_used', '200')
                put(f'class/drm/card{n}/device/gpu_busy_percent', '0')
            self.assertEqual(stats._host(base, base), {'ram': {'total': 8200*1024, 'used': 2200*1024},
                                                       'gpu': {'total': 1000, 'used': 200, 'busy': 0}})
            self.assertIsNone(stats._process(base, base))
            put('uptime', '120.00 12345.67')
            put(f'fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/local-ai-engine.service/cgroup.procs', '88\n23\n')
            put('23/stat', '23 (server ) worker) S ' + '0 '*18 + str(30*os.sysconf('SC_CLK_TCK')) + ' 0 42')
            self.assertEqual(stats._process(base, base), {'pid': 23, 'uptime': 90, 'rss': 42*os.sysconf('SC_PAGE_SIZE')})
            put(f'fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/local-ai-engine.service/memory.current', '16777216')
            self.assertEqual(stats._process(base, base)['serviceMemory'], 16777216)


@unittest.skipUnless(os.environ.get('LOCALAI_STATS_WEBKIT') == '1', 'optional offscreen WebKit check')
class PanelTests(unittest.TestCase):
    def test_panel(self):
        import gi
        gi.require_version('Gtk', '3.0')
        gi.require_version('WebKit2', '4.1')
        from gi.repository import Gtk, GLib, WebKit2
        root = Path(__file__).parent
        css = (root/'ui.css').read_text() + (root/'stats.css').read_text()
        js = (root/'stats.js').read_text()
        header = (root/'index.html').read_text().split('<header>')[1].split('</header>')[0]
        test = """
        const input = {selected:'A long model · profile · engine',online:true,loaded:false,
          backend:'Strata',model:'test-id',context:16384,ram:{total:9e9,used:7e9},
          gpu:{total:1e10,used:6e9,busy:9},process:{pid:7,uptime:2409,rss:1e9},
          request:{live:false,input:233,output:20,seconds:1.75,speed:14}};
        const chat = {messages:[{role:'user',content:'private user input'},
          {id:'a',role:'assistant',trace:{usage:{input:123,output:54,requests:1}}},
          {id:'b',role:'assistant',trace:{model:'<b>unsafe</b>',seconds:3,
             latest:{input:120,output:8,context:512},
             usage:{input:234,output:32,reasoning:4,requests:2}}}]};
        let queries = [];
        ChatStats.install(async (...a)=>{queries.push(a);return input},()=>chat);
        ChatStats.install(()=>{},()=>null);
        document.getElementById('statsButton').click();
        """
        check = """(() => {
          const p=document.getElementById('statsPanel'), b=document.getElementById('statsButton');
          const rect=p.getBoundingClientRect(), s=p.querySelector('.stats-scroller');
          const meter=p.querySelector('progress[aria-label="Last draft context"]');
          const correct=fixture==='fresh' ? !meter && p.textContent.includes('first measured reply')
            : fixture==='older' ? !meter && p.textContent.includes('recorded for the latest reply')
            : meter?.value===128 && meter.max===512 && p.textContent.includes('128 / 512')
                && p.textContent.includes('25%') && p.textContent.includes('357 in') && p.textContent.includes('86 out');
          const ok=!p.hidden && correct && p.textContent.includes('Unloaded') && !p.textContent.includes('private')
            && !p.querySelector('b') && p.querySelectorAll('progress').length===(fixture==='current'?4:3)
            && document.querySelectorAll('#statsButton').length===1
            && queries.every(q=>q.length===1 && q[0]==='stats');
          const fits=s.scrollWidth<=s.clientWidth+1;
          document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
          return JSON.stringify([ok,rect.left>=0,rect.right<=innerWidth+1,rect.bottom<=innerHeight+1,
            fits,p.hidden,document.activeElement===b,b.getAttribute('aria-expanded')==='false']);
        })()"""
        for width, height, fixture in ((1080,820,'current'),(350,580,'current'),(350,580,'fresh'),(350,580,'older')):
            web = WebKit2.WebView.new_with_context(WebKit2.WebContext.new_ephemeral())
            web.get_settings().set_hardware_acceleration_policy(WebKit2.HardwareAccelerationPolicy.NEVER)
            win = Gtk.OffscreenWindow()
            win.set_default_size(width, height)
            win.add(web)
            win.show_all()
            results = []
            def finished(view, res, *_):
                try:
                    results.extend(json.loads(view.evaluate_javascript_finish(res).to_string()))
                finally:
                    Gtk.main_quit()
            def ready(view, event):
                if event == WebKit2.LoadEvent.FINISHED:
                    view.evaluate_javascript(check, -1, None, None, None, finished, None)
            web.connect('load-changed', ready)
            setup = test.replace('let queries = [];', f'const fixture="{fixture}"; let queries = [];' +
                                 "if(fixture==='older')chat.messages.push({role:'assistant',trace:{}});" +
                                 "if(fixture==='fresh')chat.messages=[];")
            html = f'<!doctype html><meta charset="utf-8"><style>{css}</style><main><header>{header}</header></main><script>{js}\n{setup}</script>'
            web.load_html(html, None)
            deadline = GLib.timeout_add_seconds(8, Gtk.main_quit)
            Gtk.main()
            if GLib.MainContext.default().find_source_by_id(deadline):
                GLib.source_remove(deadline)
            win.destroy()
            self.assertEqual(results, [True]*8, width)


if __name__ == '__main__':
    unittest.main()
