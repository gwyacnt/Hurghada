"""Media preferences, audio validation and model dispatch without installed weights."""
from contextlib import closing
from pathlib import Path
import copy
import json
import os
import sqlite3
import media_intent
import subprocess
import tempfile
import unittest
from unittest.mock import patch, call

from PIL import Image

import audiovisual as av
import features as f
import media_profiles as profiles
import media_render as render


class Preferences(unittest.TestCase):
    def setUp(self):
        self.db=self.enterContext(closing(sqlite3.connect(':memory:')))
        self.db.execute('CREATE TABLE preferences(id TEXT PRIMARY KEY,value TEXT)')
        self.enterContext(patch.object(profiles,'supplied',return_value=True))
        self.ready=self.enterContext(patch.object(profiles,'installed',return_value=True))
        self.enterContext(patch.object(f,'image_ready',return_value=True))

    def test_defaults_are_independent(self):
        for mode,video,image in [('normal','ltx','klein4'),('unrestricted','ltx-open','klein9')]:
            data={'_modelProfile':mode,'video':True}
            profiles.resolve(self.db,data,{})
            self.assertEqual((data['videoEngine'],data['videoSound'],data['videoSeconds']),(video,'generated',10))
            data={'_modelProfile':mode,'picture':True}
            profiles.resolve(self.db,data,{})
            self.assertEqual(data['imageEngine'],image)

    def test_prompt_preferences_and_legacy_settings(self):
        legacy=copy.deepcopy(profiles.DEFAULTS)
        self.db.execute('INSERT INTO preferences VALUES(?,?)',(profiles.KEY,json.dumps(legacy)))
        prefs=profiles.read(self.db)
        self.assertEqual(prefs['normal']['promptMode'],'original')
        prefs['normal']['promptMode']='enhanced'
        prefs['unrestricted']['promptMode']='review'
        profiles.apply(self.db,prefs)
        self.assertEqual(profiles.read(self.db),prefs)
        # An older phone saving only duration/sound must not reset the prompt mode.
        profiles.apply(self.db,legacy)
        self.assertEqual(profiles.read(self.db),prefs)
        implicit=dict(_modelProfile='unrestricted',picture=True)
        profiles.resolve(self.db,implicit,{})
        self.assertEqual(implicit['promptMode'],'review')
        override=dict(_modelProfile='unrestricted',video=True,promptMode='original')
        profiles.resolve(self.db,override,{})
        self.assertEqual(override['promptMode'],'original')
        self.assertEqual(profiles.read(self.db),prefs)
        with self.assertRaises(ValueError):
            profiles.apply(self.db,dict(prefs,normal=dict(prefs['normal'],promptMode='unknown')))
        self.assertEqual(profiles.read(self.db),prefs)

    def test_select_and_persist_without_affecting_profile_or_access(self):
        self.db.execute("INSERT INTO preferences VALUES('web','true')")
        settings=profiles.read(self.db)
        settings['normal'].update(video='ltx-open',seconds=20,sound='silent')
        profiles.apply(self.db,settings)
        self.assertEqual(profiles.read(self.db),settings)
        self.assertEqual(self.db.execute("SELECT value FROM preferences WHERE id='web'").fetchone()[0],'true')
        d={'_modelProfile':'normal','video':True,'videoSeconds':15,'videoSound':'generated'}
        profiles.resolve(self.db,d,{})
        self.assertEqual(d['videoEngine'],'ltx-open')
        self.assertEqual(profiles.read(self.db)['normal']['seconds'],20)
        self.assertEqual(profiles.read(self.db)['unrestricted']['seconds'],10)
        d.update(retry='saved',videoEngine='fastwan')
        profiles.resolve(self.db,d,dict(videoEngine='ltx',videoSeconds=5,videoSound='generated'))
        self.assertEqual((d['videoEngine'],d['videoSeconds'],d['videoSound']),('ltx',5,'generated'))
        profiles.resolve(self.db,d,{})
        self.assertEqual((d['videoEngine'],d['videoSeconds'],d['videoSound']),('fastwan',5,'silent'))

    def test_reject_invalid_settings_before_writing(self):
        before=profiles.read(self.db)
        for override in [dict(seconds=True),dict(seconds=12),dict(seconds=5.0),dict(image='../file'),
                         dict(video=[]),dict(sound='music'),dict(video='fastwan'),dict(image=None)]:
            changed=copy.deepcopy(before)
            changed['normal'].update(override)
            with self.assertRaises(ValueError):profiles.apply(self.db,changed)
            self.assertEqual(profiles.read(self.db),before)
        self.ready.return_value=False
        changed=copy.deepcopy(before)
        changed['normal']['image']='klein9'
        with self.assertRaises(ValueError):profiles.apply(self.db,changed)
        # Keep a disconnected drive selected, never silently send a prompt to a different engine.
        profiles.apply(self.db,before)
        with self.assertRaises(ValueError):profiles.resolve(self.db,{'video':True,'_modelProfile':'unrestricted'},{})

    def test_chat_knows_current_media_actions(self):
        for mode in profiles.MODES:
            note=profiles.guidance(self.db,mode)
            self.assertIn('generated audio',note)
            self.assertIn('latest image in this chat',note)
            self.assertIn('Create video',note)
            self.assertNotIn('Animate image',note)
        prefs=profiles.read(self.db)
        prefs['normal'].update(video='fastwan',seconds=5,sound='silent')
        profiles.apply(self.db,prefs)
        self.assertIn('5 s, silent',profiles.guidance(self.db,'normal'))
        self.assertNotIn('generated audio',profiles.guidance(self.db,'normal'))
        self.ready.return_value=False
        self.assertEqual(profiles.guidance(self.db,'unrestricted'),'')

    def test_progress_ignores_model_loading_and_other_step_counts(self):
        self.assertEqual(render._sampling_step(b'loading 3/3',8,0),0)
        self.assertEqual(render._sampling_step(b'3/3 loaded 1/8 2/8 1/4',8,0),2)
        self.assertEqual(render._sampling_step(b'1/8',8,3),3)
        self.assertEqual(render._sampling_step(b'8 / 8',8,7),8)
        self.assertEqual(render._sampling_step(b'3/3',3,2),3)

    def test_extract_only_allowed_clip_settings(self):
        for result,expected in [('20 SOUND',dict(videoSeconds=20,videoSound='generated')),
                                ('5 SILENT',dict(videoSeconds=5,videoSound='silent')),
                                ('DEFAULT SILENT',dict(videoSound='silent')),('DEFAULT DEFAULT',{}),
                                ('file:///other',{}),('20 SILENT plus text',{}),('9999 SOUND',{})]:
            d={'text':'user scene'}
            with patch.object(media_intent,'_classify',return_value=result):
                media_intent.clip_settings(d)
            self.assertEqual(d,dict(text='user scene',**expected))

    def test_source_engines_do_not_replace_text_defaults(self):
        for mode,editor in [('normal','klein9'),('unrestricted','klein4')]:
            prefs=profiles.read(self.db)
            prefs[mode].update(sourceImage=editor,sourceVideo='wan14')
            state=profiles.apply(self.db,prefs)
            self.assertIn('5 seconds without sound',profiles.guidance(self.db,mode))
            self.assertEqual({x['id'] for x in state['images']},{'klein4','klein9','omni8'})
            self.assertTrue(all(x['maxImages']==4 and not x['sourceOnly'] for x in state['images']))
            self.assertEqual([x['id'] for x in state['videos'] if x['sourceOnly']],['wan14'])
            for kind,key,engine in [('picture','image',editor),('video','video','wan14')]:
                data={'_modelProfile':mode,kind:True}
                profiles.resolve(self.db,data,{})
                self.assertEqual(data[key+'Engine'],prefs[mode][key])
                data={'_modelProfile':mode,kind:True,'_mediaSource':Path('source.png')}
                profiles.resolve(self.db,data,{})
                self.assertEqual(data[key+'Engine'],engine)
                if kind=='video':
                    self.assertEqual((data['videoSeconds'],data['videoSound']),(5,'silent'))
            # A client that predates the reference selectors can update its ordinary settings.
            profiles.apply(self.db,copy.deepcopy(profiles.DEFAULTS))
            self.assertEqual(profiles.read(self.db)[mode]['sourceVideo'],'wan14')
            self.assertEqual(profiles.read(self.db)[mode]['sourceImage'],editor)

    def test_omni_text_and_editor_can_be_selected_independently_for_each_profile(self):
        defaults=profiles.read(self.db)
        for mode in profiles.MODES:
            other=next(k for k in profiles.MODES if k!=mode)
            for field in ('image','sourceImage'):
                prefs=copy.deepcopy(defaults)
                prefs[mode].update(sourceImage=defaults[mode]['image'])
                prefs[mode][field]='omni8'
                state=profiles.apply(self.db,prefs)
                model=next(item for item in state['images'] if item['id']=='omni8')
                self.assertEqual(model['name'],'Qwen Image 2.1 Omni Turbo · 8 steps')
                self.assertTrue(model['ready'] and model['edit'])
                self.assertEqual((model['sourceOnly'],model['maxImages']),(False,4))
                self.assertEqual(state[other]['image'],defaults[other]['image'])
                self.assertNotEqual(state[other].get('sourceImage'),'omni8')
                status=profiles.status(self.db,{},dict(active=mode))
                self.assertEqual(status['pictureModel' if field=='image' else 'editImageModel'],model['name'])
                for edit in (False,True):
                    request=dict(_modelProfile=mode,picture=True)
                    if edit:request['_mediaSource']=Path('source.png')
                    profiles.resolve(self.db,request,{})
                    self.assertEqual(request['imageEngine'],prefs[mode]['sourceImage' if edit else 'image'])
                if field=='sourceImage':
                    self.assertIn(model['name'],profiles.guidance(self.db,mode))
                # Explicit choices never alter the default for another mode.
                profiles.apply(self.db,{m:dict(v,sourceImage='') for m,v in defaults.items()})

    def test_omni_editor_remains_available_when_the_text_model_is_disconnected(self):
        prefs=profiles.read(self.db)
        prefs['unrestricted']['sourceImage']='omni8'
        profiles.apply(self.db,prefs)
        self.ready.side_effect=lambda engine: engine=='omni8'
        state=profiles.status(self.db,{},dict(active='unrestricted'))
        self.assertFalse(state['picture'])
        self.assertTrue(state['editImage'])
        self.assertIn('Omni Turbo',profiles.guidance(self.db,'unrestricted'))
        edit=dict(_modelProfile='unrestricted',picture=True,_mediaSource=Path('input.png'))
        profiles.resolve(self.db,edit,{})
        self.assertEqual(edit['imageEngine'],'omni8')
        with self.assertRaisesRegex(ValueError,'not ready'):
            profiles.resolve(self.db,dict(_modelProfile='unrestricted',picture=True),{})

    def test_unavailable_omni_rejected_and_saved_selection_never_silently_substituted(self):
        prefs=profiles.read(self.db)
        self.ready.side_effect=lambda engine: engine!='omni8'
        for field in ('image','sourceImage'):
            changed=copy.deepcopy(prefs)
            changed['normal'][field]='omni8'
            with self.assertRaisesRegex(ValueError,'unavailable'):
                profiles.apply(self.db,changed)
            self.assertEqual(profiles.read(self.db),prefs)
        for field in ('video','sourceVideo'):
            with self.assertRaises(ValueError):
                profiles.validate(dict(prefs['normal'],**{field:'omni8'}))
        with self.assertRaises(ValueError):profiles.validate(dict(prefs['normal'],image='omni8',steps=12))
        for mode in profiles.MODES:
            for source in (None,Path('source.png')):
                request=dict(_modelProfile=mode,picture=True,_mediaSource=source,imageEngine='omni8')
                with self.assertRaisesRegex(ValueError,'not ready'):
                    profiles.resolve(self.db,request,{})
                request.update(retry='saved',imageEngine='klein4')
                with self.assertRaisesRegex(ValueError,'not ready'):
                    profiles.resolve(self.db,request,dict(imageEngine='omni8'))

    def test_persisted_retired_editor_fields_are_ignored_only_when_reading(self):
        old=profiles.read(self.db)
        old['normal'].update(sourceImage='retired-editor',sourceVideo='wan14',obsoleteOption=55,
                             promptMode='review',seconds=15)
        old['unrestricted'].update(sourceImage='klein9',sourceVideo='wan14',obsoleteOption=90)
        saved=json.dumps(old)
        self.db.execute('INSERT INTO preferences VALUES(?,?)',(profiles.KEY,saved))
        cleaned=copy.deepcopy(old)
        for settings in cleaned.values():settings.pop('obsoleteOption')
        cleaned['normal'].pop('sourceImage')
        self.assertEqual(profiles.read(self.db),cleaned)
        self.assertEqual(self.db.execute('SELECT value FROM preferences WHERE id=?',(profiles.KEY,)).fetchone()[0],saved)
        with self.assertRaises(ValueError):profiles.apply(self.db,old)
        self.assertEqual(profiles.read(self.db),cleaned)
        profiles.apply(self.db,cleaned)
        self.assertEqual(profiles.read(self.db),cleaned)

    def test_source_engines_require_real_attachment_and_valid_options(self):
        prefs=profiles.read(self.db)
        for override in (dict(video='wan14',sound='silent',seconds=5),dict(sourceImage='wan14'),
                         dict(sourceVideo='klein9'),dict(sourceImage=[]),dict(sourceImage='retired-editor'),
                         dict(obsoleteOption=55)):
            with self.assertRaises(ValueError):
                profiles.apply(self.db,dict(prefs,normal=dict(prefs['normal'],**override)))
        with self.assertRaisesRegex(ValueError,'source image'):
            profiles.resolve(self.db,dict(video=True,videoEngine='wan14',_modelProfile='normal',sourceImage=True),{})
        prefs['normal'].update(sourceImage='klein9',sourceVideo='wan14')
        profiles.apply(self.db,prefs)
        for option in (dict(videoSeconds=10),dict(videoSound='generated')):
            with self.assertRaisesRegex(ValueError,'silent'):
                profiles.resolve(self.db,dict(option,video=True,_modelProfile='normal',_mediaSource='local'),{})
        self.ready.return_value=False
        for kind in ('video','picture'):
            with self.assertRaises(ValueError):
                profiles.resolve(self.db,{'_modelProfile':'normal',kind:True,'_mediaSource':'local'},{})

    def test_source_retry_keeps_supported_engine(self):
        request=dict(_modelProfile='normal',picture=True,_mediaSource='source',retry='saved')
        profiles.resolve(self.db,request,dict(imageEngine='klein9'))
        self.assertEqual(request['imageEngine'],'klein9')
        request=dict(_modelProfile='normal',video=True,_mediaSource='source',retry='saved')
        profiles.resolve(self.db,request,dict(videoEngine='wan14',videoSeconds=5,videoSound='silent'))
        self.assertEqual(request['videoEngine'],'wan14')

    def test_retired_editor_retry_uses_available_profile_editor_without_mutating_history(self):
        prefs=profiles.read(self.db)
        prefs['normal'].update(sourceImage='klein9')
        profiles.apply(self.db,prefs)
        args=dict(_modelProfile='normal',picture=True,_mediaSource='source')
        saved=dict(imageEngine='retired-editor',sourceImage=True,promptMode='review',obsoleteOption=41)
        original=copy.deepcopy(saved)
        with self.assertRaisesRegex(ValueError,'Unknown media model'):
            profiles.resolve(self.db,dict(args,imageEngine='retired-editor'),{})
        request=dict(args,retry='saved',imageEngine='klein4')
        profiles.resolve(self.db,request,saved)
        self.assertEqual((request['imageEngine'],request['promptMode']),('klein9','review'))
        self.assertNotIn('obsoleteOption',request)
        self.ready.return_value=False
        profiles.resolve(self.db,request,saved)
        self.assertEqual(request['imageEngine'],'klein4')
        with self.assertRaisesRegex(ValueError,'not ready'):
            profiles.resolve(self.db,request,dict(imageEngine='klein9'))
        with patch.object(f,'image_ready',return_value=False):
            with self.assertRaisesRegex(ValueError,'not ready'):profiles.resolve(self.db,request,saved)
        self.assertEqual(saved,original)
        self.assertEqual(profiles.read(self.db),prefs)

    def test_wan_reference_arguments_without_rendering(self):
        import video
        motion=video.wan_command(video.SIZES['landscape'],profiles.files('wan14'))
        def option(args,flag):
            self.assertEqual(args.count(flag),1)
            return args[args.index(flag)+1]
        self.assertIn('I2V-A14B-LowNoise',option(motion,'--diffusion-model').name)
        self.assertIn('I2V-A14B-HighNoise',option(motion,'--high-noise-diffusion-model').name)
        self.assertEqual(option(motion,'--t5xxl'),video.DIRECTORY/video.ASSETS[2][0])
        self.assertNotIn('--sigmas',motion)
        self.assertEqual(option(motion,'--init-img'),'source.png')
        self.assertEqual(option(motion,'--vae').name,'wan_2.1_vae.safetensors')
        self.assertNotIn('-r',motion)

    def test_legacy_or_opt_out(self):
        with patch.object(profiles,'supplied',return_value=False):
            for preset in profiles.read(self.db).values():
                self.assertEqual(preset,dict(image='klein4',video='fastwan',seconds=5,sound='silent',promptMode='original'))


