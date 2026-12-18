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
import portrait
import video
import video_edit


class WorkflowTurns(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.home/'portrait-venv/bin').mkdir(parents=True)
        (self.home/'portrait-venv/bin/python').touch()
        data = self.home/'data'
        for name in ('uploads', 'generated', 'imported'):
            (data/name).mkdir(parents=True)
        self.enterContext(patch.multiple(chat, DB=data/'test.sqlite', jobs={}, lock=threading.Lock()))
        self.enterContext(patch.multiple(f, ROOT=self.home, DATA=data, GENERATED=data/'generated'))
        def mock(module, name, **options):
            return self.enterContext(patch.object(module, name, **options))
        # chat.run releases the generation lock before tasks.finished writes
        # failed turns. Keep the fixture and its DB alive through that write.
        run = chat.run
        def tracked_run(*args):
            self.addCleanup(threading.current_thread().join, 5)
            return run(*args)
        mock(chat, 'run', new=tracked_run)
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
        mock(control, 'confirm', side_effect=AssertionError('unexpected native dialog'))
        self.confirm = mock(local_references.approvals, 'ask', return_value=False)
        self.native = mock(chat, 'native_tool', side_effect=AssertionError('unexpected desktop action'))
        self.dispatch = mock(f, 'dispatch', side_effect=AssertionError('unexpected tool call'))
        self.web = mock(chat, 'prepare_web', return_value=None)
        self.stream = mock(f, 'stream', side_effect=AssertionError('unexpected text draft'))
        self.plan = mock(intake, 'decide', return_value=(
            dict(steps=['edit'],base=2,language='en',still='Use the pattern from Image 1 on the balloon in Image 2.'), 'Combined artwork'))
        self.pass_result = dict(status='pass',summary='The balloon has a patterned surface.',correction='')
        self.actual_review = media_review.inspect
        self.review = mock(media_review,'inspect',return_value=self.pass_result)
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

    def test_both_profiles_preserve_attachment_order_but_render_and_review_the_destination_first(self):
        expected = 'Put the pattern from\nImage 1\non the balloon in\nImage 2'
        for profile in media_profiles.MODES:
            with self.subTest(profile=profile):
                self.settings(profile)
                view, user, reply = self.send()
                self.assertEqual(view['title'], 'Combined artwork')
                self.assertEqual(user['content'], self.combine)
                self.assertEqual(user['trace']['reuseText'],expected)
                self.assertEqual(self.plan.call_args.args[:2], (expected, 2))
                self.assertIn('pattern from Image 2 on the balloon in Image 1', self.edit.call_args.args[0])
                args = self.edit.call_args.kwargs
                self.assertEqual(args['engine'], 'omni8')
                self.assertEqual(reply['trace']['modelProfile'], profile)
                copies = self.paths(user)
                self.assertEqual([args['source'], *args['references']], copies[::-1])
                self.assertEqual(self.review.call_args.kwargs['references'], tuple(reversed(copies)))
                self.assertEqual(reply['trace']['imageOrder'],[2,1])
                self.assertEqual(self.review.call_args.kwargs['language'],'en')
                self.assertEqual([p.parent for p in copies], [f.DATA/'uploads']*2)
                for path, size in zip(copies, ((32, 24), (10, 20))):
                    with Image.open(path) as im:
                        self.assertEqual(im.size, size)
                [output] = self.paths(reply)
                self.assertEqual(output.parent, f.GENERATED)
                self.assertEqual(reply['attachments'][0]['mime'], 'image/png')
                self.assertEqual(reply['content'],self.pass_result['summary'])
                self.assertEqual(self.states(self.snapshots[-1])['edit'], 'running')
                self.assertEqual(set(self.states(reply['trace']['workflow']).values()), {'done'})
                chat.delete_chat(self.db, dict(id=view['id'], confirm=True))
                self.assertFalse(any(p.exists() for p in [*copies, output]))
                self.assertTrue(self.first.is_file() and self.second.is_file())
        self.confirm.assert_not_called()
        self.web.assert_not_called()
        self.stream.assert_not_called()

    def test_portrait_auto_binds_ids_and_reuses_uploaded_copies_on_retry(self):
        self.plan.return_value[0].update(portraitTransfer='source',still='Use the face from Image 1 on Image 2.')
        def render(paths, mode, job, check):
            self.assertEqual(mode,'source')
            check()
            output=f.GENERATED/('Image-'+chat.uid()+'.png')
            Image.new('RGB',(10,20),'pink').save(output)
            return output
        with patch.object(portrait,'ready',return_value=True), patch.object(portrait,'render',side_effect=render) as run:
            view,user,reply=self.send()
            self.assertEqual(run.call_args.args[0],tuple(reversed(self.paths(user))))
            self.assertEqual(reply['trace']['imageEngine'],portrait.KEY)
            self.assertIn('from Image 1 onto Image 2',reply['content'])
            self.assertEqual(self.states(reply['trace']['workflow'])['review'],'done')
            self.assertEqual(len(self.paths(reply)),1)
            _,_,retry=self.send(id=view['id'],retry=user['id'])
            self.assertEqual(retry['trace']['model'],portrait.NAME)
            self.assertEqual(run.call_count,2)
            self.review.assert_not_called()
            self.edit.assert_not_called()

    def test_general_edits_and_manual_profiles_keep_their_own_renderer(self):
        plan=self.plan.return_value[0]
        with patch.object(portrait,'ready',return_value=True), patch.object(portrait,'render') as run:
            self.send()
            plan.update(portraitTransfer='destination')
            self.send(autoModel=False)
            self.send(imageEngine='klein4')
            plan['shape']='landscape'
            self.send()
            plan.pop('shape')
            self.settings('unrestricted')
            self.send()
            run.assert_not_called()
            self.assertEqual(self.edit.call_count,5)

    def test_failed_portrait_never_claims_success_or_starts_a_video(self):
        self.plan.return_value[0].update(steps=['edit','animate'],portraitTransfer='source',
                                         still='Transfer the face from Image 1 to Image 2.')
        with patch.object(portrait,'ready',return_value=True), patch.object(
                portrait,'render',side_effect=ValueError('Please crop each photo to the person you want.')):
            _,_,reply=self.send()
        self.assertIn('Please crop',reply['content'])
        self.assertEqual(self.paths(reply),[])
        self.movie.assert_not_called()
        self.edit.assert_not_called()

    def test_portrait_indicator_is_typed_and_requires_a_destination(self):
        for value in (True, '1', 'arbitrary', None, ['source']):
            self.assertNotIn('portraitTransfer',intake.validate(dict(steps=['edit'],base=2,portraitTransfer=value),''))
        for base in (0,-1,3):
            self.assertNotIn('portraitTransfer',intake.validate(dict(steps=['edit'],base=base,portraitTransfer='source'),''))
        self.assertNotIn('portraitTransfer',intake.validate(dict(steps=['answer'],base=1,portraitTransfer='source'),''))
        self.assertEqual(intake.validate(dict(steps=['edit'],base=1,portraitTransfer='source'),'')['portraitTransfer'],'source')

    def test_retry_keeps_reference_numbers_after_a_mixed_upload_and_path_turn(self):
        token = chat.uid()
        upload = f.DATA/'uploads'/token
        Image.new('RGB', (12, 12), 'green').save(upload, format='PNG')
        with self.db:
            self.db.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',
                            (token, 'example.png', str(upload), 'image/png', upload.stat().st_size, time.time()))
        self.plan.return_value = (dict(steps=['edit'],base=3,still='Transfer the pattern from Image 2 to Image 3, using the palette of Image 1.'), '')
        view, user, _ = self.send(files=[{'kind':'upload', 'id':token}])
        expected = 'Put the pattern from\nImage 2\non the balloon in\nImage 3'
        self.assertEqual(self.plan.call_args.args[:2], (expected, 3))
        prompt = self.edit.call_args.args[0]
        self.assertIn('from Image 3 to Image 1, using the palette of Image 2.',prompt)
        self.assertEqual(self.edit.call_args.kwargs['source'], self.paths(user)[2])
        self.assertEqual(self.edit.call_args.kwargs['references'], (upload,self.paths(user)[1]))
        self.first.unlink()
        self.second.unlink()
        self.send(id=view['id'], retry=user['id'])
        self.plan.assert_called_once()
        self.assertEqual(self.edit.call_count, 2)
        original, retry = self.edit.call_args_list
        self.assertEqual(original.kwargs, retry.kwargs)
        self.assertEqual(retry.args[0], prompt)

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
        self.plan.return_value = ({'steps':['edit'],'previous':True,'base':0}, '')
        self.send(id=first['id'],leaf=output['id'],text=f'Combine {self.second} with the previous image')
        self.assertTrue(self.plan.call_args.args[2])
        self.assertEqual(self.edit.call_args.kwargs['references'],(previous,))

    def original_clip(self):
        self.plan.return_value = (dict(steps=['animate'], seconds=15, sound='silent',
                                       shape='square', shapeQuote='square'), '')
        return self.send(text=f'Animate {self.first} with a slow pan. Square, silent, 15 seconds.')

    def test_add_person_keeps_original_video_on_both_profiles_and_retry(self):
        (self.home/'modnet.onnx').touch()
        self.enterContext(patch.object(f,'config',return_value=dict(
            model='fixture',name='Test model',context=8192,tools=True,vision=True)))
        self.enterContext(patch.object(media_profiles,'folder',return_value=self.home))
        self.enterContext(patch.object(video_edit,'probe',return_value=dict(
            size=(384,384),fps='24',frames=360,audio=False)))
        def composite(source,layer,method,side,output,job,notify):
            self.assertEqual(source,original)
            self.assertEqual((method,side),('person','right'))
            self.assertNotEqual(layer,source)
            self.assertTrue(layer.is_file())
            self.clip('','',output,notify,job)
            return dict(method=method,frames=360,audioCopied=False)
        mix=self.enterContext(patch.object(video_edit,'composite',side_effect=composite))
        for mode,engine in [('normal','ltx'),('unrestricted','ltx-open')]:
            self.settings(mode)
            view,_,clip=self.original_clip()
            [original]=self.paths(clip)
            original.with_suffix('.jpg').unlink()
            self.plan.return_value=(dict(steps=['edit','animate'], fromVideo=True,
                videoEdit='person',side='right',base=2,language='en'),'')
            request=dict(leaf=clip['id'],text=f'Have this person join on the right. {self.second}')
            for retry in (False,True):
                mix.reset_mock()
                self.movie.reset_mock()
                review=dict(status='uncertain' if retry else 'pass',frames=3,correction='',
                            summary='The hand is unclear.' if retry else 'I replaced the entire scene.')
                with patch.object(media_review,'inspect',return_value=review) as check:
                    _,user,output=self.send(id=view['id'],**request)
                self.assertEqual(check.call_args.kwargs['references'],tuple(self.paths(user)))
                self.assertNotIn('replaced the entire scene',output['content'])
                self.assertEqual('hand is unclear' in output['content'],retry)
                self.assertNotIn('failed', self.states(output['trace']['workflow']),output['content'])
                self.assertNotIn('Which image',output['content'])
                self.assertIn('timing',output['content'])
                [revised]=self.paths(output)
                self.assertEqual(revised.suffix,'.mp4')
                self.assertNotEqual(revised,original)
                mix.assert_called_once()
                self.movie.assert_called_once()
                self.assertFalse(mix.call_args.args[1].exists())
                self.assertEqual(self.movie.call_args.kwargs['engine'],engine)
                self.assertEqual(self.movie.call_args.kwargs['source'],self.paths(user)[0])
                self.assertEqual(output['trace']['videoAudit']['frames'],360)
                self.assertEqual(output['trace']['videoSourceId'],clip['attachments'][0]['id'])
                self.assertEqual(user['trace']['videoEdit'],'person')
                request=dict(retry=user['id'],retryReply=output['id'])
        self.edit.assert_not_called()

    def test_clip_guide_is_only_a_reference_for_full_frame_edit_and_retry(self):
        view,_,clip=self.original_clip()
        [original]=self.paths(clip)
        original.with_suffix('.jpg').unlink()
        self.plan.return_value=(dict(steps=['edit','animate'],fromVideo=True,base=2,videoEdit='propagate'),'')
        self.enterContext(patch.object(video_edit,'probe',return_value=dict(
            size=(384,384),fps='24',frames=360,audio=False)))
        def guide(command,*args):
            self.assertIn(original,command)
            Image.new('RGB',(16,16),'navy').save(command[-1])
        self.enterContext(patch.object(video_edit.media_render,'run',side_effect=guide))
        def compose(source,layer,method,side,output,job,notify):
            self.assertEqual(source,original)
            self.assertEqual(method,'propagate')
            self.assertEqual(layer,still)
            self.clip('','',output,notify,job)
            return dict(method=method,frames=360,audioCopied=False)
        mix=self.enterContext(patch.object(video_edit,'composite',side_effect=ValueError('Interrupted edit')))
        self.movie.reset_mock()
        _,user,partial=self.send(id=view['id'],leaf=clip['id'],text=f'Add this balloon. {self.second}')
        self.assertIn('Interrupted edit',partial['content'])
        [still]=self.paths(partial)
        self.assertEqual(mix.call_args.args[:2],(original,still))
        self.assertFalse(list(f.GENERATED.glob('Guide-*')))
        mix.side_effect=compose
        _,_,output=self.send(id=view['id'],retry=user['id'],retryReply=partial['id'])
        self.assertIn('timing',output['content'])
        self.assertNotIn('Which image',output['content'])
        self.assertEqual(output['attachments'][-1]['mime'],'video/mp4')
        self.movie.assert_not_called()
        self.edit.assert_called_once()

    def test_video_followup_composites_new_path_with_selected_clip_and_retries_from_copies(self):
        self.settings('unrestricted')
        view, original, clip = self.original_clip()
        [path] = self.paths(clip)
        # A newer video from the same original message is on a different branch.
        _, _, sibling = self.send(id=view['id'], retry=original['id'], retryReply=clip['id'])
        self.assertNotEqual(self.paths(sibling), [path])
        self.first.unlink()
        self.plan.return_value = (dict(steps=['edit','animate'], fromVideo=True, base=2), '')
        _, user, output = self.send(id=view['id'], leaf=clip['id'],
                                    text=f'Add the balloon in {self.second} to the same video.')
        [copy] = self.paths(user)
        [still, revised] = self.paths(output)
        self.assertEqual(user['trace']['videoSourceId'], clip['attachments'][0]['id'])
        self.assertEqual(user['trace']['sourceImageCount'], 1)
        self.assertEqual(self.edit.call_args.kwargs['source'], path.with_suffix('.jpg'))
        self.assertEqual(self.edit.call_args.kwargs['references'], (copy,))
        self.assertEqual(self.movie.call_args.kwargs['source'], still)
        self.assertNotEqual(revised, path)
        self.assertTrue(path.is_file())
        self.assertEqual(output['attachments'][-1]['mime'], 'video/mp4')
        self.assertEqual(output['trace']['videoEngine'], 'ltx-open')
        prompt, shape = self.movie.call_args.args[:2]
        self.assertEqual(shape, 'square')
        self.assertEqual(self.movie.call_args.kwargs['seconds'], 15)
        self.assertEqual(self.movie.call_args.kwargs['sound'], 'silent')
        self.assertIn('slow pan', prompt)
        self.assertIn('Add the balloon', prompt)
        self.assertNotIn(str(self.home), prompt)
        self.second.unlink()
        with patch.object(local_references, '_copy', side_effect=AssertionError('unexpected reread')):
            _, retried, again = self.send(id=view['id'], retry=user['id'], retryReply=output['id'])
        self.assertEqual(self.paths(retried), [copy])
        self.assertEqual(self.edit.call_args.kwargs['source'], path.with_suffix('.jpg'))
        self.assertEqual(self.edit.call_args.kwargs['references'], (copy,))
        self.assertEqual(self.movie.call_args.args[:2], (prompt, shape))
        self.assertEqual(again['attachments'][-1]['mime'], 'video/mp4')
        self.confirm.assert_not_called()
        self.web.assert_not_called()

    def test_video_followup_without_files_and_an_independent_new_animation(self):
        view, _, clip = self.original_clip()
        self.plan.return_value = (dict(steps=['animate'], fromVideo=True), '')
        _, user, output = self.send(id=view['id'], leaf=clip['id'], text='Pan in the opposite direction.')
        self.assertFalse(user['attachments'])
        self.assertEqual(self.movie.call_args.kwargs['source'], self.paths(clip)[0].with_suffix('.jpg'))
        self.assertIn('slow pan', self.movie.call_args.args[0])
        self.assertIn('opposite direction', self.movie.call_args.args[0])
        self.assertEqual(self.movie.call_args.args[1], 'square')
        self.assertEqual(self.movie.call_args.kwargs['seconds'], 15)
        self.assertEqual(self.movie.call_args.kwargs['sound'], 'silent')
        self.plan.return_value = (dict(steps=['animate']), '')
        _, fresh, other = self.send(id=view['id'], leaf=output['id'],
                                    text=f'Make a separate animation of {self.second} rising.')
        self.assertNotIn('videoSourceId', fresh['trace'])
        self.assertEqual(self.movie.call_args.kwargs['source'], self.paths(fresh)[0])
        self.assertNotIn('slow pan', self.movie.call_args.args[0])
        self.assertEqual(other['trace']['videoShape'], 'portrait')
        self.assertEqual(other['trace']['videoSeconds'], media_profiles.DEFAULTS['normal']['seconds'])
        self.assertEqual(other['trace']['videoSound'], media_profiles.DEFAULTS['normal']['sound'])
        self.edit.assert_not_called()

    def test_repeat_motion_on_a_new_subject_does_not_merge_frames(self):
        view, _, clip = self.original_clip()
        self.plan.return_value = (dict(steps=['animate'],repeatMotion=True), '')
        _, user, output = self.send(id=view['id'], leaf=clip['id'],
                                    text=f'Do that same movement on {self.second} alone.')
        self.assertIn('slow pan', self.movie.call_args.args[0])
        self.assertEqual(self.movie.call_args.kwargs['source'], self.paths(user)[0])
        self.assertEqual(self.movie.call_args.kwargs['seconds'], 15)
        self.assertEqual(output['trace']['videoShape'], 'portrait')
        self.assertEqual(output['trace']['motionSourceId'], clip['attachments'][0]['id'])
        self.edit.assert_not_called()

    def test_resume_failed_animation_by_followup_or_retry_from_verified_still(self):
        view, _, clip = self.original_clip()
        self.plan.return_value = (dict(steps=['edit','animate'],fromVideo=True,base=2), '')
        self.fail_video=True
        _, user, partial = self.send(id=view['id'], leaf=clip['id'],
                                     text=f'Add the balloon in {self.second} and let it rise.')
        [still] = self.paths(partial)
        self.assertIn('interrupted',partial['content'])
        self.paths(clip)[0].with_suffix('.jpg').unlink()
        self.fail_video=False
        self.plan.return_value = (dict(steps=['animate'], fromVideo=True), '')
        _, _, resumed = self.send(id=view['id'], leaf=partial['id'], text='Finish the animation.')
        self.assertEqual(self.movie.call_args.kwargs['source'], still)
        self.assertIn('let it rise', self.movie.call_args.args[0])
        self.assertEqual(resumed['trace']['videoShape'], 'square')
        self.assertEqual(resumed['trace']['videoSeconds'], 15)
        self.assertIn('saved scene',resumed['content'])
        _, _, retried = self.send(id=view['id'], retry=user['id'], retryReply=partial['id'])
        self.assertEqual(retried['attachments'][-1]['mime'], 'video/mp4')
        self.assertEqual(self.movie.call_args.kwargs['source'], still)
        self.assertEqual(self.edit.call_count,1)

    def test_retry_legacy_text_reply_after_video_can_only_recover_an_explicit_media_followup(self):
        view, _, clip = self.original_clip()
        self.plan.return_value = (dict(steps=['answer']), '')
        self.stream.side_effect=[('I could not find a picture.', [])]
        with patch.object(intake, 'needs_pixels', return_value=False):
            _, user, answer = self.send(id=view['id'],leaf=clip['id'],web='off',
                                        text=f'Add the balloon from {self.second} to the same scene.')
        self.assertFalse(user['attachments'])
        self.plan.return_value=(dict(steps=['edit','animate'],fromVideo=True,base=2),'')
        self.confirm.return_value=True
        _, _, result=self.send(id=view['id'],retry=user['id'],retryReply=answer['id'],web='off')
        self.assertTrue(self.plan.call_args.kwargs['clip_only'])
        self.confirm.assert_called_once()
        self.assertEqual(result['attachments'][-1]['mime'],'video/mp4')

    def test_video_retry_requires_fresh_inline_approval_for_unbound_path_even_with_full_access(self):
        view, _, clip = self.original_clip()
        self.settings(access='off')
        self.plan.side_effect = lambda *a: (dict(steps=['edit','animate'], fromVideo=True, base=2), '')
        with patch.object(local_references, '_copy', wraps=local_references._copy) as read:
            _, user, failed = self.send(id=view['id'], leaf=clip['id'],
                                        text=f'Also include the balloon from {self.second}.')
            self.assertTrue(user['trace']['unboundPaths'])
            self.assertFalse(user['attachments'] or failed['attachments'])
            self.settings(access='full')
            _, _, declined = self.send(id=view['id'], retry=user['id'], retryReply=failed['id'])
            self.confirm.assert_called_once()
            message = self.confirm.call_args.args[3]
            self.assertIn(str(self.second), message)
            self.assertNotIn(str(self.first), message)
            self.assertIn('declined', declined['content'])
            self.assertFalse(declined['attachments'])
            _, _, blocked = self.send(id=view['id'], retry=user['id'])
            self.assertFalse(blocked['attachments'])
            self.confirm.assert_called_once()
            read.assert_not_called()
            self.movie.assert_called_once()
            self.confirm.return_value = True
            _, accepted, result = self.send(id=view['id'], retry=user['id'], retryReply=declined['id'])
            self.assertEqual(self.confirm.call_count, 2)
            read.assert_called_once()
            self.assertEqual(read.call_args.args[0], self.second)
            self.assertNotIn('unboundPaths', accepted['trace'])
            self.assertEqual(result['attachments'][-1]['mime'], 'video/mp4')

    def test_text_intake_gets_only_the_selected_prior_exchange_with_paths_removed(self):
        seen = []
        def capture(text, count, prior, first, job):
            seen.append((job.get('_priorTopic'), job.get('_priorReply')))
            return dict(steps=['answer']), ''
        self.plan.side_effect = capture
        self.stream.side_effect = [('Earlier answer.', []), ('The second option is a blue balloon.', []),
                                   ('Different branch.', []), ('It floats.', [])]
        view, _, _ = self.send(text='Start a list.', web='off')
        _, user, reply = self.send(id=view['id'], text='What is the second option?', web='off')
        # Use a saved reply containing a local path without granting access to that file.
        with self.db:
            self.db.execute('UPDATE messages SET content=? WHERE id=?',
                            (reply['content']+' See '+str(self.second), reply['id']))
        self.send(id=view['id'], retry=user['id'], retryReply=reply['id'], web='off')
        self.send(id=view['id'], leaf=reply['id'], text='What does it do?', web='off')
        self.assertEqual(seen[0], (None, None))
        self.assertEqual(seen[-1], ('What is the second option?', 'The second option is a blue balloon. See Image 1'))
        self.assertNotIn('_priorReply', self.plan.call_args.args[-1])
        self.confirm.assert_not_called()
        self.edit.assert_not_called()
        self.movie.assert_not_called()

    def test_followups_edit_only_the_latest_result_and_retry_keeps_its_source(self):
        view, originals, output = self.send()
        self.assertEqual(len(self.paths(originals)), 2)
        # A vague "previous" flag, even with stale numbering, does not ask
        # for another composite of the two inputs and the finished image.
        for text, extra in [('Can you adjust the lighting and hair to match better?', {}),
                            ('Soften the shadows a little more.', {'base':2})]:
            [source] = self.paths(output)
            self.plan.return_value = (dict(steps=['edit'], previous=True, **extra), '')
            _, user, output = self.send(id=view['id'], leaf=output['id'], text=text)
            self.assertEqual(self.states(output['trace']['workflow'])['edit'], 'done')
            self.assertEqual(self.edit.call_args.kwargs['source'], source)
            self.assertEqual(self.edit.call_args.kwargs['references'], ())
            self.assertEqual(self.review.call_args.kwargs['references'], (source,))
            self.assertEqual(len(self.paths(output)), 1)

        before = self.paths(user)
        self.assertLessEqual(len(before), 1)
        _, _, retry = self.send(id=view['id'], retry=user['id'], retryFrom=output['id'])
        self.assertEqual(self.states(retry['trace']['workflow'])['edit'], 'done')
        self.assertEqual(self.paths(user), before)
        self.assertEqual(self.edit.call_args.kwargs['source'], source)
        self.assertEqual(self.edit.call_args.kwargs['references'], ())
        self.assertNotEqual(self.paths(retry), self.paths(output))

    def test_followup_skips_failed_turn_copies_and_other_branches(self):
        view, originals, result = self.send()
        [source] = self.paths(result)
        # A retry creates a newer sibling outside the selected branch.
        _, _, sibling = self.send(id=view['id'], retry=originals['id'], retryFrom=result['id'])
        self.assertNotEqual(self.paths(sibling), [source])
        self.plan.return_value = (dict(steps=['edit']), '')
        with patch.object(f, 'generate', side_effect=ValueError('Interrupted edit.')):
            _, _, failed = self.send(id=view['id'], leaf=result['id'], text='Make it brighter.')
        self.assertEqual(self.states(failed['trace']['workflow'])['edit'], 'failed')
        self.assertFalse(self.paths(failed))
        self.plan.return_value = (dict(steps=['edit'], previous=True), '')
        _, _, reply = self.send(id=view['id'], leaf=failed['id'], text='Use a softer light instead.')
        self.assertEqual(self.states(reply['trace']['workflow'])['edit'], 'done')
        self.assertEqual(self.edit.call_args.kwargs['source'], source)
        self.assertEqual(self.edit.call_args.kwargs['references'], ())

    def test_followup_uses_named_input_across_refinements_without_aliases(self):
        view, originals, output = self.send()
        [a,b] = self.paths(originals)
        base = self.paths(output)[0]
        self.plan.return_value = (dict(steps=['edit'], history=['result'], base=1), '')
        _, turn, edited = self.send(id=view['id'], text='Use a softer finish.')
        self.assertFalse(turn['attachments'])
        self.assertEqual(self.paths(turn), [])
        self.plan.return_value = (dict(steps=['edit'], base=1, history=['result','input2'],
            still='Use the lighting from Image 2 in Image 1.'), '')
        _, named, reply = self.send(id=view['id'], text='Can you match the warm lighting from the second image?')
        self.assertFalse(named['attachments'])
        self.assertEqual(named['trace']['historyIds'],
                         [edited['attachments'][0]['id'], originals['attachments'][1]['id']])
        self.assertEqual(self.edit.call_args.kwargs['source'], self.paths(edited)[0])
        self.assertEqual(self.edit.call_args.kwargs['references'], (b,))
        self.assertEqual(self.paths(named), [])
        self.assertIn('Original image 2', reply['trace']['workflow']['steps'][1]['detail'])
        self.send(id=view['id'], retry=named['id'], retryFrom=reply['id'])
        self.assertEqual(self.edit.call_args_list[-1].kwargs, self.edit.call_args_list[-2].kwargs)
        self.plan.return_value = (dict(steps=['edit'], base=1, history=['result','input1'],
            still='Give Image 1 the material in Image 2.'), '')
        self.send(id=view['id'], text='Apply the texture of the original first photo.')
        self.assertEqual(self.edit.call_args.kwargs['references'], (a,))
        self.assertNotEqual(base, self.edit.call_args.kwargs['source'])

    def test_followup_after_targeting_an_original_keeps_its_numbered_siblings(self):
        view, originals, output = self.send()
        a,b = self.paths(originals)
        self.plan.return_value = (dict(steps=['edit'], history=['input1']), '')
        _, _, edited = self.send(id=view['id'], text='Darken just the first original.')
        self.assertEqual(self.edit.call_args.kwargs['source'], a)
        self.plan.return_value = (dict(steps=['edit'], base=1, history=['result','input2'],
            still='Add the object from Image 2 to Image 1.'), '')
        self.send(id=view['id'], text='Now add the object from the second one.')
        self.assertEqual(self.edit.call_args.kwargs['source'], self.paths(edited)[0])
        self.assertEqual(self.edit.call_args.kwargs['references'], (b,))

    def test_followup_legacy_failures_recover_on_retry_with_no_new_desktop_access(self):
        import importer
        view, originals, output = self.send()
        [a,b] = self.paths(originals)
        [last] = self.paths(output)
        def legacy(text, sources, step):
            plan = dict(steps=['edit'], base=1, previous=True, still='Keep the scene intact.')
            trace = dict(workflowPlan=plan, uploadCount=0, renderSettings={})
            if step == 'prompt':
                trace.update(sourceImage=True, sourceImageCount=len(sources))
            failure = dict(workflow=dict(steps=[dict(kind=step, status='failed')]))
            with self.db:
                mid = importer.append(self.db, view['id'], 'user', text)
                for path in sources:
                    chat.add_file(self.db, view['id'], mid, path, mime='image/png')
                rid = importer.append(self.db, view['id'], 'assistant', 'Failed', mid)
                for row, data in ((mid,trace),(rid,failure)):
                    self.db.execute('INSERT INTO traces VALUES(?,?)', (row,json.dumps(data)))
            return dict(id=view['id'],retry=mid,retryFrom=rid)
        fail1=legacy('Revise the shadows.', [a,b,last], 'prompt')
        fail2=legacy('Match the light from the second photo.', [last,last], 'files')
        self.first.unlink()
        self.second.unlink()
        self.settings(access='off')
        self.plan.return_value = (dict(steps=['edit'], previous=True, history=['result','input2'], base=1,
                                       still='Give Image 1 the light from Image 2.'), '')
        _, turn, result=self.send(**fail2)
        self.assertEqual(self.edit.call_args.kwargs['source'], last)
        self.assertEqual(self.edit.call_args.kwargs['references'], (b,))
        self.assertFalse(turn['attachments'])
        self.assertEqual(self.paths(turn), [last,last])  # shared old message unchanged
        self.assertEqual(self.states(result['trace']['workflow'])['edit'], 'done')
        self.plan.return_value = (dict(steps=['edit'], previous=True, history=['result']), '')
        _, turn, result=self.send(**fail1)
        self.assertEqual(self.edit.call_args.kwargs['source'], last)
        self.assertEqual(self.edit.call_args.kwargs['references'], ())
        self.assertEqual(self.paths(turn), [a,b,last])
        self.assertFalse(turn['attachments'])
        self.assertEqual(self.states(result['trace']['workflow'])['edit'], 'done')
        self.confirm.assert_not_called()

    def test_followup_retry_cannot_silently_substitute_a_different_source(self):
        view, _, result = self.send()
        self.plan.return_value = (dict(steps=['edit'],history=['result']), '')
        _, user, output = self.send(id=view['id'],text='Make the scene brighter.')
        with self.db:
            self.db.execute('DELETE FROM attachments WHERE message_id=?',(result['id'],))
        self.edit.reset_mock()
        ticket=chat.begin(self.db,dict(id=view['id'],retry=user['id'],retryFrom=output['id'],
                                       _desktop=True,_autoMedia=True,_orchestrate=True))
        self.assertTrue(chat.lock.acquire(timeout=5))
        chat.lock.release()
        self.assertIn('unavailable',chat.jobs[ticket['job']]['error'])
        self.edit.assert_not_called()

    def test_failed_animation_reuses_checkpointed_photo_and_edit(self):
        text = f'Find a photo of Lake Geneva from 2022, add the balloon in {self.second}, then animate for 15 seconds.'
        plan = dict(steps=['photo','edit','animate'], subject='Lake Geneva', year=2022,
                    base=2, still='Add the balloon from Image 1 above the lake in Image 2.', motion='Let the balloon float upwards.',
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
        self.assertEqual(self.edit.call_args.kwargs['source'], photo)
        self.assertEqual(self.edit.call_args.kwargs['references'], (self.paths(user)[0],))
        self.assertIn('from Image 2 above the lake in Image 1',self.edit.call_args.args[0])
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
        self.assertEqual(reply['trace']['imageEngine'], 'omni8')
        self.assertEqual(reply['trace']['videoEngine'], media_profiles.DEFAULTS['normal']['video'])
        self.assertEqual(reply['trace']['videoSeconds'], 15)
        self.assertEqual(reply['trace']['videoSound'], 'generated')
        self.assertIn(source, reply['content'])
        self.assertTrue(reply['trace']['workflow']['compound'])
        self.assertEqual(self.states(reply['trace']['workflow'])['review'], 'skipped')
        self.assertEqual(self.states(reply['trace']['workflow'])['animate'], 'done')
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

    def test_failed_edit_retries_once_then_stops_before_animation(self):
        self.plan.return_value=(dict(steps=['edit','animate'],base=2,still='Put Image 1 into Image 2.',
                                     motion='Float slowly.'),'')
        self.review.return_value=dict(status='mismatch',summary='The scene was replaced.',
                                      correction='Keep the base scene intact.')
        _,_,reply=self.send()
        self.assertEqual([c.kwargs['engine'] for c in self.edit.call_args_list],['omni8','klein4'])
        self.movie.assert_not_called()
        self.assertIn('scene was replaced',reply['content'])
        self.assertEqual(self.states(reply['trace']['workflow'])['animate'],'skipped')
        self.assertEqual(self.paths(reply),[])
        self.assertEqual(list(f.GENERATED.iterdir()),[])

    def test_second_correction_requires_new_evidence_and_has_hard_budget(self):
        first=dict(status='mismatch',summary='Wrong scene.',correction='Keep framing.')
        second=dict(status='mismatch',summary='A yellow cast covers the corner.',correction='Use neutral lighting.')
        third=dict(status='mismatch',summary='The object is missing.',correction='Retain the object.')
        for terminal in (self.pass_result,third):
            self.edit.reset_mock()
            self.review.side_effect=[first,second,terminal]
            _,_,reply=self.send()
            self.assertEqual(self.edit.call_count,3)
            self.assertIn('Keep framing.',self.edit.call_args.args[0])
            self.assertIn('Use neutral lighting.',self.edit.call_args.args[0])
            self.assertEqual(len(self.paths(reply)),int(terminal==self.pass_result))

    def test_revised_edit_keeps_only_the_successful_output(self):
        self.review.side_effect=[dict(status='mismatch',summary='Wrong scene.',correction='Keep framing.'), self.pass_result]
        _,_,reply=self.send()
        self.assertIn('Keep framing.',self.edit.call_args.args[0])
        self.assertEqual(reply['trace']['imageEngine'],'klein4')
        self.assertEqual(reply['content'],self.pass_result['summary'])
        self.assertEqual(list(f.GENERATED.iterdir()),self.paths(reply))
        self.assertEqual(len(self.paths(reply)),1)

    def test_manual_multiple_images_still_bind_roles_and_preserve_explicit_choices(self):
        _,sources,_=self.send()
        files=[dict(kind='attachment',id=a['id']) for a in sources['attachments']]
        options=dict(files=files,picture=True,imageEngine='klein4',pictureShape='square',
                     text='Put the pattern from Image 1 on the balloon in Image 2.')
        view,user,reply=self.send(**options)
        self.assertEqual(self.edit.call_args.kwargs['engine'],'klein4')
        self.assertEqual(self.edit.call_args.kwargs['shape'],'square')
        self.assertEqual(self.edit.call_args.kwargs['source'],self.paths(user)[1])
        self.assertEqual(reply['trace']['imageOrder'],[2,1])
        self.send(id=view['id'],retry=user['id'])
        self.assertEqual(self.edit.call_args_list[-1].kwargs,self.edit.call_args_list[-2].kwargs)
        self.plan.return_value=(dict(steps=['photo','edit'],base=2),'')
        self.edit.reset_mock()
        ticket=chat.begin(self.db,dict(**options,_orchestrate=True,_desktop=True,_autoMedia=True))
        self.assertTrue(chat.lock.acquire(timeout=5))
        chat.lock.release()
        self.assertIn('single image',chat.jobs[ticket['job']]['error'])
        self.lookup.assert_not_called()
        self.edit.assert_not_called()

    def test_explicit_renderer_and_reviewed_prompts_are_never_silently_changed(self):
        self.review.return_value=dict(status='mismatch',summary='Wrong scene.',correction='Keep framing.')
        for options in (dict(imageEngine='klein4'),dict(autoModel=False),dict(promptMode='review')):
            self.edit.reset_mock()
            with patch.object(chat.media_prompt,'prepare',return_value='Use the approved version.'):
                _,_,reply=self.send(**options)
            self.edit.assert_called_once()
            self.assertFalse(self.paths(reply))

    def test_ambiguous_transfer_stops_before_render(self):
        self.plan.return_value=(dict(steps=['edit'],base=-1),'')
        _,_,reply=self.send()
        self.edit.assert_not_called()
        self.assertIn('Which image',reply['content'])

    def test_review_uses_original_numbers_at_both_ui_boundaries(self):
        def approve(review,job):
            self.assertIn('Edit Image 2 in place',review['text'])
            self.assertIn('from Image 1 on the balloon in Image 2',review['text'])
            return 'Use Image 1 to decorate the balloon in Image 2.'
        with patch.object(chat.media_prompt,'prepare',side_effect=approve):
            _,_,reply=self.send(promptMode='review')
        self.assertIn('Use Image 2 to decorate the balloon in Image 1.', self.edit.call_args.args[0])
        self.assertEqual(reply['trace']['renderPrompt'],'Use Image 1 to decorate the balloon in Image 2.')

    def test_no_checkpoint_from_sibling_reply(self):
        import workflow_runner
        self.plan.return_value = (dict(steps=['edit','animate'],base=2,still='Transfer Image 1 into Image 2.',
                                       motion='Float up slowly.'), '')
        self.fail_video=True
        view,user,first=self.send()
        _,_,second=self.send(id=view['id'],retry=user['id'],retryFrom='missing')
        self.assertNotEqual(self.paths(first),self.paths(second))
        for answer in (first,second):
            found=workflow_runner._cached(self.db,view['id'],user['id'],answer['id'])
            self.assertEqual(found['edit'][0],self.paths(answer)[0])
        self.assertEqual(workflow_runner._cached(self.db,view['id'],user['id'],user['id']),{})

    def test_interrupted_planner_can_reuse_upload_without_reimport(self):
        token = chat.uid()
        upload = f.DATA/'uploads'/token
        Image.new('RGB',(16,16),'green').save(upload,format='PNG')
        with self.db:
            self.db.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',
                            (token,'sample.png',str(upload),'image/png',upload.stat().st_size,time.time()))
        self.plan.side_effect=InterruptedError()
        ticket=chat.begin(self.db,dict(text='Change this to orange.',files=[dict(kind='upload',id=token)],
                                      _desktop=True,_orchestrate=True,_autoMedia=True))
        self.assertTrue(chat.lock.acquire(timeout=5))
        chat.lock.release()
        self.plan.side_effect=None
        self.plan.return_value=(dict(steps=['edit']), '')
        _,_,reply=self.send(id=ticket['chat'],retry=ticket['user'])
        self.assertEqual(self.edit.call_args.kwargs['source'],upload)
        self.assertEqual(len(self.paths(reply)),1)

    def test_optional_private_preview_and_no_review_fallback(self):
        self.review.side_effect=self.actual_review
        feedback=json.dumps(dict(status='pass',summary='The balloon is above the trees.',language='en',
                                 scene='preserved',change='visible',correction=''))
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
                    self.assertNotIn('?',reply['content'])
                else:
                    self.assertEqual(status,'skipped')
                    self.assertIn('could not verify',reply['content'])

    def test_review_supplies_video_and_poster_and_never_promotes_model_links(self):
        self.plan.return_value=({'steps':['film']},'A short clip')
        with patch.object(f,'config',return_value=dict(name='Test',vision=True)),patch.object(
                media_review,'inspect',return_value=dict(status='pass',summary='A flower is visible.',correction='')) as inspect:
            _, _, reply=self.send(text='Create a movie of a flower')
            self.assertIn('Single-frame preview',reply['content'])
            self.assertEqual(inspect.call_args.args[0],self.paths(reply)[0].with_suffix('.jpg'))
            self.assertTrue(inspect.call_args.args[2])
            self.assertEqual(inspect.call_args.kwargs['clip'],self.paths(reply)[0])
        for observation in ('<|tool_call>', 'Visit https://invalid.example/path','[link](file:///a)','call:tool{}'):
            self.assertIsNone(media_review.parse(json.dumps({'status':'pass','summary':observation})))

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
