"""Synthetic media and HTTP tests. No real engine, user files, or network listener."""
import contextlib
import io
import json
from email.parser import BytesHeaderParser
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image
import chat
import features as f
import image_history
import importer
import media_intent
import mobile
import workflow_runner

# A source checkout has no web.key. Never read a real signing key for this test.
with tempfile.TemporaryDirectory() as test_home, patch.object(f,'DATA',Path(test_home)):
    (f.DATA/'web.key').write_bytes(b'synthetic test key')
    import server


class Request:
    def __init__(self,data):
        self.input=io.BytesIO(data)
        self.output=io.BytesIO()
    def makefile(self,*args,**kwargs):return self.input
    def sendall(self,data):self.output.write(data)
    def settimeout(self,*args):pass


def request(route,*,handler=server.Handler,cookie='',method='GET',headers=(),body=None,host=None):
    data=b'' if body is None else json.dumps(body).encode()
    lines=[method+' '+route+' HTTP/1.1','Host: '+(host or handler.expected_host),
           'Cookie: '+cookie,'Content-Length: '+str(len(data)),*headers]
    req=Request(('\r\n'.join(lines)+'\r\n\r\n').encode()+data)
    handler(req,('127.0.0.1',44444),None)
    raw,sep,content=req.output.getvalue().partition(b'\r\n\r\n')
    assert sep
    status,fields=raw.split(b'\r\n',1)
    return int(status.split()[1]),BytesHeaderParser().parsebytes(fields),content