class OptionalImageModel(unittest.TestCase):
    def test_omni_requires_executable_and_all_five_files_but_no_other_engine_or_video_tools(self):
        folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        records=tuple((f'part-{i}.fixture',1,'','') for i in range(5))
        self.enterContext(patch.object(profiles,'folder',return_value=folder))
        self.enterContext(patch.dict(profiles.ASSETS,omni8=records))
        self.enterContext(patch.object(profiles.shutil,'which',side_effect=AssertionError('unexpected video tools')))
        self.enterContext(patch.object(f,'PICTURES',folder))
        self.assertFalse(profiles.installed('omni8'))
        paths=profiles.files('omni8')
        self.assertEqual(paths,tuple(folder/row[0] for row in records))
        for path in paths:path.write_bytes(b'0')
        self.assertFalse(profiles.installed('omni8'))
        executable=folder/'sd-cli'
        executable.touch(mode=0o700)
        self.assertTrue(profiles.installed('omni8'))
        for path in paths:
            path.write_bytes(b'00')
            self.assertFalse(profiles.installed('omni8'))
            path.write_bytes(b'0')
        paths[1].unlink()
        self.assertFalse(profiles.installed('omni8'))
        with patch.dict(profiles.ASSETS,omni8=()):
            self.assertFalse(profiles.installed('omni8'))


