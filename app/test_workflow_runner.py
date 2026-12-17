"""Orchestrated chat turns using a disposable database, synthetic images and mocked engines."""
from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from PIL import Image

import audiovisual
import chat
import control
import creations
import features as f
import intake
import local_references
import media_profiles
import media_review
import photo_lookup
import video


class WorkflowTurns(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = self.home/'data'
        for name in ('uploads', 'generated', 'imported'):
            (data/name).mkdir(parents=True)
        self.enterContext(patch.multiple(chat, DB=data/'test.sqlite', jobs={}, lock=threading.Lock()))
        self.enterContext(patch.multiple(f, ROOT=self.home, DATA=data, GENERATED=data/'generated'))
        def mock(module, name, **options):
            return self.enterContext(patch.object(module, name, **options))
        mock(f, 'config', return_value=dict(model='fixture', name='Test model', context=8192, tools=True))
        mock(f, 'online', return_value=True)
        mock(f, 'service', return_value=False)
        mock(f, 'engine_request', side_effect=AssertionError('unexpected inference'))
        mock(f, 'image_ready', return_value=True)
        mock(media_profiles, 'installed', return_value=True)
        mock(media_profiles, 'supplied', return_value=True)
        mock(chat.context_fit, 'fit')
        mock(chat.localtools, 'extract_text', return_value='')
        mock(chat.chat_titles, 'suggest', return_value='')
        self.confirm = mock(control, 'confirm', return_value=False)
        self.native = mock(chat, 'native_tool', side_effect=AssertionError('unexpected desktop action'))
        self.dispatch = mock(f, 'dispatch', side_effect=AssertionError('unexpected tool call'))
        self.web = mock(chat, 'prepare_web', return_value=None)
        self.stream = mock(f, 'stream', side_effect=AssertionError('unexpected text draft'))
        self.plan = mock(intake, 'decide', return_value=({'steps':['edit']}, 'Combined artwork'))
        self.lookup = mock(photo_lookup, 'lookup', return_value=None)
        self.edit = mock(f, 'generate', side_effect=self.picture)
        self.movie = mock(audiovisual, 'render', side_effect=self.clip)
        mock(video, 'render', side_effect=AssertionError('unexpected silent renderer'))
        self.snapshots = []
        self.fail_video = False
        chat.init()
        self.db = self.enterContext(closing(chat.connect()))
        self.settings()
        self.first = self.home/'orange background.png'
        self.second = self.home/'blue balloon.png'
        Image.new('RGB', (32, 24), 'orange').save(self.first)
        Image.new('RGB', (10, 20), 'blue').save(self.second)
        self.combine = f'Put the pattern from\n{self.first}\non the balloon in\n{self.second}'

    def settings(self, profile='normal', access='full'):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO desktop_default VALUES(1,?)', (access,))
            self.db.execute("INSERT OR REPLACE INTO preferences VALUES('modelProfiles',?)",
                            (json.dumps({'active':profile}),))

    def picture(self, prompt, notify, job, **options):
        self.snapshots.append(job['workflow'])
        path = f.GENERATED/('Image-' + chat.uid().replace('-', '')[:20] + '.png')
        Image.new('RGB', (12, 24), 'violet').save(path)
        return path

    def clip(self, prompt, shape, output, notify, job, **options):
        self.snapshots.append(job['workflow'])
        output.write_bytes(b'fixture clip')
        Image.new('RGB', (12, 24), 'violet').save(output.with_suffix('.jpg'))
        if self.fail_video:
            raise ValueError('Synthetic render interrupted.')
        return output

    def send(self, **options):
        request = dict(text=self.combine, web='on', tools=True, agents='off',
                       _orchestrate=True, _autoMedia=True, _desktop=True)
        ticket = chat.begin(self.db, {**request, **options})
        job = chat.jobs[ticket['job']]
        if not chat.lock.acquire(timeout=5):
            job['cancel'] = True
            self.fail('Orchestrated turn did not complete')
        chat.lock.release()
        self.assertTrue(job['done'])
        self.assertNotIn('error', job)
        view = chat.detail(self.db, {'id':job['chat'], 'leaf':job['reply']})
        user, reply = view['messages'][-2:]
        self.assertEqual(reply['trace']['workflow'], job['workflow'])
        self.assertEqual(reply['content'], job['text'])
        self.assertNotIn(str(self.home), json.dumps(reply))
        self.native.assert_not_called()
        self.dispatch.assert_not_called()
        return view, user, reply

    def paths(self, message):
        return [Path(r[0]) for r in self.db.execute(
            'SELECT path FROM attachments WHERE message_id=? ORDER BY rowid', (message['id'],))]

    @staticmethod
    def states(workflow):
        return {s['kind']:s['status'] for s in workflow['steps']}

    def test_both_profiles_edit_private_copies_in_request_order(self):
        expected = 'Put the pattern from\nImage 1\non the balloon in\nImage 2'
        for profile in media_profiles.MODES:
            with self.subTest(profile=profile):
                self.settings(profile)
                view, user, reply = self.send()
                self.assertEqual(view['title'], 'Combined artwork')
                self.assertEqual(user['content'], self.combine)
                self.assertEqual(self.plan.call_args.args[:2], (expected, 2))
                self.assertEqual(self.edit.call_args.args[0], expected)
                args = self.edit.call_args.kwargs
                self.assertEqual(args['engine'], media_profiles.DEFAULTS[profile]['image'])
                self.assertEqual(reply['trace']['modelProfile'], profile)
                copies = self.paths(user)
                self.assertEqual([args['source'], *args['references']], copies)
                self.assertEqual([p.parent for p in copies], [f.DATA/'uploads']*2)
                for path, size in zip(copies, ((32, 24), (10, 20))):
                    with Image.open(path) as im:
                        self.assertEqual(im.size, size)
                [output] = self.paths(reply)
                self.assertEqual(output.parent, f.GENERATED)
                self.assertEqual(reply['attachments'][0]['mime'], 'image/png')
                self.assertIn('2', reply['content'])
                self.assertIn('?', reply['content'])
                self.assertEqual(self.states(self.snapshots[-1])['edit'], 'running')
                self.assertEqual(set(self.states(reply['trace']['workflow']).values()), {'done'})
                chat.delete_chat(self.db, dict(id=view['id'], confirm=True))
                self.assertFalse(any(p.exists() for p in [*copies, output]))
                self.assertTrue(self.first.is_file() and self.second.is_file())
        self.confirm.assert_not_called()
        self.web.assert_not_called()
        self.stream.assert_not_called()

    def test_retry_keeps_reference_numbers_after_a_mixed_upload_and_path_turn(self):
        token = chat.uid()
        upload = f.DATA/'uploads'/token
        Image.new('RGB', (12, 12), 'green').save(upload, format='PNG')
        with self.db:
            self.db.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',
                            (token, 'example.png', str(upload), 'image/png', upload.stat().st_size, time.time()))
        view, user, _ = self.send(files=[{'kind':'upload', 'id':token}])
        expected = 'Put the pattern from\nImage 2\non the balloon in\nImage 3'
        self.assertEqual(self.plan.call_args.args[:2], (expected, 3))
        self.assertEqual(self.edit.call_args.args[0], expected)
        self.assertEqual(self.edit.call_args.kwargs['source'], upload)
        self.assertEqual(self.edit.call_args.kwargs['references'], tuple(self.paths(user)[1:]))
        self.first.unlink()
        self.second.unlink()
        self.send(id=view['id'], retry=user['id'])
        self.plan.assert_called_once()
        self.assertEqual(self.edit.call_count, 2)
        original, retry = self.edit.call_args_list
        self.assertEqual(original.kwargs, retry.kwargs)
        self.assertEqual(retry.args[0], expected)

    def test_unauthorized_paths_stop_before_read_or_render(self):
        with patch.object(local_references, '_copy', side_effect=AssertionError('unexpected file read')) as read:
            for access, desktop in (('ask', True), ('off', True), ('full', False)):
                with self.subTest(access=access, desktop=desktop):
                    self.settings(access=access)
                    view, user, reply = self.send(_desktop=desktop)
                    self.assertFalse(user['attachments'] or reply['attachments'])
                    states = self.states(reply['trace']['workflow'])
                    self.assertEqual(states['files'], 'failed')
                    self.assertEqual(states['edit'], 'skipped')
                    # Switching to Full access cannot retroactively authorize a previous turn.
                    self.settings(access='full')
                    _, _, retry = self.send(id=view['id'], retry=user['id'])
                    self.assertEqual(self.states(retry['trace']['workflow'])['files'], 'failed')
                    self.assertFalse(retry['attachments'])
            read.assert_not_called()
        self.confirm.assert_called_once()
        self.edit.assert_not_called()
        self.web.assert_not_called()
        self.stream.assert_not_called()

    def test_retry_replans_if_stopped_during_intake(self):
        self.plan.side_effect = InterruptedError()
        ticket = chat.begin(self.db, dict(text='A new poster', web='off', tools=True,
                                         _desktop=True, _orchestrate=True, _autoMedia=True))
        self.assertTrue(chat.lock.acquire(timeout=5))
        chat.lock.release()
        self.assertIn('error',chat.jobs[ticket['job']])
        self.plan.side_effect = None
        self.plan.return_value = ({'steps':['draw']}, '')
        _, _, reply = self.send(id=ticket['chat'], retry=ticket['user'])
        self.assertEqual(self.plan.call_count, 2)
        self.assertTrue(reply['trace']['picture'])
        self.stream.assert_not_called()

    def test_access_revoked_during_planning(self):
        def revoke(*args):
            control.invalidate()
            return {'steps':['answer']}, ''
        self.plan.side_effect = revoke
        ticket = chat.begin(self.db,dict(text='List open applications',web='off',tools=True,
                                        _desktop=True,_orchestrate=True,_autoMedia=True))
        self.assertTrue(chat.lock.acquire(timeout=5))
        chat.lock.release()
        self.assertIn('access changed',chat.jobs[ticket['job']]['error'])
        self.stream.assert_not_called()
        self.native.assert_not_called()

    def test_new_path_and_previous_image(self):
        first, _, output = self.send()
        previous = self.paths(output)[0]
        self.plan.return_value = ({'steps':['edit'],'previous':True}, '')
        self.send(id=first['id'],leaf=output['id'],text=f'Combine {self.second} with the previous image')
        self.assertTrue(self.plan.call_args.args[2])
        self.assertEqual(self.edit.call_args.kwargs['references'],(previous,))

    def test_failed_animation_reuses_checkpointed_photo_and_edit(self):
        text = f'Find a photo of Lake Geneva from 2022, add the balloon in {self.second}, then animate for 15 seconds.'
        plan = dict(steps=['photo','edit','animate'], subject='Lake Geneva', year=2022,
                    still='Add the supplied balloon above the lake.', motion='Let the balloon float upwards.',
                    seconds=15, sound='generated')
        self.plan.return_value = (plan, 'Balloon above the lake')
        source = 'https://example.org/lake.png'
        data = BytesIO()
        Image.new('RGB', (30, 20), 'cyan').save(data, format='PNG')
        self.lookup.return_value = photo_lookup.Photo(data.getvalue(), 'image/png', 'Lake Geneva', source, year=2022)
        self.fail_video = True
        view, user, failed = self.send(text=text)
        self.assertEqual(self.lookup.call_args.args[0], 'Lake Geneva')
        self.assertEqual(self.lookup.call_args.kwargs, {'year':2022})
        self.assertEqual(self.states(failed['trace']['workflow'])['animate'], 'failed')
        self.assertIn('Retry', failed['content'])
        self.assertTrue(failed['trace']['photoLookup'])
        self.assertEqual([cp['kind'] for cp in failed['trace']['checkpoints']], ['photo', 'edit'])
        photo, edited = self.paths(failed)
        self.assertEqual(self.edit.call_args.kwargs['source'], self.paths(user)[0])
        self.assertEqual(self.edit.call_args.kwargs['references'], (photo,))
        self.assertEqual(self.edit.call_args.args[0], plan['still'])
        self.assertEqual(self.movie.call_args.kwargs['source'], edited)
        self.assertEqual(list(f.GENERATED.iterdir()), [edited])
        self.second.unlink()  # A retry cannot depend on the original desktop drive.
        self.fail_video = False
        with patch.object(media_profiles,'_image_ready',side_effect=AssertionError('reloaded cached editor')):
            _, _, reply = self.send(id=view['id'], retry=user['id'], text='Ignore this replacement text', web='off',
                                    imageEngine='omni8', videoEngine='fastwan', videoSeconds=5, videoSound='silent')
        self.plan.assert_called_once()
        self.lookup.assert_called_once()
        self.edit.assert_called_once()
        self.assertEqual(self.movie.call_count, 2)
        self.assertEqual(self.movie.call_args.args[:2], (plan['motion'], 'portrait'))
        self.assertEqual(self.movie.call_args.kwargs['source'], edited)
        self.assertTrue(reply['trace']['photoLookup'])
        self.assertEqual(reply['trace']['imageEngine'], media_profiles.DEFAULTS['normal']['image'])
        self.assertEqual(reply['trace']['videoEngine'], media_profiles.DEFAULTS['normal']['video'])
        self.assertEqual(reply['trace']['videoSeconds'], 15)
        self.assertEqual(reply['trace']['videoSound'], 'generated')
        self.assertIn(source, reply['content'])
        self.assertTrue(reply['trace']['workflow']['compound'])
        self.assertEqual(set(self.states(reply['trace']['workflow']).values()), {'done'})
        photo2, edited2, clip = self.paths(reply)
        self.assertEqual((photo2, edited2), (photo, edited))
        self.assertTrue(clip.is_file() and clip.with_suffix('.jpg').is_file())
        self.assertEqual(reply['attachments'][-1]['mime'], 'video/mp4')
        self.assertEqual(self.states(self.snapshots[-1])['animate'], 'running')
        self.stream.assert_not_called()

        items=creations.list_items(self.db,{})['items']
        self.assertEqual(len(items),2)  # Two branches share a still and one has a video.
        self.assertTrue(all(entry['available'] and not entry['name'].startswith('Photo.') for entry in items))

        # External photo credits must stay out of subsequent desktop-capable prompts.
        self.plan.return_value = ({'steps':['answer']}, '')
        self.stream.side_effect = [('The terminal runs commands.', [])]
        self.send(id=view['id'], leaf=reply['id'], text='Explain what a terminal does.', web='off')
        body = self.stream.call_args.args[0]
        self.assertIn('desktop_python', [x['function']['name'] for x in body['tools']])
        self.assertNotIn(source, json.dumps(body['messages']))

    def test_optional_private_preview_and_no_review_fallback(self):
        feedback=json.dumps({'observation':'The balloon is above the trees.',
                             'question':'Should the balloon be larger?'})
        for result in (feedback, 'plain text', TimeoutError()):
            with self.subTest(result=type(result).__name__), patch.object(
                    f, 'config',return_value=dict(model='fixture',name='Test',vision=True)),patch.object(
                    f,'service',return_value=True),patch.object(
                    media_review.online_research,'_local',side_effect=[result]) as inspect:
                _, _, reply=self.send()
                self.assertTrue(self.paths(reply)[0].is_file())
                payload=inspect.call_args.args[1]
                self.assertNotIn(str(self.home),json.dumps(payload))
                self.assertEqual(len(payload),2)
                self.assertTrue(payload[1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
                status=self.states(reply['trace']['workflow'])['review']
                if result==feedback:
                    self.assertTrue(reply['trace']['previewReview'])
                    self.assertEqual(status,'done')
                    self.assertIn('above the trees',reply['content'])
                    self.assertTrue(reply['content'].endswith('larger?'))
                else:
                    self.assertEqual(status,'skipped')
                    self.assertTrue(reply['content'].endswith('?'))

    def test_review_uses_only_video_poster_and_never_promotes_model_links(self):
        self.plan.return_value=({'steps':['film']},'A short clip')
        with patch.object(f,'config',return_value=dict(name='Test',vision=True)),patch.object(
                media_review,'inspect',return_value=('A flower is visible.', 'Use warmer lighting?')) as inspect:
            _, _, reply=self.send(text='Create a movie of a flower')
            self.assertIn('Single-frame preview',reply['content'])
            self.assertEqual(inspect.call_args.args[0],self.paths(reply)[0].with_suffix('.jpg'))
            self.assertTrue(inspect.call_args.args[2])
        for observation in ('<|tool_call>', 'Visit https://invalid.example/path','[link](file:///a)','call:tool{}'):
            self.assertIsNone(media_review.parse(json.dumps({'observation':observation,'question':'Try again?'})))

    def test_only_explicit_visual_questions_import_desktop_images(self):
        self.plan.return_value=({'steps':['answer']},'Image comparison')
        self.stream.side_effect=[('This is a visual comparison.',[]),('This is a filename.',[])]
        with patch.object(f,'config',return_value=dict(name='Test',model='vision',vision=True,context=8192,tools=True)),patch.object(
                intake.media_intent,'_classify',side_effect=['LOOK','TEXT']):
            _, user, _=self.send(text=f'Compare the colors in {self.first} and {self.second}')
            self.assertEqual(len(user['attachments']),2)
            payload=self.stream.call_args.args[0]
            self.assertNotIn('tools',payload)
            self.assertEqual(len(payload['messages'][-1]['content']),3)
            _, user, _=self.send(text=f'Explain the extension on {self.first}')
            self.assertEqual(user['attachments'],[])
        self.edit.assert_not_called()
        self.web.assert_not_called()

    def test_old_printed_call_is_inert_but_database_is_preserved(self):
        view,user,reply=self.send()
        old='<|tool_call>call:desktop_python{code:"fixture"}<tool_call|>'
        with self.db:
            self.db.execute('UPDATE messages SET content=? WHERE id=?',(old,reply['id']))
        displayed=chat.detail(self.db,{'id':view['id']})['messages'][-1]
        self.assertTrue(displayed['invalidToolReply'])
        self.assertNotIn('desktop_python',displayed['content'])
        self.assertEqual(self.db.execute('SELECT content FROM messages WHERE id=?',(reply['id'],)).fetchone()[0],old)
        self.plan.return_value=({'steps':['answer']},'')
        self.stream.side_effect=[('We can discuss the image.',[])]
        self.send(id=view['id'],leaf=reply['id'],text='Explain the composition.')
        self.assertNotIn('fixture',json.dumps(self.stream.call_args.args[0]['messages']))

    def test_malformed_tool_reply_gets_one_tool_free_repair(self):
        self.plan.return_value = ({'steps':['answer']}, 'A text response')
        safe = 'No actions were taken.'
        for repair in ((safe, []), f.ToolProtocolError('private_fixture')):
            with self.subTest(repair=type(repair).__name__):
                self.stream.reset_mock()
                self.stream.side_effect = [f.ToolProtocolError('private_fixture'), repair]
                _, _, reply = self.send(text='Explain how a local terminal works.', web='off')
                first, second = [call.args[0] for call in self.stream.call_args_list]
                self.assertIn('desktop_python', [x['function']['name'] for x in first['tools']])
                self.assertNotIn('tools', second)
                self.assertNotIn('private_fixture', json.dumps([second, reply]))
                self.assertFalse(reply['trace']['tools'])
                if isinstance(repair, tuple):
                    self.assertEqual(reply['content'], safe)
                else:
                    self.assertIn('retry', reply['content'].lower())
        self.edit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