class MediaAPI(unittest.TestCase):
    def setUp(self):
        stack=self.stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.dir=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for folder in ('generated','uploads','imported'):(self.dir/folder).mkdir()
        self.patch=lambda obj,attr,**kw:stack.enter_context(patch.object(obj,attr,**kw))
        self.patch(chat,'DB',new=self.dir/'test.sqlite')
        self.patch(chat,'jobs',new={})
        self.patch(chat,'lock',new=threading.Lock())
        self.patch(f,'DATA',new=self.dir)
        self.patch(chat.media_profiles,'folder',return_value=self.dir/'studio-models')
        self.patch(f,'GENERATED',new=self.dir/'generated')
        self.patch(server,'SESSION',new='fixture')
        self.cookie='localai_session=fixture'
        self.patch(mobile,'SESSIONS',new={})
        self.patch(mobile,'IDLE',new=Mock(armed=False))
        self.video=SimpleNamespace(MODEL_NAME='Test video',ready=Mock(return_value=True),render=Mock(side_effect=self.render))
        self.choose=Mock(return_value=None)
        stack.enter_context(patch.dict(sys.modules,video=self.video,media_intent=SimpleNamespace(choose=self.choose)))
        self.generate=f.generate
        self.edit=self.patch(f,'generate',side_effect=self.picture)
        self.ready=self.patch(f,'image_ready',create=True,return_value=True)
        self.patch(f,'image_model_name',create=True,return_value='Test image')
        self.patch(f,'IMAGE_EDIT_NAME',create=True,new='Test editor')
        self.online=self.patch(f,'online',return_value=False)
        self.stream=self.patch(f,'stream',side_effect=AssertionError('unexpected inference'))
        self.research=self.patch(chat,'prepare_web',side_effect=AssertionError('unexpected research'))
        self.desktop=self.patch(chat,'desktop_access',side_effect=AssertionError('unexpected desktop access'))
        self.title=self.patch(chat.chat_titles,'suggest',return_value='Local media example')
        self.service=self.patch(f,'service',return_value=False)
        self.patch(f,'config',return_value={'name':'Fixture','model':'fake'})
        self.patch(server.dictation,'ready',return_value=False)
        chat.init()
        self.db=stack.enter_context(contextlib.closing(chat.connect()))
        self.data=b'\x00\x00\x00\x18ftypisom'+bytes(range(256))*600
        self.poster=b'\xff\xd8synthetic JPEG\xff\xd9'

    def render(self,prompt,shape,output,notify,job,**options):
        self.assertIs(job,chat.jobs[job['id']])
        self.assertEqual(output.parent,f.GENERATED)
        self.assertEqual(output.suffix,'.mp4')
        notify('Rendering')
        self.assertEqual(job['stage'],'Rendering')
        output.write_bytes(self.data)
        output.with_suffix('.jpg').write_bytes(self.poster)
        return output

    def picture(self,prompt,notify,job,**options):
        dest=f.GENERATED/(chat.uid()+'.png')
        Image.new('RGB',(16,24)).save(dest)
        return dest

    def upload(self,fmt='PNG',size=(18,30),orientation=None):
        token=chat.uid()
        path=self.dir/'uploads'/token
        opts={}
        if orientation:
            exif=Image.Exif()
            exif[274]=orientation
            opts['exif']=exif
        Image.new('RGB',size).save(path,format=fmt,**opts)
        with self.db:self.db.execute('INSERT INTO pending VALUES (?,?,?,?,?,?)',
            (token,'frame.'+fmt.lower(),str(path),'image/'+fmt.lower(),path.stat().st_size,time.time()))
        return {'kind':'upload','id':token},path

    def send(self,fail=False,**options):
        d={'text':'Create a scene','web':'on','tools':True,'_desktop':True,**options}
        ticket=server.api(self.db,'send',d)
        job=chat.jobs[ticket['job']]
        with chat.lock:pass
        self.assertTrue(job['done'])
        for key in ('video','videoShape','picture','pictureShape','sourceImage','editRegion'):
            self.assertEqual(ticket.get(key),job.get(key))
        if fail:self.assertTrue(job.get('error'))
        else:self.assertNotIn('error',job)
        return job

    def detail(self,job):
        return server.api(self.db,'detail',{'id':job['chat'],'leaf':job.get('reply',job['user'])})['messages']

    def prompt_job(self, **args):
        d=dict(text='A clock', picture=True)
        if not args.get('_autoMedia'):d['promptMode']='review'
        ticket=server.api(self.db,'send',{**d, **args})
        job=chat.jobs[ticket['job']]
        def cleanup():
            job['cancel']=True
            if chat.lock.acquire(timeout=3):chat.lock.release()
        self.addCleanup(cleanup)
        until=time.monotonic()+3
        while not job.get('promptReview') and not job['done'] and time.monotonic()<until:
            time.sleep(.005)
        snapshot=server.api(self.db,'job',{'id':job['id']})
        self.assertIn('promptReview',snapshot)
        self.assertFalse(any(k.startswith('_') for k in snapshot))
        return job,snapshot['promptReview']

    def test_editable_review_requires_one_explicit_approval(self):
        import media_prompt
        rewrite=self.patch(media_prompt,'rewrite',return_value='A large clock')
        item,path=self.upload()
        job,review=self.prompt_job(files=[item])
        self.assertEqual((review['original'],review['proposed']),('A clock','A large clock'))
        self.assertEqual(self.detail(job)[0]['content'],'A clock')
        approve=dict(id=job['id'],token=review['token'],text='A small clock')
        for change in (dict(token='stale'),dict(text=' '),dict(text='x'*16001),dict(text=3),
                       dict(text='nul\x00'),dict(text='\ud800')):
            with self.assertRaises(ValueError):
                server.api(self.db,'approve-media',{**approve,**change})
        self.edit.assert_not_called()
        self.assertEqual(server.api(self.db,'approve-media',approve),{'ok':True})
        with self.assertRaises(ValueError):server.api(self.db,'approve-media',approve)
        with chat.lock:pass
        self.assertNotIn('error',job)
        self.assertNotIn('promptReview',job)
        self.assertEqual(self.edit.call_args.args[0],'A small clock')
        self.assertEqual(self.edit.call_args.kwargs['source'],path)
        user,answer=self.detail(job)
        self.assertEqual(user['content'],'A clock')
        self.assertNotIn('renderPrompt',user['trace'])
        self.assertEqual(answer['trace']['renderPrompt'],'A small clock')
        self.assertEqual(answer['trace']['promptMode'],'review')
        # Retrying a reviewed request must present a fresh gate.
        retry,r=self.prompt_job(id=job['chat'],retry=job['user'],promptMode='original')
        self.assertNotEqual(review['token'],r['token'])
        server.api(self.db,'stop',dict(id=retry['id']))
        with chat.lock:pass
        self.assertIn('stopped',retry['error'])
        self.assertNotIn('promptReview',retry)
        self.assertEqual(self.edit.call_count,1)
        self.assertEqual(rewrite.call_count,2)

    def test_video_review_fallback_cancel_and_timeout(self):
        import media_prompt
        self.patch(media_prompt,'rewrite',side_effect=ValueError('bad response'))
        j,r=self.prompt_job(picture=False,video=True)
        self.assertIn('warning',r)
        self.assertEqual(r['proposed'],'A clock')
        self.video.render.assert_not_called()
        server.api(self.db,'stop',{'id':j['id']})
        with self.assertRaises(ValueError):
            server.api(self.db,'approve-media',dict(id=j['id'],token=r['token'],text='Late'))
        with chat.lock:pass
        self.assertIn('stopped',j['error'])
        with patch.object(media_prompt,'REVIEW_SECONDS',.01):
            failed=self.send(video=True,promptMode='review',fail=True)
        self.assertIn('expired',failed['error'])
        self.assertNotIn('promptReview',failed)
        self.video.render.assert_not_called()
        self.assertFalse(chat.lock.locked())

    def test_invalid_prompts_and_bad_rewrites_cannot_start_render(self):
        import media_prompt
        with self.assertRaises(ValueError):self.send(picture=True,promptMode=['review'])
        local=self.patch(media_prompt.online_research,'_local')
        for bad in ('', 'Not JSON', '{"prompt":""}', '{"prompt":22}', '{"prompt":"ok","tools":[]}'):
            local.return_value=bad
            self.assertIn('Nothing was rendered',self.send(picture=True,promptMode='enhanced',fail=True)['error'])
        self.edit.assert_not_called()

    def test_prompt_modes_on_implicit_video_and_enhanced_image(self):
        import media_prompt
        local=self.patch(media_prompt.online_research,'_local',return_value='{"prompt":"A copper clock."}')
        self.send(picture=True,text='Original wording.')
        local.assert_not_called()
        self.assertEqual(self.edit.call_args.args[0],'Original wording.')
        job=self.send(picture=True,promptMode='enhanced',text='New clock')
        self.assertEqual(self.edit.call_args.args[0],'A copper clock.')
        user,answer=self.detail(job)
        self.assertEqual(user['content'],'New clock')
        self.assertEqual(answer['trace']['renderPrompt'],'A copper clock.')
        self.choose.return_value='video'
        prefs=chat.media_profiles.read(self.db)
        for settings in prefs.values():settings['promptMode']='review'
        server.api(self.db,'media',prefs)
        job,r=self.prompt_job(picture=False,_autoMedia=True)
        self.assertEqual(r['proposed'],'A copper clock.')
        self.video.render.assert_not_called()
        self.assertEqual(json.loads(local.call_args.args[1]),dict(request='A clock',kind='video',
                         reference=False,selection=False,layout='landscape',seconds=5,sound='silent'))
        server.api(self.db,'approve-media',dict(id=job['id'],text=r['original'],token=r['token']))
        with chat.lock:pass
        self.assertEqual(self.video.render.call_args.args[0],'A clock')
        self.assertEqual(self.detail(job)[-1]['trace']['promptMode'],'review')
        self.research.assert_not_called()
        self.desktop.assert_not_called()

    def test_per_profile_defaults_and_retries_in_history(self):
        import audiovisual
        wanted={'normal':('klein4','ltx'),'unrestricted':('klein9','ltx-open')}
        with patch.object(chat.media_profiles,'supplied',return_value=True), \
             patch.object(chat.media_profiles,'installed',return_value=True), \
             patch.object(audiovisual,'render',side_effect=self.render) as render:
            for mode,(image,video) in wanted.items():
                with patch.object(server.model_profiles,'read',return_value={'active':mode,mode:'fixture'}):
                    state=server.api(self.db,'status',{})
                    self.assertEqual(state['media'][mode]['video'],video)
                    job=self.send(picture=True)
                    self.assertEqual(job['imageEngine'],image)
                    job=self.send(video=True)
                    for msg in self.detail(job):
                        self.assertEqual(msg['trace']['videoEngine'],video)
                        self.assertEqual(msg['trace']['videoSeconds'],10)
                        self.assertEqual(msg['trace']['videoSound'],'generated')
                    self.assertEqual(render.call_args.kwargs,dict(engine=video,seconds=10,sound='generated'))
                    self.send(id=job['chat'],retry=job['user'],videoEngine='fastwan',videoSeconds=5,videoSound='silent')
                    self.assertEqual(render.call_args.kwargs,dict(engine=video,seconds=10,sound='generated'))
                    self.send(video=True,videoSeconds=20,videoSound='silent')
                    self.assertEqual(render.call_args.kwargs,dict(engine=video,seconds=20,sound='silent'))
            with chat.lock:
                with self.assertRaises(ValueError):server.api(self.db,'media',{})
            with self.assertRaises(ValueError):self.send(video=True,videoSound='../../music')

    def test_preferences_do_not_override_media_validation(self):
        old=chat.media_profiles.read(self.db)
        updated=server.api(self.db,'preferences',{'agents':'off','mediaProfiles':{},'web':'off'})
        self.assertEqual(updated['agents'],'off')
        self.assertEqual(chat.media_profiles.read(self.db),old)
        self.assertEqual(server.api(self.db,'preferences',{'agents':'invalid'})['agents'],'off')

    def test_video_only_bypasses_chat_and_saves_metadata(self):
        for shape in ('landscape','portrait','square'):
            kwargs={'videoShape':shape} if shape!='landscape' else {}
            job=self.send(video=True,text='   '+'A mountain in light rain. '*5,**kwargs)
            user,answer=self.detail(job)
            self.assertEqual(self.video.render.call_args.args[:2],(user['content'],shape))
            self.assertEqual(self.video.render.call_args.kwargs,{})
            self.assertEqual(answer['trace']['model'],'Test video')
            self.assertEqual(answer['trace']['tools'],['Video generation'])
            self.assertEqual(len(answer['attachments']),1)
            self.assertEqual(answer['attachments'][0]['mime'],'video/mp4')
            for item in (user,answer):
                self.assertTrue(item['trace']['video'])
                self.assertEqual(item['trace']['videoShape'],shape)
                self.assertNotIn('path',json.dumps(item))
            self.assertEqual(server.api(self.db,'sidebar',{'watch':job['chat']})['title'], self.title.return_value)
        self.assertEqual(self.title.call_count,3)
        for mock in (self.online,self.choose,self.service,self.desktop,self.stream,self.research,self.edit):
            mock.assert_not_called()

    def test_video_context_is_lazy_and_separate_from_image_inputs(self):
        job=self.send(video=True,text='Animate "/private/original with spaces.png" in a gentle breeze.',
                      videoShape='portrait')
        cid=job['chat']
        aid=self.detail(job)[-1]['attachments'][0]['id']
        clip=self.video.render.call_args.args[2]
        poster=clip.with_suffix('.jpg')
        with patch.object(f,'allowed_file',side_effect=AssertionError('premature file access')):
            history=image_history.recent(self.db,cid)
        self.assertEqual((history.recent,history.views),([],{}))
        video=history.video
        self.assertEqual(video.id,aid)
        self.assertEqual(video.settings,dict(videoShape='portrait',videoSeconds=5,videoSound='silent'))
        self.assertEqual(video.motion,'Animate "Image 1" in a gentle breeze.')
        with self.assertRaisesRegex(ValueError,'previous video'):video.frame()  # broken fixture JPEG
        Image.new('RGB',(16,24)).save(poster)
        self.assertEqual(video.frame(),poster)
        original=poster.rename(f.GENERATED/'different.jpg')
        poster.symlink_to(original)
        with self.assertRaisesRegex(ValueError,'previous video'):video.frame()
        poster.unlink()
        original.rename(poster)
        clip.unlink()
        with self.assertRaisesRegex(ValueError,'previous video'):video.frame()
        clip.symlink_to(self.dir/'uploads'/'missing.mp4')
        with self.assertRaisesRegex(ValueError,'previous video'):video.frame()

    def test_video_context_tracks_selected_branch_across_failed_turn_and_still(self):
        job=self.send(video=True,text='Pan across the mountains.')
        cid=job['chat']
        aid=self.detail(job)[-1]['attachments'][0]['id']
        sibling=self.send(id=cid,retry=job['user'])
        other=self.detail(sibling)[-1]['attachments'][0]['id']
        self.assertEqual(image_history.recent(self.db,cid).video.id,other)
        with self.db:
            follow=importer.append(self.db,cid,'user','Add this bird.',job['reply'])
            failed=importer.append(self.db,cid,'assistant','Please try again.',follow)
            retry=importer.append(self.db,cid,'user','Try again.',failed)
        self.assertEqual(image_history.branch(self.db,cid,retry).video.id,aid)
        self.assertIsNone(image_history.recent(self.db,cid,'unknown').video)
        with self.db:
            still=importer.append(self.db,cid,'assistant','A new still.',retry)
            path=f.GENERATED/'Image-test.png'
            Image.new('RGB',(8,4)).save(path)
            chat.add_file(self.db,cid,still,path)
        self.assertIsNone(image_history.recent(self.db,cid).video)
        self.assertEqual(image_history.recent(self.db,cid,job['reply']).video.id,aid)

    def route_video(self,cid,mid,*,answer=False):
        job=dict(chat=cid,user=mid)
        job['_progress']=workflow_runner.Progress(job)
        request=dict(id=cid,text='Describe the clip.' if answer else 'Change the lighting.',
                     _modelProfile='normal')
        def decide(*args):
            self.assertIn('_priorVideo',job)
            plan=dict(steps=['edit','animate'],fromVideo=True,videoEdit='propagate')
            return (dict(steps=['answer']) if answer else plan),''
        with patch.object(workflow_runner.intake,'decide',side_effect=decide):
            return workflow_runner.route(self.db,request,job)

    def test_video_followup_uses_upload_on_the_selected_branch_after_text_answer(self):
        job=self.send(video=True,text='Pan across the mountains.')
        cid=job['chat']
        path=self.dir/'uploads'/'uploaded'
        path.write_bytes(self.data)
        with self.db:
            question=importer.append(self.db,cid,'user','Describe this video.')
            aid=chat.add_file(self.db,cid,question,path,name='shot.mp4',mime='application/octet-stream')
            reply=importer.append(self.db,cid,'assistant','A street.')
            edit=importer.append(self.db,cid,'user','Change the lighting.')
            sibling=importer.append(self.db,cid,'user','Change the lighting.',job['reply'])
        with patch.object(f,'allowed_file',side_effect=AssertionError('premature file access')):
            self.assertEqual(self.route_video(cid,question).clip.id,aid)
            selected=self.route_video(cid,edit)
            self.assertEqual(selected.clip.id,aid)
            self.assertTrue(selected.clip.uploaded)
            self.assertEqual(selected.clip.motion,'')
            self.assertEqual(image_history.recent(self.db,cid,reply).video.id,aid)
            self.assertFalse(self.route_video(cid,sibling).clip.uploaded)
        self.assertEqual(selected.clip.source(),path)

    def test_video_upload_errors_only_block_clip_actions_and_never_reroute_to_old_clip(self):
        job=self.send(video=True,text='An older video.')
        cid=job['chat']
        for names,error in [(('one.mp4','two.mp4'),'single MP4'),(('a.mp4','b.webm'),'single MP4'),
                            (('scene.webm',),'H.264 MP4'),(('missing.mp4',),'unavailable')]:
            with self.subTest(names=names):
                with self.db:
                    mid=importer.append(self.db,cid,'user','Describe the files.',job['reply'])
                    for name in names:
                        path=self.dir/'uploads'/name
                        path.write_bytes(self.data)
                        aid=chat.add_file(self.db,cid,mid,path)
                        if name=='missing.mp4':
                            self.db.execute('UPDATE attachments SET path=NULL WHERE id=?',(aid,))
                self.assertIsNone(self.route_video(cid,mid,answer=True))
                with self.db:
                    importer.append(self.db,cid,'assistant','File description.')
                    again=importer.append(self.db,cid,'user','Change the lighting.')
                for user in (mid,again):
                    with self.assertRaisesRegex(ValueError,error):
                        self.route_video(cid,user)
                self.assertIsNone(image_history.branch(self.db,cid,again).video)
                self.assertIsNotNone(image_history.recent(self.db,cid,job['reply']).video)

    def test_failed_propagation_guide_never_replaces_selected_clip(self):
        job=self.send(video=True,text='A gently moving camera.')
        cid=job['chat']
        aid=self.detail(job)[-1]['attachments'][0]['id']
        with self.db:
            request=importer.append(self.db,cid,'user','Change the lighting.')
            failed=importer.append(self.db,cid,'assistant','Could not encode the video.')
            path=f.GENERATED/'Image-guide.png'
            Image.new('RGB',(16,16)).save(path)
            still=chat.add_file(self.db,cid,failed,path)
            trace=dict(videoEdit='propagate',videoSourceId=aid,checkpoints=[dict(kind='edit',id=still)],
                       workflow=dict(steps=[dict(kind='animate',status='failed')]))
            self.db.execute('INSERT INTO traces VALUES(?,?)',(failed,json.dumps(trace)))
            retry=importer.append(self.db,cid,'user','Try the edit again.')
        history=image_history.branch(self.db,cid,retry)
        self.assertEqual(history.video.id,aid)
        self.assertFalse(history.video.pending)
        self.assertEqual(history.views,{})
        self.assertEqual(self.route_video(cid,retry).clip.id,aid)
        # A regular interrupted animation still resumes from the verified still.
        with self.db:
            trace.pop('videoEdit')
            self.db.execute('UPDATE traces SET data=? WHERE mid=?',(json.dumps(trace),failed))
        pending=image_history.branch(self.db,cid,retry).video
        self.assertTrue(pending.pending)
        self.assertEqual(pending.id,still)

    def test_compound_video_uses_actual_motion_and_validated_metadata(self):
        job=self.send(video=True,text='Animate the scene.')
        cid=job['chat']
        with self.db:
            path=f.GENERATED/'Image-test.png'
            Image.new('RGB',(8,4)).save(path)
            still=chat.add_file(self.db,cid,job['reply'],path)
            plan=dict(steps=['edit','animate'],still='Add blue paint.',motion='Pan slowly.')
            self.db.execute('UPDATE traces SET data=? WHERE mid=?',
                            (json.dumps(dict(workflowPlan=plan)),job['user']))
            self.db.execute('UPDATE traces SET data=? WHERE mid=?',
                            (json.dumps(dict(video=True,videoShape='bad',videoSeconds=99,videoSound='bad',
                                             resolvedMotion='Pan left.')),job['reply']))
        history=image_history.recent(self.db,cid)
        self.assertEqual(history.views['result']['id'],still)
        self.assertEqual(history.video.motion,'Pan left.')
        self.assertEqual(history.video.settings,{})
        with self.db:
            self.db.execute('UPDATE traces SET data=? WHERE mid=?',
                            (json.dumps(dict(video=True,resolvedMotion='<lora:unsafe>')),job['reply']))
        self.assertEqual(image_history.recent(self.db,cid).video.motion,'Pan slowly.')
        with self.db:
            self.db.execute("UPDATE attachments SET path=? WHERE mime='video/mp4'",
                            (str(self.dir/'uploads'/'unrelated.mp4'),))
        self.assertIsNone(image_history.recent(self.db,cid).video)

    def test_cancelled_video_removes_both_outputs_and_retry_uses_saved_prompt(self):
        def cancel(*args,**kw):
            result=self.render(*args,**kw)
            args[4]['cancel']=True
            return result
        self.video.render.side_effect=cancel
        job=self.send(video=True,videoShape='portrait',fail=True)
        self.assertEqual(list(f.GENERATED.iterdir()),[])
        self.assertEqual(len(self.detail(job)),1)
        self.video.render.side_effect=self.render
        retry=self.send(id=job['chat'],retry=job['user'],text='injected prompt',picture=True,videoShape='square')
        self.assertEqual(retry['user'],job['user'])
        self.assertEqual(self.video.render.call_args.args[:2],('Create a scene','portrait'))
        self.edit.assert_not_called()
        self.assertFalse(chat.lock.locked())

    def test_bad_options_and_unready_engines_leave_drafts_intact(self):
        image,path=self.upload()
        for d in [dict(video='true'),dict(video=True,picture=True),dict(video=True,videoShape=[]),
                  dict(video=True,files=[image,image]),dict(video=True,sources=['invalid']),
                  dict(video=True,text='   '),dict(picture=True,pictureShape='diagonal')]:
            with self.assertRaises(ValueError):self.send(**d)
        self.video.ready.return_value=False
        self.ready.return_value=False
        for d in [dict(video=True),dict(picture=True),dict(picture=True,files=[image])]:
            with self.assertRaisesRegex(ValueError,'not ready'):self.send(**d)
        self.assertEqual(self.db.execute('SELECT count(*) FROM chats').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM pending').fetchone()[0],1)
        self.assertTrue(path.exists())
        self.assertFalse(chat.lock.locked())

    def test_edit_and_animation_keep_the_saved_source_on_retry(self):
        for kind in ('video','picture'):
            item,path=self.upload()
            args={kind:True,kind+'Shape':'square','files':[item]}
            job=self.send(**args)
            user,answer=self.detail(job)
            self.assertEqual(user['attachments'][0]['mime'],'image/png')
            for m in (user,answer):
                self.assertTrue(m['trace']['sourceImage'])
                self.assertEqual(m['trace'][kind+'Shape'],'square')
            renderer=self.video.render if kind=='video' else self.edit
            self.assertEqual(renderer.call_args.kwargs['source'],path)
            if kind=='picture':
                self.assertEqual(renderer.call_args.kwargs['shape'],'square')
                self.assertEqual(answer['trace']['model'],'Test editor')
                self.ready.assert_called_with(edit=True)
            alternate,_=self.upload()
            retry=self.send(id=job['chat'],retry=job['user'],files=[alternate],_mediaSource='/untrusted',video=True)
            self.assertEqual(renderer.call_args.kwargs['source'],path)
            self.assertEqual(retry['trace'][kind+'Shape'],'square')
            self.assertEqual(len(self.detail(retry)[0]['attachments']),1)
            path.unlink()
            with self.assertRaises(ValueError):self.send(id=job['chat'],retry=job['user'])

    def test_retry_ignores_saved_document_but_requires_one_source_image(self):
        for kind in ('picture','video'):
            with self.subTest(kind=kind):
                item,path=self.upload()
                job=self.send(files=[item],**{kind:True})
                copy=f.GENERATED/(chat.uid()+'.pdf')
                copy.write_bytes(b'fixture')
                with patch.object(server.localtools,'create_document',return_value=copy):
                    server.api(self.db,'document',{'format':'pdf','id':job['user']})
                self.assertCountEqual([a['mime'] for a in self.detail(job)[0]['attachments']],
                                      ['application/pdf','image/png'])
                self.send(id=job['chat'],retry=job['user'])
                renderer=self.edit if kind=='picture' else self.video.render
                self.assertEqual(renderer.call_args.kwargs['source'],path)
                with self.db:chat.add_file(self.db,job['chat'],job['user'],path,'duplicate.png')
                with self.assertRaisesRegex(ValueError,'source image is unavailable'):
                    self.send(id=job['chat'],retry=job['user'])
                with self.db:
                    self.db.execute("DELETE FROM attachments WHERE message_id=? AND mime='image/png'",(job['user'],))
                with self.assertRaisesRegex(ValueError,'source image is unavailable'):
                    self.send(id=job['chat'],retry=job['user'])

    def test_selected_region_survives_history_and_retry_without_client_overrides(self):
        item,path=self.upload()
        region=[0,0.125,0.75,1]
        job=self.send(picture=True,pictureShape='auto',files=[item],editRegion=region)
        expected={'source':path,'shape':'auto','region':region}
        self.assertEqual(self.edit.call_args.kwargs,expected)
        self.assertEqual(job['editRegion'],region)
        self.assertTrue(all(type(x) is float for x in job['editRegion']))
        for message in self.detail(job):
            self.assertEqual(message['trace']['editRegion'],region)
        alternate,_=self.upload()
        retry=self.send(id=job['chat'],retry=job['user'],files=[alternate],
                        editRegion=[0,0,1,1],pictureShape='portrait',video=True)
        self.assertEqual(self.edit.call_args.kwargs,expected)
        self.assertEqual(self.detail(retry)[-1]['trace']['editRegion'],region)
        self.assertEqual(retry['pictureShape'],'auto')
        self.video.render.assert_not_called()
        self.choose.assert_not_called()

    def test_invalid_regions_leave_source_and_draft_untouched(self):
        item,path=self.upload()
        invalid=[[],[0,0,1],[0,0,1,1,1],(0,0,1,1),'0011',{'left':0},False,
                 [False,0,1,1],[0,None,1,1],[0,0,'1',1],[0,0,1,True],
                 [float('nan'),0,1,1],[0,-float('inf'),1,1],[0,0,float('inf'),1],
                 [-0.1,0,1,1],[0,0,1,1.001],[0,0,10**500,1],[0,0,0,1],
                 [0,0.5,1,0.5],[0.8,0,0.7,1],[0,0.9,1,0.8]]
        for value in invalid:
            with self.subTest(region=value),self.assertRaisesRegex(ValueError,'rectangle'):
                self.send(picture=True,files=[item],editRegion=value)
        valid=[0,0,1,1]
        for options in [dict(picture=True),dict(video=True,files=[item]),dict(files=[item],_autoMedia=True),
                        dict(picture=True,files=[item,item]),dict(picture=True,files=[item],pictureShape='square'),
                        dict(picture=True,files=[item],pictureShape=None),{'continue':'fake'}]:
            with self.subTest(options=options),self.assertRaises(ValueError):
                self.send(editRegion=valid,**options)
        path.write_bytes(b'Not really a PNG')
        with self.assertRaisesRegex(ValueError,'readable'):
            self.send(picture=True,files=[item],editRegion=valid)
        self.assertEqual(self.db.execute('SELECT count(*) FROM chats').fetchone()[0],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM pending').fetchone()[0],1)
        self.assertFalse(chat.lock.locked())
        for mock in (self.edit,self.video.render,self.choose,self.ready,self.online):mock.assert_not_called()

    def test_unselected_edit_cannot_acquire_a_region_on_retry(self):
        item,_=self.upload()
        job=self.send(picture=True,files=[item],editRegion=None)
        self.assertNotIn('region',self.edit.call_args.kwargs)
        retry=self.send(id=job['chat'],retry=job['user'],editRegion=[0,0,1,1])
        self.assertNotIn('region',self.edit.call_args.kwargs)
        for message in self.detail(retry):
            self.assertNotIn('editRegion',message['trace'])

    def test_features_forwards_region_only_for_selected_edits(self):
        _,path=self.upload()
        renderer=SimpleNamespace(image=Mock(),installed=Mock(return_value=False))
        region=[0.1,0.2,0.9,1]
        notify,job=Mock(),{}
        with patch.dict(sys.modules,media_render=renderer):
            self.generate('Edit',notify,job,source=path,region=region)
            renderer.image.assert_called_once_with('Edit',notify,job,path,'auto',region=region)
            self.generate('Edit',notify,job,source=path,region=None)
            renderer.image.assert_called_with('Edit',notify,job,path,'auto')
            with self.assertRaises(ValueError):self.generate('Edit',notify,job,region=region)
            with self.assertRaises(ValueError):self.generate('Edit',notify,job,source=path,shape='square',region=region)
            self.assertEqual(renderer.image.call_count,2)

    def test_automatic_video_orientation_and_explicit_shape_priority(self):
        self.choose.side_effect=lambda d,has_image:'video' if has_image else None
        for fmt,size,orientation,expected in [('JPEG',(36,20),6,'portrait'),('PNG',(36,20),None,'landscape'),
                                              ('GIF',(20,20),None,'square'),('WEBP',(20,36),None,'portrait')]:
            item,path=self.upload(fmt,size,orientation)
            job=self.send(files=[item],_autoMedia=True,videoShape='square')
            self.assertEqual(job['videoShape'],expected)
            self.assertEqual(self.video.render.call_args.kwargs['source'],path)
        def inferred(d,has_image):
            d['_inferredShape']='square'
            return 'video'
        self.choose.side_effect=inferred
        item,_=self.upload()
        self.assertEqual(self.send(files=[item],_autoMedia=True)['videoShape'],'square')
        self.assertEqual(self.send(video=True,videoShape='portrait',_autoMedia=True)['videoShape'],'portrait')

    def test_inferred_source_is_local_to_selected_branch_and_chat(self):
        self.choose.side_effect=lambda d,has_image:'video' if has_image else None
        a=self.send(picture=True)
        path=Path(self.db.execute('SELECT path FROM attachments WHERE message_id=?',(a['reply'],)).fetchone()[0])
        b=self.send(id=a['chat'],retry=a['user'])
        self.assertNotEqual(b['reply'],a['reply'])
        sibling=self.send(id=a['chat'],leaf=a['reply'],_autoMedia=True,text='Animate this image')
        self.assertEqual(self.video.render.call_args.kwargs['source'],path)
        self.assertEqual(self.detail(sibling)[-2]['attachments'][0]['name'],path.name)
        for kwargs in ({},{'id':a['chat'],'leaf':a['user']},{'id':a['chat'],'leaf':'missing'}):
            with self.assertRaisesRegex(ValueError,'engine is still starting'):self.send(_autoMedia=True,**kwargs)
        self.assertEqual(self.video.render.call_count,1)

    def test_classifier_decides_once_and_preserves_a_library_or_previous_image(self):
        sys.modules['media_intent']=media_intent
        image=self.dir/'imported'/'photo.jpg'
        Image.new('RGB',(42,28)).save(image)
        with self.db:
            self.db.execute("INSERT INTO files(id,name,path,mime,size) VALUES('photo',?,?,?,?)",
                            (image.name,str(image),'image/jpeg',image.stat().st_size))
        with patch.object(media_intent,'classify',return_value='EDIT PORTRAIT') as classifier, patch.object(media_intent,'clip_settings'):
            first=self.send(_autoMedia=True,files=[{'kind':'file','id':'photo'}],text='Use a vertical composition')
            classifier.assert_called_once()
            self.assertEqual(self.edit.call_args.kwargs,{'source':image,'shape':'portrait'})
            self.assertEqual(first['trace']['pictureShape'],'portrait')
            classifier.reset_mock()
            classifier.return_value='ANIMATE LANDSCAPE'
            animated=self.send(id=first['chat'],text='Animate this result',_autoMedia=True)
            classifier.assert_called_once()
            self.assertTrue(classifier.call_args.args[2].get('_priorImage'))
            self.assertEqual(animated['videoShape'],'landscape')
            self.assertEqual(self.video.render.call_args.kwargs['source'].parent,f.GENERATED)
            self.assertEqual(self.detail(animated)[-2]['attachments'][0]['name'],
                             self.detail(first)[-1]['attachments'][0]['name'])
            classifier.reset_mock()
            self.send(id=animated['chat'],retry=animated['user'],_autoMedia=True,picture=True)
            classifier.assert_not_called()
            self.assertEqual(self.video.render.call_count,2)

    def test_editor_uses_explicit_existing_attachments_and_ignores_client_paths(self):
        prior=self.send(picture=True,_mediaSource='/untrusted')
        self.assertEqual(self.edit.call_args.kwargs,{})
        image=self.detail(prior)[-1]['attachments'][0]
        edited=self.send(picture=True,files=[{'kind':'attachment','id':image['id'],'path':'/untrusted'}])
        self.assertEqual(self.edit.call_args.kwargs,{'source':f.GENERATED/image['name']})
        self.assertTrue(edited['trace']['sourceImage'])
        self.assertEqual(edited['trace']['pictureShape'],'auto')

    def test_failed_or_stopped_renderer_cannot_publish_incomplete_media(self):
        def partial(prompt,shape,output,notify,job):
            output.write_bytes(self.data)
            return output
        self.video.render.side_effect=partial
        self.assertIn('preview',self.send(fail=True,video=True)['error'])
        self.assertFalse(any(f.GENERATED.iterdir()))
        started,release=threading.Event(),threading.Event()
        def render(prompt,shape,output,notify,job):
            output.write_bytes(self.data)
            started.set()
            release.wait(5)
            if job.get('cancel'):raise InterruptedError()
            raise AssertionError('Cancellation was not passed to the renderer')
        self.video.render.side_effect=render
        ticket=server.api(self.db,'send',{'text':'Test animation','video':True})
        try:
            self.assertTrue(started.wait(5))
            with self.assertRaisesRegex(ValueError,'already in progress'):self.send(video=True)
            server.api(self.db,'stop',{'id':ticket['job']})
        finally:
            release.set()
        with chat.lock:pass
        self.assertIn('stopped',chat.jobs[ticket['job']]['error'])
        self.assertFalse(any(f.GENERATED.iterdir()))
        self.assertEqual(self.db.execute('SELECT count(*) FROM attachments').fetchone()[0],0)

    def test_untrusted_files_are_never_passed_to_media(self):
        for invalid in ('malformed','outside','unsupported'):
            item,path=self.upload()
            if invalid=='malformed':path.write_bytes(b'Not an image')
            if invalid=='outside':
                private=self.dir/'private.png'
                path.rename(private)
                path.symlink_to(private)
            if invalid=='unsupported':
                with self.db:self.db.execute("UPDATE pending SET mime='text/plain' WHERE id=?",(item['id'],))
            with self.assertRaises(ValueError):self.send(video=True,files=[item])
        self.video.render.assert_not_called()
        self.assertEqual(self.db.execute('SELECT count(*) FROM pending').fetchone()[0],3)

    def test_normal_send_retry_and_status_are_independent(self):
        self.ready.side_effect=lambda edit:edit
        for mode in ('normal','unrestricted'):
            with patch.object(server.model_profiles,'read',return_value={'active':mode,mode:'fixture'}):
                state=server.api(self.db,'status',{})
                self.assertTrue(state['video'] and state['editImage'])
                self.assertFalse(state['picture'] or state['ready'])
                self.assertEqual(self.send(video=True)['trace']['modelProfile'],mode)
        with self.assertRaisesRegex(ValueError,'engine is still starting'):self.send()
        self.choose.assert_not_called()
        with self.db:
            self.db.execute("INSERT INTO chats VALUES('chat','Fixture',NULL,0,0,'local',NULL)")
            mid=importer.append(self.db,'chat','user','Ordinary prompt')
        with self.assertRaisesRegex(ValueError,'engine is still starting'):
            self.send(id='chat',retry=mid,video=True,_autoMedia=True)
        with self.assertRaises(ValueError):self.send(id='other',retry=mid,video=True)
        self.choose.assert_not_called()

    def file_url(self):
        item=self.detail(self.send(video=True))[-1]['attachments'][0]
        return '/file?id='+item['id']

    def test_pending_preview_is_limited_to_valid_desktop_draft_images(self):
        item,path=self.upload()
        route='/file?kind=upload&id='+item['id']
        self.assertEqual(request(route)[0],403)
        code,headers,data=request(route+'&image=1',cookie=self.cookie)
        self.assertEqual((code,data,headers['Content-Type']),(200,path.read_bytes(),'image/png'))
        self.assertIn('attachment',request(route,cookie=self.cookie)[1]['Content-Disposition'])
        with patch.object(server.Handler,'mobile',True):
            self.assertNotEqual(request(route,cookie=self.cookie)[0],200)
        other=path.with_name(chat.uid())
        path.rename(other)
        path.symlink_to(other)
        self.assertEqual(request(route,cookie=self.cookie)[0],404)
        path.unlink()
        path.write_bytes(b'Not an image')
        self.assertEqual(request(route,cookie=self.cookie)[0],404)

    def test_strict_host_session_and_full_media_download(self):
        route=self.file_url()
        for suffix in ('','&video=1','&poster=1'):
            for method in ('GET','HEAD'):
                for kwargs in ({},{'cookie':'localai_session=wrong'},{'cookie':self.cookie,'host':'invalid.example'}):
                    code,headers,data=request(route+suffix,method=method,**kwargs)
                    self.assertEqual(code,403)
                    self.assertNotIn('Content-Range',headers)
                    self.assertNotIn(self.data,data)
        for suffix,expected,mime in (('',self.data,'application/octet-stream'),('&video=1',self.data,'video/mp4'),('&poster=1',self.poster,'image/jpeg')):
            for method in ('GET','HEAD'):
                code,h,data=request(route+suffix,cookie=self.cookie,method=method)
                self.assertEqual(code,200)
                self.assertEqual(h['Content-Type'],mime)
                self.assertEqual(int(h['Content-Length']),len(expected))
                self.assertEqual(data,expected if method=='GET' else b'')
                self.assertEqual(h['X-Content-Type-Options'],'nosniff')
                self.assertEqual(h['Cache-Control'],'no-store')
                if not suffix:self.assertTrue(h['Content-Disposition'].startswith('attachment;'))
                if suffix=='&video=1':
                    self.assertEqual(h['Content-Disposition'],'inline')
                    self.assertEqual(h['Accept-Ranges'],'bytes')
                    self.assertIn("media-src 'self'",h['Content-Security-Policy'])

    def test_single_ranges_and_invalid_ranges(self):
        route=self.file_url()+'&video=1'
        size=len(self.data)
        for value,start,end in [('0-0',0,1),('5-18',5,19),('65530-65542',65530,65543),('80000-',80000,size),
                                ('-20',size-20,size),('-999999',0,size),('2-999999',2,size),('0-',0,size)]:
            code,h,data=request(route,cookie=self.cookie,headers=['Range: bytes='+value])
            self.assertEqual(code,206)
            self.assertEqual(h['Content-Range'],f'bytes {start}-{end-1}/{size}')
            self.assertEqual(int(h['Content-Length']),end-start)
            self.assertEqual(h['Accept-Ranges'],'bytes')
            self.assertEqual(data,self.data[start:end])
        for bad in ['0-2,5-9','-0','-','10-9',str(size)+'-','abc','9'*100+'-','1-2\r\nRange: bytes=3-4']:
            code,h,data=request(route,cookie=self.cookie,headers=['Range: bytes='+bad])
            self.assertEqual((code,h['Content-Range'],data),(416,f'bytes */{size}',b''))
        for method,headers in [('GET',['Range: bytes=7-9','If-Range: "old"']),('HEAD',['Range: bytes=7-9'])]:
            code,h,data=request(route,cookie=self.cookie,headers=headers,method=method)
            self.assertEqual((code,int(h['Content-Length'])),(200,size))

    def test_sidecar_is_never_an_unrelated_private_file(self):
        route=self.file_url()
        item=route.split('=')[1]
        video_path=Path(self.db.execute('SELECT path FROM attachments WHERE id=?',(item,)).fetchone()[0])
        poster=video_path.with_suffix('.jpg')
        poster.unlink()
        self.assertEqual(request(route+'&poster=1',cookie=self.cookie)[0],404)
        sibling=f.GENERATED/'other.jpg'
        sibling.write_bytes(b'other image')
        poster.symlink_to(sibling)
        self.assertEqual(request(route+'&poster=1',cookie=self.cookie)[0],404)
        upload=self.dir/'uploads'/'uploaded.mp4'
        upload.write_bytes(self.data)
        upload.with_suffix('.jpg').write_bytes(b'unrelated')
        with self.db:self.db.execute('UPDATE attachments SET path=? WHERE id=?',(str(upload),item))
        self.assertEqual(request(route+'&poster=1',cookie=self.cookie)[0],404)
        with self.db:self.db.execute("UPDATE attachments SET mime='text/plain' WHERE id=?",(item,))
        self.assertEqual(request(route+'&video=1',cookie=self.cookie)[0],404)
        self.assertEqual(request('/file?id=missing&video=1',cookie=self.cookie)[0],404)

    def test_mobile_session_range_and_authenticated_auto_routing(self):
        conf={'url':'https://phone.example','token':'fixture-pairing'}
        phone=mobile.handler(server.Handler,conf,testing=True)
        route=self.file_url()+'&video=1'
        self.assertEqual(request(route,handler=phone,cookie=self.cookie)[0],403)
        code,h,_=request('/mobile/session',handler=phone,method='POST',body={},headers=['Authorization: Bearer '+conf['token']])
        self.assertEqual(code,200)
        cookie=h['Set-Cookie'].split(';')[0]
        code,h,data=request(route,handler=phone,cookie=cookie,headers=['Range: bytes=33-66'])
        self.assertEqual((code,data),(206,self.data[33:67]))
        self.assertEqual(h['Content-Range'],f'bytes 33-66/{len(self.data)}')
        self.assertEqual(request(route,handler=phone,cookie=cookie,method='HEAD')[0],200)
        for cls,session,is_desktop in ((phone,cookie,False),(server.Handler,self.cookie,True)):
            with patch.object(chat,'begin',return_value={'sample':True}) as begin:
                code,_,_=request('/api/send',handler=cls,cookie=session,method='POST',
                    headers=['X-Local-AI: desktop','Origin: '+cls.expected_origin],
                    body={'text':'test','_desktop':True,'_autoMedia':False,'_inferredShape':'invalid',
                          '_mediaSource':'injected','_approvedDraft':'forged'})
                self.assertEqual(code,200)
                self.assertEqual(begin.call_args.args[1],{'text':'test','_desktop':is_desktop,'_autoMedia':True,'_orchestrate':True})
        mobile.SESSIONS.clear()
        self.assertEqual(request(route,handler=phone,cookie=cookie)[0],403)


if __name__=='__main__':unittest.main()