class LocalRender(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.generated=self.root/'generated'
        self.generated.mkdir()
        self.enterContext(patch.multiple(f,DATA=self.root,GENERATED=self.generated))
        self.enterContext(patch.object(profiles,'installed',return_value=True))
        self.service=self.enterContext(patch.object(f,'service',return_value=True))

    def test_large_editor_has_independent_encoder_and_transformer(self):
        def fake(args,temp,*rest):
            model,encoder=profiles.files('klein9')
            self.assertEqual(args[args.index('--diffusion-model')+1],model)
            self.assertEqual(args[args.index('--llm')+1],encoder)
            self.assertEqual(args[args.index('--vae')+1].name,'flux2-vae.safetensors')
            self.assertNotIn('private prompt',args)
            Image.new('RGB',(1024,1024),'green').save(temp/'result.png')
        with patch.object(render,'run',side_effect=fake):
            output=f.generate('private prompt',lambda _:None,{},engine='klein9')
            self.assertTrue(output.is_file())
        self.assertEqual(self.service.call_args_list,[call('is-active'),call('stop'),call('start')])

    def test_sound_track_and_model_paths(self):
        for mode in ('ltx','ltx-open'):
            for seconds in profiles.DURATIONS:
                args=av.renderer(mode,(512,288),seconds,'generated',True)
                self.assertEqual(int(args[args.index('--video-frames')+1]),seconds*av.FPS+1)
                self.assertIn('--init-img',args)
                self.assertIn('--audio-vae',args)
                self.assertEqual(args[args.index('-o')+1],'rendered.avi')
                self.assertIn('--temporal-tiling',args)
                for name in profiles.files(mode):self.assertIn(name,args)
                silent=av.renderer(mode,(512,288),seconds,'silent',False)
                self.assertNotIn('--init-img',silent)
                self.assertNotIn('--audio-vae',silent)

    def test_failure_leaves_no_files_and_restores_chat(self):
        with patch.object(render,'run',side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                av.render('test','square',self.generated/'clip.mp4',lambda _:None,{},
                          engine='ltx-open',seconds=10,sound='generated')
        self.assertEqual(list(self.generated.iterdir()),[])
        self.assertEqual(self.service.call_args_list,[call('is-active'),call('stop'),call('start')])

    def test_complete_real_mux_and_silent_rejection(self):
        if not av.shutil.which('ffmpeg') or not av.shutil.which('ffprobe'):
            self.skipTest('requires FFmpeg')
        temp=self.root
        size=(64,32)
        def waveform(sound=None,frames=121):
            args=['ffmpeg','-nostdin','-v','error','-y','-f','lavfi','-i','color=c=blue:s=64x32:r=24']
            if sound:args+=['-f','lavfi','-i',sound,'-c:a','pcm_s16le','-ar','24000']
            subprocess.run([*args,'-t',str(frames/24),'-c:v','mjpeg',temp/'rendered.avi'],check=True)
        waveform(frames=120)
        with self.assertRaisesRegex(ValueError,'incomplete'):av.encode(temp,size,{},5,'silent')
        waveform()
        with self.assertRaisesRegex(ValueError,'audio'):av.encode(temp,size,{},5,'generated')
        waveform('anullsrc')
        with self.assertRaisesRegex(ValueError,'silent'):av.encode(temp,size,{},5,'generated')
        waveform('sine=frequency=600')
        av.encode(temp,size,{},5,'generated')
        with self.assertRaises(ValueError):av.validate(temp/'clip.mp4',size,5,'silent')
        (temp/'clip.mp4').unlink()
        (temp/'poster.jpg').unlink()
        av.encode(temp,size,{},5,'silent')
        with self.assertRaises(ValueError):av.validate(temp/'clip.mp4',size,5,'generated')
